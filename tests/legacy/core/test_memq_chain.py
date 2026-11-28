"""The MemQ chain, end to end: recorded run -> provenance -> MemQ's update input.

Rounds 10 and 11 built the two halves separately -- the provenance join set, and the
projection into MemQ's `{"reward","retrieved_ids","new_mem_id"}` plus `memid_pair`.
This file runs the whole chain over a **real recorded operation graph** and real
`MemoryUseEvidence`, because "the infrastructure can feed MemQ" is a claim about the
seam between them and not about either half alone.

The negative cases are as load-bearing as the positive one: a starved channel and an
inert discount factor must both stop the chain rather than hand MemQ a payload that
looks fine and updates nothing.
"""

from __future__ import annotations

import json

import pytest

import hashlib

from rsimem.lifecycle import RawResourceUsage
from rsimem.memory.operation_graph import (
    ArtifactKind,
    ArtifactNode,
    OperationContext,
    OperationKind,
    OperationStatus,
    OperationSpec,
    AppendOnlyOperationEvidenceLog,
    AtomicOperationRecorder,
    build_operation_id,
    materialize_operation_graph,
)
from rsimem.memory.provenance_edges import (
    ProvenanceEdgeKind,
    ProvenanceRequirement,
    ProvenanceStarved,
    build_provenance_joins,
)
from rsimem.memory.use_attribution import MemoryUseEvidence, OutcomeEvidenceKind
from rsimem.memory_systems.memq import (
    MemQDiscounts,
    MemQStructureInert,
    memq_update_input,
    project_memory_edges,
    project_memid_pair,
)

_CONTEXT = OperationContext(
    run_id="run.chain",
    episode_id="episode.chain",
    session_id="session.chain",
    task_id="task.chain",
    policy_version="policy.chain",
    prompt_version="prompt.chain",
    framework_version="framework.chain",
)

_PARENT = "mem.parent.v1"
_CHILD = "mem.child.v2"

#: The retrieval, injection, use and outcome steps the use-time evidence joins to,
#: each chained to the previous one so the derivation edges exist too.
_CHAIN = (
    ("retrieve", OperationKind.RETRIEVAL),
    ("inject", OperationKind.INJECTION),
    ("use", OperationKind.USE),
    ("outcome", OperationKind.DOWNSTREAM_OUTCOME),
)


def _recorded_run() -> tuple[object, MemoryUseEvidence]:
    """A recorded run whose evidence and graph describe the same episode.

    The operation ids are the real hashed ones, exactly as the bridge supplies them
    to `MemoryUseEvidence`, so the evidence and the graph describe one run rather
    than two sets of names that happen to look alike.
    """

    log = AppendOnlyOperationEvidenceLog()
    recorder = AtomicOperationRecorder(log)

    # Every referenced artifact needs a recorded node, or the graph refuses to
    # materialize: the graph is evidence, not a set of names.
    for artifact_id in (_PARENT, _CHILD):
        digest = hashlib.sha256(artifact_id.encode("utf-8")).hexdigest()
        recorder.record_artifact(
            ArtifactNode(
                artifact_id=artifact_id,
                kind=ArtifactKind.EXTRACTED_FACT,
                artifact_schema_version="artifact-v1",
                content_digest=digest,
                byte_size=1,
                token_size=1,
                revision=None,
                provenance_ref=f"prov.{artifact_id}",
            )
        )

    # Write-time: this episode writes the child memory from the parent.
    write = OperationSpec(
        build_operation_id(OperationKind.FACT_EXTRACTION, _CONTEXT, step_id="extract"),
        OperationKind.FACT_EXTRACTION,
        _CONTEXT,
        (),
        (_PARENT,),
        "attempt-0",
    )
    with recorder.operation_scope(write) as handle:
        handle.complete(
            output_artifact_ids=(_CHILD,),
            status=OperationStatus.SUCCESS,
            usage=RawResourceUsage(input_tokens=11, output_tokens=7, model_requests=1),
        )

    operation_ids: dict[str, str] = {}
    previous: tuple[str, ...] = ()
    for step, kind in _CHAIN:
        operation_id = build_operation_id(
            kind, _CONTEXT, step_id=step, parent_operation_ids=previous
        )
        operation_ids[step] = operation_id
        spec = OperationSpec(
            operation_id, kind, _CONTEXT, previous, (), "attempt-0"
        )
        with recorder.operation_scope(spec) as handle:
            handle.complete(
                output_artifact_ids=(_CHILD,),
                status=OperationStatus.SUCCESS,
                usage=RawResourceUsage(model_requests=1),
            )
        previous = (operation_id,)

    evidence = MemoryUseEvidence.create(
        artifact_ids=(_PARENT,),
        retrieval_operation_id=operation_ids["retrieve"],
        retrieved_artifact_ids=(_PARENT,),
        injection_operation_id=operation_ids["inject"],
        injected_artifact_ids=(_PARENT,),
        downstream_operation_id=operation_ids["use"],
        used_artifact_ids=(_PARENT,),
        outcome_operation_id=operation_ids["outcome"],
        outcome_kind=OutcomeEvidenceKind.TASK_COMPLETION,
        outcome_success=True,
        observation_cutoff="2026-09-17T01:02:03Z",
        provenance_id=operation_ids["retrieve"],
    )
    return materialize_operation_graph(log.events), evidence


def _chain() -> dict[str, object]:
    graph, evidence = _recorded_run()
    joins = build_provenance_joins(
        operation_graph=graph,
        memory_use=(evidence,),
        require={
            ProvenanceRequirement.WRITE_TIME,
            ProvenanceRequirement.USE_TIME,
            ProvenanceRequirement.OUTCOME,
        },
    )
    edges = project_memory_edges(
        (evidence,),
        memory_artifact_ids={_PARENT, _CHILD},
        new_memory_ids={evidence.evidence_id: _CHILD},
        discounts=MemQDiscounts(gamma=0.5, lambd=0.8),
    )
    return {
        "joins": joins,
        "edges": edges,
        "payload": memq_update_input(edges, discounts=MemQDiscounts(gamma=0.5, lambd=0.8)),
        "evidence": evidence,
    }


def test_the_recorded_run_publishes_both_kinds_of_edge() -> None:
    """Write-time from the operation graph, use-time from the evidence plane."""

    joins = _chain()["joins"]
    kinds = {edge.kind for edge in joins.edges}
    assert ProvenanceEdgeKind.WRITE_TIME in kinds
    assert ProvenanceEdgeKind.RETRIEVAL in kinds
    assert ProvenanceEdgeKind.DERIVATION in kinds
    write_time = [
        edge for edge in joins.edges if edge.kind is ProvenanceEdgeKind.WRITE_TIME
    ]
    assert (write_time[0].parent_id, write_time[0].child_id) == (_PARENT, _CHILD)
    # The anchors stay distinct: attribution needs them separately.
    assert write_time[0].operation_id is not None
    retrieval = [
        edge for edge in joins.edges if edge.kind is ProvenanceEdgeKind.RETRIEVAL
    ]
    assert retrieval[0].parent_id.startswith("op.")
    assert retrieval[0].parent_id != write_time[0].operation_id  # anchors stay distinct
    assert retrieval[0].child_id == _PARENT


def test_the_chain_reaches_memqs_exact_input_shapes() -> None:
    payload = _chain()["payload"]
    assert payload["edges"] == [
        {"reward": 1.0, "retrieved_ids": [_PARENT], "new_mem_id": _CHILD}
    ]
    assert payload["memid_pair"] == {_CHILD: [_PARENT]}
    assert payload["dag_is_live"] is True
    assert payload["bootstrap_is_live"] is True
    assert json.loads(json.dumps(payload)) == payload


def test_memid_pair_links_the_new_memory_to_what_that_task_retrieved() -> None:
    """This is the DAG MemQ's BFS walks, so it must be the episode's own retrieval."""

    edges = _chain()["edges"]
    pair = project_memid_pair(edges)
    assert pair[_CHILD] == (_PARENT,)


def test_the_reward_comes_from_the_graded_outcome() -> None:
    """A failed task must project the failure reward, not a default."""

    _, evidence = _recorded_run()
    failed = MemoryUseEvidence.create(
        artifact_ids=evidence.artifact_ids,
        retrieval_operation_id=evidence.retrieval_operation_id,
        retrieved_artifact_ids=evidence.retrieved_artifact_ids,
        injection_operation_id=evidence.injection_operation_id,
        injected_artifact_ids=evidence.injected_artifact_ids,
        downstream_operation_id=evidence.downstream_operation_id,
        used_artifact_ids=evidence.used_artifact_ids,
        outcome_operation_id=evidence.outcome_operation_id,
        outcome_kind=OutcomeEvidenceKind.TASK_COMPLETION,
        outcome_success=False,
        observation_cutoff=evidence.observation_cutoff,
        provenance_id=evidence.provenance_id,
    )
    edges = project_memory_edges(
        (failed,),
        memory_artifact_ids={_PARENT},
        new_memory_ids={failed.evidence_id: None},
        discounts=MemQDiscounts(gamma=0.5),
    )
    assert edges[0].to_memq_edge()["reward"] == -1.0


# -- the chain stops when it should -------------------------------------------


def test_a_starved_channel_stops_the_chain_before_the_projection() -> None:
    graph, _ = _recorded_run()
    with pytest.raises(ProvenanceStarved):
        build_provenance_joins(
            operation_graph=graph, require={ProvenanceRequirement.USE_TIME}
        )


def test_an_inert_discount_stops_the_chain_before_memq_runs() -> None:
    _, evidence = _recorded_run()
    with pytest.raises(MemQStructureInert):
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={_PARENT, _CHILD},
            new_memory_ids={evidence.evidence_id: _CHILD},
            discounts=MemQDiscounts(gamma=0.0),  # MemQ's own dataclass default
        )


def test_the_chain_refuses_an_id_memqs_store_does_not_hold() -> None:
    from rsimem.memory_systems.memq import MemQUnresolvableMemory

    _, evidence = _recorded_run()
    with pytest.raises(MemQUnresolvableMemory):
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={"op.chain.retrieve"},  # an operation id, not a memory
            new_memory_ids={evidence.evidence_id: _CHILD},
            discounts=MemQDiscounts(gamma=0.5),
        )


# -- the upstream contract, checked against MemQ's own source ------------------

import os
from pathlib import Path

_MEMQ_ROOT = Path(os.environ.get("MEMQ_ROOT", "/mnt/20t/xubuqiang/Study/MemQ"))
_MEMQ_SERVICE = _MEMQ_ROOT / "memq" / "service" / "memory_service.py"


@pytest.mark.skipif(
    not _MEMQ_SERVICE.is_file(),
    reason="the MemQ checkout is absent; set MEMQ_ROOT to run the upstream contract check",
)
def test_the_payload_keys_are_the_ones_memq_indexes() -> None:
    """Guard the seam against upstream drift, not against our own spelling.

    These four fragments are how `compute_bellman_td_and_accumulate` reads an edge
    and walks the DAG.  If MemQ renames a key, our payload silently stops being
    consumed -- parents would be skipped and `td_count` would fall to zero while the
    run still reported success -- so the check fails loudly here instead.
    """

    source = _MEMQ_SERVICE.read_text(encoding="utf-8")
    accumulator = source[source.index("def compute_bellman_td_and_accumulate"):]
    accumulator = accumulator[: accumulator.index("def flush_memq_updates")]
    for fragment in (
        'edge["reward"]',
        'edge.get("retrieved_ids")',
        'edge.get("new_mem_id")',
        "if parent_id in dag:",
    ):
        assert fragment in accumulator, fragment
    # The keys our payload emits are exactly those.
    payload = _chain()["payload"]
    assert set(payload["edges"][0]) == {"reward", "retrieved_ids", "new_mem_id"}
    # The DAG values must be lists, because MemQ extends and iterates them.
    assert isinstance(next(iter(payload["memid_pair"].values())), list)
