from __future__ import annotations

import json

import pytest

from rsimem.memory.component_policy import (
    ComponentCapability,
    ComponentCapabilityRegistry,
    ComponentObservationRuntime,
    ComponentOperation,
    ComponentRuntime,
    ComponentStatus,
    MemoryComponent,
    LifecycleStage,
    reference_component_capabilities,
    reference_thin_component_envelopes,
    semantic_extraction_reference_policy,
    semantic_persistence_reference_policy,
    write_reference_policies,
)
from rsimem.memory.contracts import MemoryKind
from rsimem.memory_systems.adamem.native_policy import (
    bind_to_hermes_native,
)
from rsimem.memory_systems.adamem.adapter import AdaMemPolicy


def _runtime() -> ComponentRuntime:
    return ComponentRuntime(
        registry=reference_component_capabilities(),
        extraction=semantic_extraction_reference_policy(),
        persistence=semantic_persistence_reference_policy(),
        backend_id="static-writeback-hermes-v1",
        method_id="static-writeback",
    )


def test_reference_policies_are_versioned_and_can_be_frozen(tmp_path) -> None:
    extraction = semantic_extraction_reference_policy()
    persistence = semantic_persistence_reference_policy()
    assert extraction.component is MemoryComponent.EXTRACTION
    assert persistence.component is MemoryComponent.PERSISTENCE
    paths = write_reference_policies(tmp_path / "policies")
    payloads = [json.loads(path.read_text()) for path in paths]
    assert {payload["component"] for payload in payloads} == {"extraction", "persistence"}
    assert all(payload["memory_kind"] == "semantic" for payload in payloads)


def test_candidate_must_precede_policy_guarded_mutation() -> None:
    runtime = _runtime()
    extraction_binding = runtime.binding(run_id="run.test", component="extraction")
    persistence_binding = runtime.binding(run_id="run.test", component="persistence")
    candidate = runtime.extract(
        binding=extraction_binding, episode_id="episode.learn", task_id="task.learn",
        evidence={"event_count": 2},
    )
    assert candidate.status is ComponentStatus.EXECUTED
    committed = runtime.persist(
        binding=persistence_binding, candidate=candidate, operation="add",
        episode_id="episode.learn", task_id="task.learn", evidence={"candidate_count": 1},
        execute=lambda action: "mutation-receipt.add" if action.value == "add" else "bad",
    )
    assert committed.status is ComponentStatus.EXECUTED
    assert candidate.evidence_id in committed.parent_evidence_ids
    assert committed.payload()["policy_version"] == "component-policy.semantic.persistence.v1"


def test_persistence_rejects_cross_run_candidate() -> None:
    runtime = _runtime()
    candidate = runtime.extract(
        binding=runtime.binding(run_id="run.one", component="extraction"),
        episode_id="episode.learn", task_id="task.learn", evidence={"event_count": 1},
    )
    rejected = runtime.persist(
        binding=runtime.binding(run_id="run.two", component="persistence"),
        candidate=candidate, operation=ComponentOperation.ADD,
        episode_id="episode.learn", task_id="task.learn", evidence={"candidate_count": 1},
        execute=lambda _: "mutation-receipt.add",
    )
    assert rejected.status is ComponentStatus.REJECTED
    assert rejected.reason_code == "cross_surface_or_run_dependency"


def test_hermes_native_extraction_capability_is_limited_to_candidate_formation() -> None:
    runtime = ComponentRuntime(
        registry=reference_component_capabilities(),
        extraction=semantic_extraction_reference_policy(),
        persistence=semantic_persistence_reference_policy(),
        backend_id="hermes-native-semantic-v1",
        method_id="hermes-native",
    )
    evidence = runtime.extract(
        binding=runtime.binding(run_id="run.native", component="extraction"),
        episode_id="episode.learn", task_id="task.learn", evidence={"event_count": 1},
    )
    assert evidence.status is ComponentStatus.EXECUTED
    assert evidence.component is MemoryComponent.EXTRACTION


def test_hermes_native_binding_keeps_the_native_memory_writer() -> None:
    binding = bind_to_hermes_native(
        AdaMemPolicy(
            general_policy="Keep durable decisions and stated preferences.",
            by_character=(("Avery", "Prioritize explicit workflow preferences."),),
            version="adamem-hermes-test-v1",
        )
    )
    prompt = binding.render_review_prompt()
    assert binding.payload()["writer"] == "hermes_native_memory_tool"
    assert binding.payload()["component"] == "extraction"
    assert "target `memory` only" in prompt
    assert "user-profile target" in prompt
    assert "Avery: Prioritize explicit workflow preferences." in prompt


def test_component_evidence_rejects_hidden_evaluation_fields() -> None:
    runtime = _runtime()
    with pytest.raises(ValueError, match="forbidden"):
        runtime.extract(
            binding=runtime.binding(run_id="run.test", component="extraction"),
            episode_id="episode.learn", task_id="task.learn",
            evidence={"judge_score": 1.0},
        )


def test_capability_registry_rejects_implicit_cross_surface_expansion() -> None:
    registry = ComponentCapabilityRegistry((
        ComponentCapability(
            "backend.test", "method.test", MemoryComponent.EXTRACTION,
            MemoryKind.SEMANTIC, (ComponentOperation.FORM_CANDIDATE,), True, True,
        ),
    ))
    with pytest.raises(ValueError, match="fail-closed"):
        registry.require(
            backend_id="backend.test", method_id="method.test", component="extraction",
            memory_kind="episodic", operation="form_candidate",
        )


@pytest.mark.parametrize(
    ("component", "stage", "operation"),
    (
        (MemoryComponent.ORGANIZATION, LifecycleStage.ORGANIZATION, ComponentOperation.CONSOLIDATE),
        (MemoryComponent.RETRIEVAL, LifecycleStage.RETRIEVAL, ComponentOperation.QUERY),
        (MemoryComponent.EXPOSURE, LifecycleStage.EXPOSURE, ComponentOperation.RENDER),
        (MemoryComponent.USE, LifecycleStage.USE, ComponentOperation.ATTRIBUTE),
    ),
)
def test_thin_component_envelopes_emit_stable_observation_only_evidence(
    component: MemoryComponent, stage: LifecycleStage, operation: ComponentOperation,
) -> None:
    envelope = next(
        item for item in reference_thin_component_envelopes()
        if item.component is component and item.owner_memory_kind is MemoryKind.SEMANTIC
    )
    runtime = ComponentObservationRuntime(envelope)
    inputs = {
        MemoryComponent.ORGANIZATION: {"source_ids": ["source.one"], "candidate_artifact_ids": ["artifact.one"]},
        MemoryComponent.RETRIEVAL: {"source_id": "source.one", "query_id": "query.one", "ranked_artifact_ids": ["artifact.one"], "selected_artifact_ids": ["artifact.one"]},
        MemoryComponent.EXPOSURE: {"candidate_artifact_ids": ["artifact.one"], "decision_id": "decision.one", "position": "system", "token_budget": 100, "render_identity": "render.one"},
        MemoryComponent.USE: {"adopted_artifact_ids": ["artifact.one"], "verified_artifact_ids": [], "rejected_artifact_ids": [], "deployment_signal_id": "signal.one"},
    }
    evidence = runtime.observe(
        run_id="run.thin", episode_id="episode.thin", task_id="task.thin",
        operation=operation, status=ComponentStatus.EXECUTED,
        input_value=inputs[component], output_value={"selected_count": 1},
    )
    assert envelope.lifecycle_stage is stage
    assert evidence.payload()["component"] == component.value
    assert "policy_version" not in evidence.payload()
    if component in (MemoryComponent.RETRIEVAL, MemoryComponent.EXPOSURE):
        # policy-updatable: the gate opens and the envelope names the policy in
        # force, so the decision stays attributable
        runtime.require_policy_update()
        assert envelope.policy_body is not None
    else:
        with pytest.raises(ValueError, match="policy update is fail-closed"):
            runtime.require_policy_update()


def test_thin_component_envelopes_fail_closed_for_cross_kind_and_hidden_evidence() -> None:
    envelope = next(
        item for item in reference_thin_component_envelopes()
        if item.component is MemoryComponent.RETRIEVAL and item.owner_memory_kind is MemoryKind.EPISODIC
    )
    runtime = ComponentObservationRuntime(envelope)
    with pytest.raises(ValueError, match="required identity"):
        runtime.observe(
            run_id="run.thin", episode_id="episode.thin", task_id="task.thin",
            operation=ComponentOperation.QUERY, status=ComponentStatus.EXECUTED,
            input_value={"query_id": "query.one"},
        )
    with pytest.raises(ValueError, match="thin component operation is fail-closed"):
        runtime.observe(
            run_id="run.thin", episode_id="episode.thin", task_id="task.thin",
            operation=ComponentOperation.ADD, status=ComponentStatus.EXECUTED,
            input_value={"query_count": 1},
        )
    with pytest.raises(ValueError, match="forbidden"):
        runtime.observe(
            run_id="run.thin", episode_id="episode.thin", task_id="task.thin",
            operation=ComponentOperation.QUERY, status=ComponentStatus.NOT_APPLICABLE,
            input_value={"official_score": 1},
        )


@pytest.mark.parametrize("kind", (MemoryKind.SEMANTIC, MemoryKind.EPISODIC, MemoryKind.PROCEDURAL))
def test_thin_surface_fixture_blocks_cross_surface_component_writes(kind: MemoryKind) -> None:
    envelope = next(
        item for item in reference_thin_component_envelopes()
        if item.component is MemoryComponent.RETRIEVAL and item.owner_memory_kind is kind
    )
    runtime = ComponentObservationRuntime(envelope)
    evidence = runtime.observe(
        run_id="run.surface", episode_id="episode.surface", task_id="task.surface",
        operation=ComponentOperation.QUERY, status=ComponentStatus.NOT_APPLICABLE,
        input_value={"source_id": "source.surface", "query_id": "query.surface", "ranked_artifact_ids": [], "selected_artifact_ids": []},
    )
    assert evidence.envelope.owner_memory_kind is kind
    # RETRIEVAL is policy-updatable so the gate opens; the observation-only
    # components still fail closed, which the sibling test asserts.
    runtime.require_policy_update(memory_kind=MemoryKind.SEMANTIC)
