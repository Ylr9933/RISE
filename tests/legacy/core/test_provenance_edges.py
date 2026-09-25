"""Contract tests for the provenance join set (MemQ's ``provenance_joins``)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from rsimem.lifecycle import RawResourceUsage
from rsimem.memory.ingestion import InternalMemoryAction
from rsimem.memory.operation_graph import (
    AppendOnlyOperationEvidenceLog,
    ArtifactKind,
    ArtifactNode,
    AtomicOperationRecorder,
    MutationEdge,
    OperationContext,
    OperationGraph,
    OperationKind,
    OperationRecord,
    OperationSpec,
    OperationStatus,
    build_artifact_id,
    build_operation_id,
    materialize_operation_graph,
)
from rsimem.memory.provenance_edges import (
    JsonProvenanceJoinLog,
    ProvenanceEdgeKind,
    ProvenanceJoinSet,
    ProvenanceOutcome,
    ProvenanceRequirement,
    ProvenanceStarved,
    build_provenance_joins,
    edges_from_operation_graph,
)
from rsimem.memory.use_attribution import MemoryUseEvidence, OutcomeEvidenceKind


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _context() -> OperationContext:
    return OperationContext(
        run_id="run-provenance-v1",
        episode_id="episode-provenance-v1",
        session_id="session-provenance-v1",
        task_id="SM01_preference_adoption",
        policy_version="static-writeback-v1",
        prompt_version="prompt-v1",
        framework_version="framework-v1",
    )


def _artifact(
    context: OperationContext,
    kind: ArtifactKind,
    name: str,
) -> ArtifactNode:
    digest = _sha(f"content::{name}")
    return ArtifactNode(
        artifact_id=build_artifact_id(
            kind,
            context,
            logical_name=name,
            content_digest=digest,
        ),
        kind=kind,
        artifact_schema_version="artifact-v1",
        content_digest=digest,
        byte_size=len(name.encode("utf-8")),
        token_size=1,
        revision=None,
        provenance_ref=f"prov.{name}",
    )


def _spec(
    context: OperationContext,
    kind: OperationKind,
    step: str,
    *,
    parents: tuple[str, ...] = (),
    inputs: tuple[str, ...] = (),
) -> OperationSpec:
    return OperationSpec(
        build_operation_id(
            kind,
            context,
            step_id=step,
            retry_identity="attempt-0",
            parent_operation_ids=parents,
            input_artifact_ids=inputs,
        ),
        kind,
        context,
        parents,
        inputs,
        "attempt-0",
    )


def _record(
    recorder: AtomicOperationRecorder,
    spec: OperationSpec,
    *,
    outputs: tuple[str, ...] = (),
    status: OperationStatus = OperationStatus.SUCCESS,
    reason_code: str | None = None,
) -> str:
    with recorder.operation_scope(spec) as operation:
        operation.complete(
            output_artifact_ids=outputs,
            status=status,
            reason_code=reason_code,
            usage=RawResourceUsage(),
        )
    return spec.operation_id


def _write_graph() -> tuple[OperationGraph, dict[str, str]]:
    """A real recorder fixture: source -> fact, then an ADD mutation."""

    context = _context()
    log = AppendOnlyOperationEvidenceLog()
    recorder = AtomicOperationRecorder(log)
    source = _artifact(context, ArtifactKind.SOURCE_OBSERVATION, "source")
    fact = _artifact(context, ArtifactKind.EXTRACTED_FACT, "fact")
    for artifact in (source, fact):
        recorder.record_artifact(artifact)
    source_op = _record(
        recorder,
        _spec(context, OperationKind.SOURCE_OBSERVATION, "observe"),
        outputs=(source.artifact_id,),
    )
    extraction_op = _record(
        recorder,
        _spec(
            context,
            OperationKind.FACT_EXTRACTION,
            "extract",
            parents=(source_op,),
            inputs=(source.artifact_id,),
        ),
        outputs=(fact.artifact_id,),
    )
    failed_op = _record(
        recorder,
        _spec(
            context,
            OperationKind.FACT_EXTRACTION,
            "extract-failed",
            parents=(source_op,),
            inputs=(source.artifact_id,),
        ),
        outputs=(fact.artifact_id,),
        status=OperationStatus.FAILED,
        reason_code="extraction_failed",
    )
    mutation_op = _record(
        recorder,
        _spec(
            context,
            OperationKind.MUTATION,
            "mutate",
            parents=(extraction_op,),
            inputs=(fact.artifact_id,),
        ),
        outputs=(fact.artifact_id,),
    )
    recorder.record_mutation(
        MutationEdge(
            mutation_id="mutation.provenance-1",
            operation_id=mutation_op,
            proposal_operation_ids=(extraction_op,),
            action=InternalMemoryAction.ADD,
            target_artifact_id=fact.artifact_id,
            expected_revision=None,
            before_digest=None,
            after_digest=fact.content_digest,
            receipt_id="receipt.provenance-1",
        )
    )
    recorder.record_mutation(
        MutationEdge(
            mutation_id="mutation.provenance-noop",
            operation_id=mutation_op,
            proposal_operation_ids=(extraction_op,),
            action=InternalMemoryAction.NONE,
            target_artifact_id=None,
            expected_revision=None,
            before_digest=None,
            after_digest=None,
            receipt_id=None,
        )
    )
    return materialize_operation_graph(log.events), {
        "source": source.artifact_id,
        "fact": fact.artifact_id,
        "source_op": source_op,
        "extraction_op": extraction_op,
        "failed_op": failed_op,
        "mutation_op": mutation_op,
    }


def _use_graph() -> OperationGraph:
    context = OperationContext(
        "run.provenance-use-v1",
        "episode.provenance-use-v1",
        "session.provenance-use-v1",
        "task.provenance-use-v1",
        "policy.use-v1",
        "prompt.use-v1",
        "framework.use-v1",
    )

    def op(
        operation_id: str,
        kind: OperationKind,
        parents: tuple[str, ...],
        inputs: tuple[str, ...],
        outputs: tuple[str, ...],
    ) -> OperationRecord:
        return OperationRecord(
            operation_id,
            kind,
            context,
            parents,
            inputs,
            outputs,
            "retry.provenance-use-v1",
            OperationStatus.SUCCESS,
            None,
            0,
            RawResourceUsage(),
        )

    artifact = "artifact.preference.v1"
    return OperationGraph(
        (),
        (
            op("op.provenance.retrieve", OperationKind.RETRIEVAL, (), (), (artifact,)),
            op(
                "op.provenance.inject",
                OperationKind.INJECTION,
                ("op.provenance.retrieve",),
                (artifact,),
                (artifact,),
            ),
            op(
                "op.provenance.use",
                OperationKind.USE,
                ("op.provenance.inject",),
                (artifact,),
                (artifact,),
            ),
            op(
                "op.provenance.outcome",
                OperationKind.DOWNSTREAM_OUTCOME,
                ("op.provenance.use",),
                (artifact,),
                (),
            ),
        ),
        (),
    )


def _evidence(**overrides: object) -> MemoryUseEvidence:
    values: dict[str, object] = {
        "artifact_ids": ("artifact.preference.v1",),
        "retrieval_operation_id": "op.provenance.retrieve",
        "retrieved_artifact_ids": ("artifact.preference.v1",),
        "injection_operation_id": "op.provenance.inject",
        "injected_artifact_ids": ("artifact.preference.v1",),
        "downstream_operation_id": "op.provenance.use",
        "used_artifact_ids": ("artifact.preference.v1",),
        "outcome_operation_id": "op.provenance.outcome",
        "outcome_kind": OutcomeEvidenceKind.STATE_TRANSITION,
        "outcome_success": True,
        "observation_cutoff": "2026-09-16T01:02:03Z",
        "provenance_id": "provenance.case.v1",
    }
    values.update(overrides)
    return MemoryUseEvidence.create(**values)


def _edge_kinds(joins: ProvenanceJoinSet) -> set[str]:
    return {edge.kind.value for edge in joins.edges}


# --- write-time plane -------------------------------------------------------


def test_write_time_edges_follow_the_recorded_operation_graph() -> None:
    graph, ids = _write_graph()
    joins = ProvenanceJoinSet(edges=edges_from_operation_graph(graph))
    write_time = [
        edge for edge in joins.edges if edge.kind is ProvenanceEdgeKind.WRITE_TIME
    ]
    assert {
        (edge.parent_id, edge.child_id) for edge in write_time
    } == {(ids["source"], ids["fact"])}
    assert all(edge.status == "success" for edge in write_time)
    assert all(edge.policy_version == "static-writeback-v1" for edge in write_time)
    assert any(edge.parent_kind == "source_observation" for edge in write_time)
    assert any(edge.child_kind == "extracted_fact" for edge in write_time)


def test_derivation_edges_carry_operation_order_and_not_artifact_order() -> None:
    graph, ids = _write_graph()
    joins = ProvenanceJoinSet(edges=edges_from_operation_graph(graph))
    derivation = {
        (edge.parent_id, edge.child_id)
        for edge in joins.edges
        if edge.kind is ProvenanceEdgeKind.DERIVATION
    }
    assert (ids["source_op"], ids["extraction_op"]) in derivation
    assert (ids["source_op"], ids["failed_op"]) in derivation
    assert (ids["extraction_op"], ids["mutation_op"]) in derivation


def test_failed_operation_keeps_derivation_but_produces_no_artifact_edge() -> None:
    graph, ids = _write_graph()
    joins = ProvenanceJoinSet(edges=edges_from_operation_graph(graph))
    failed_edges = [
        edge for edge in joins.edges if edge.operation_id == ids["failed_op"]
    ]
    assert [edge.kind for edge in failed_edges] == [ProvenanceEdgeKind.DERIVATION]
    assert failed_edges[0].status == "failed"


def test_mutation_edges_link_proposals_to_the_durable_target() -> None:
    graph, ids = _write_graph()
    joins = ProvenanceJoinSet(edges=edges_from_operation_graph(graph))
    mutations = [
        edge for edge in joins.edges if edge.kind is ProvenanceEdgeKind.MUTATION
    ]
    assert len(mutations) == 1
    assert mutations[0].parent_id == ids["extraction_op"]
    assert mutations[0].child_id == ids["fact"]
    assert mutations[0].policy_version == "static-writeback-v1"


# --- use-time plane ---------------------------------------------------------


def test_use_time_edges_come_from_memory_use_evidence() -> None:
    joins = build_provenance_joins(memory_use=(_evidence(),))
    assert _edge_kinds(joins) == {"retrieval", "injection", "use", "outcome"}
    assert joins.outcome is not None
    assert joins.outcome.kind is OutcomeEvidenceKind.STATE_TRANSITION
    assert joins.outcome.success is True
    assert joins.terminal_artifact_ids() == ("artifact.preference.v1",)


def test_both_planes_join_into_one_graph() -> None:
    graph, _ = _write_graph()
    joins = build_provenance_joins(operation_graph=graph, memory_use=(_evidence(),))
    assert _edge_kinds(joins) == {
        "derivation",
        "write_time",
        "mutation",
        "retrieval",
        "injection",
        "use",
        "outcome",
    }


def test_two_terminal_outcomes_are_rejected() -> None:
    other = _evidence(
        artifact_ids=("artifact.other.v1",),
        retrieved_artifact_ids=("artifact.other.v1",),
        injected_artifact_ids=("artifact.other.v1",),
        used_artifact_ids=("artifact.other.v1",),
        outcome_operation_id="op.provenance.outcome-other",
        provenance_id="provenance.case.other.v1",
    )
    with pytest.raises(ValueError):
        build_provenance_joins(memory_use=(_evidence(), other))


# --- fail-closed rule -------------------------------------------------------


@pytest.mark.parametrize(
    "requirement",
    [
        ProvenanceRequirement.WRITE_TIME,
        ProvenanceRequirement.USE_TIME,
        ProvenanceRequirement.OUTCOME,
    ],
)
def test_starved_requirement_raises_instead_of_returning_an_empty_graph(
    requirement: ProvenanceRequirement,
) -> None:
    with pytest.raises(ProvenanceStarved) as excinfo:
        build_provenance_joins(require={requirement})
    assert requirement.value in excinfo.value.requirements
    assert excinfo.value.missing
    assert "starved" in str(excinfo.value)


def test_requirement_is_satisfied_when_the_plane_produced_edges() -> None:
    graph, _ = _write_graph()
    satisfied = build_provenance_joins(
        operation_graph=graph,
        memory_use=(_evidence(),),
        require={
            ProvenanceRequirement.WRITE_TIME,
            ProvenanceRequirement.USE_TIME,
            ProvenanceRequirement.OUTCOME,
        },
    )
    assert satisfied.edge_count > 0


def test_outcome_requirement_accepts_a_terminal_outcome_without_edges() -> None:
    # An outcome record is reward attached to the graph; it satisfies the
    # requirement even when the DAG itself is empty.
    joins = ProvenanceJoinSet(outcome=_evidence_outcome())
    assert joins.require({ProvenanceRequirement.OUTCOME}) is joins


def _evidence_outcome() -> ProvenanceOutcome:
    evidence = _evidence()
    joins = build_provenance_joins(memory_use=(evidence,))
    assert joins.outcome is not None
    return joins.outcome


def test_requirement_narrowing_does_not_raise_without_requirements() -> None:
    assert build_provenance_joins(require=()).is_empty


# --- canonical, content-free payload ---------------------------------------


def test_join_set_is_order_independent_and_deduplicates_edges() -> None:
    graph, _ = _write_graph()
    edges = edges_from_operation_graph(graph)
    forward = ProvenanceJoinSet(edges=edges)
    backward = ProvenanceJoinSet(edges=tuple(reversed(edges)))
    assert forward.to_payload() == backward.to_payload()
    assert ProvenanceJoinSet(edges=(*edges, *edges)).edge_count == forward.edge_count


def test_conflicting_edges_with_one_id_are_rejected() -> None:
    graph, _ = _write_graph()
    edges = edges_from_operation_graph(graph)
    # ``child_kind`` is presentational and stays outside the edge identity, so
    # this pair shares an ID with two different payloads.
    conflicting = replace(edges[0], child_kind="injected_fact")
    assert conflicting.edge_id == edges[0].edge_id
    with pytest.raises(ValueError):
        ProvenanceJoinSet(edges=(edges[0], conflicting))


def test_edge_id_is_recomputed_and_verified() -> None:
    graph, _ = _write_graph()
    edges = edges_from_operation_graph(graph)
    with pytest.raises(ValueError):
        replace(edges[0], edge_id="provenance-edge." + "0" * 40)


def test_payload_is_content_free_and_has_a_closed_key_set() -> None:
    graph, _ = _write_graph()
    payload = build_provenance_joins(
        operation_graph=graph, memory_use=(_evidence(),)
    ).to_payload()
    assert set(payload) == {
        "schema_version",
        "record",
        "edge_count",
        "edges",
        "outcome",
    }
    assert set(payload["edges"][0]) <= {
        "schema_version",
        "edge_id",
        "kind",
        "parent_id",
        "child_id",
        "parent_kind",
        "child_kind",
        "operation_id",
        "policy_version",
        "status",
        "reason_code",
    }
    assert json.loads(json.dumps(payload)) == payload
    with pytest.raises(ValueError):
        ProvenanceJoinSet.from_payload({**payload, "content": "leaked"})


def test_weak_string_match_cannot_be_a_terminal_outcome() -> None:
    with pytest.raises(ValueError):
        ProvenanceOutcome(
            outcome_id="provenance-outcome." + "0" * 40,
            operation_id="op.provenance.outcome",
            kind=OutcomeEvidenceKind.WEAK_STRING_MATCH,
            success=True,
            evidence_id="memory-use-evidence." + "0" * 40,
        )


def test_payload_roundtrips_through_the_log(tmp_path: Path) -> None:
    graph, _ = _write_graph()
    joins = build_provenance_joins(operation_graph=graph, memory_use=(_evidence(),))
    log = JsonProvenanceJoinLog(tmp_path / "rsimem_provenance_joins.jsonl")
    assert log.append(joins) == joins.edge_count
    assert log.edges() == joins.edges
    assert log.outcomes() == (joins.outcome,)
    assert joins.outcome is not None
    episode = log.for_outcome(joins.outcome.outcome_id)
    assert episode.to_payload() == joins.to_payload()
    # Re-appending identical evidence is idempotent.
    assert log.append(joins) == 0
    assert log.edges() == joins.edges
    assert log.outcomes() == (joins.outcome,)


def test_log_keeps_one_outcome_per_episode(tmp_path: Path) -> None:
    """A run grades several episodes; each keeps its own terminal outcome."""

    log = JsonProvenanceJoinLog(tmp_path / "rsimem_provenance_joins.jsonl")
    first = build_provenance_joins(memory_use=(_evidence(),))
    second = build_provenance_joins(
        memory_use=(
            _evidence(
                artifact_ids=("artifact.other.v1",),
                retrieved_artifact_ids=("artifact.other.v1",),
                injected_artifact_ids=("artifact.other.v1",),
                used_artifact_ids=("artifact.other.v1",),
                outcome_operation_id="op.provenance.outcome-other",
                provenance_id="provenance.case.other.v1",
            ),
        )
    )
    assert log.append(first) == first.edge_count
    added = log.append(second)
    # The second episode touches a different artifact, so all four use-time
    # edges are new while the first episode's edges stay in the graph.
    assert added == 4
    assert len(log.outcomes()) == 2
    assert first.outcome is not None and second.outcome is not None
    assert log.for_outcome(first.outcome.outcome_id).outcome == first.outcome
    assert log.for_outcome(second.outcome.outcome_id).outcome == second.outcome
    with pytest.raises(KeyError):
        log.for_outcome("provenance-outcome.unknown")


def test_log_persists_an_outcome_that_shares_all_of_its_edges(tmp_path: Path) -> None:
    """Second episode, same artifacts, new reward: the outcome must still land."""

    log = JsonProvenanceJoinLog(tmp_path / "rsimem_provenance_joins.jsonl")
    first = build_provenance_joins(memory_use=(_evidence(),))
    assert log.append(first) == first.edge_count
    failed = _evidence(outcome_success=False, outcome_kind=OutcomeEvidenceKind.TASK_COMPLETION)
    second = build_provenance_joins(memory_use=(failed,))
    assert log.append(second) == 0
    assert len(log.outcomes()) == 2
    assert {item.success for item in log.outcomes()} == {True, False}


def test_log_rejects_a_symlinked_path(tmp_path: Path) -> None:
    target = tmp_path / "target.jsonl"
    target.write_text("", encoding="utf-8")
    link = tmp_path / "link.jsonl"
    link.symlink_to(target)
    with pytest.raises(ValueError):
        JsonProvenanceJoinLog(link)
