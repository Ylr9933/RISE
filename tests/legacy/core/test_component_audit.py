from __future__ import annotations

from rsimem.memory.component_audit import audit_component_observations
from rsimem.memory.component_policy import (
    ComponentObservationRuntime, ComponentOperation, ComponentStatus,
    MemoryComponent, reference_thin_component_envelopes,
)
from rsimem.memory.contracts import MemoryKind


def _observation():
    envelope = next(item for item in reference_thin_component_envelopes() if item.component is MemoryComponent.EXPOSURE and item.owner_memory_kind is MemoryKind.SEMANTIC)
    return ComponentObservationRuntime(envelope).observe(
        run_id="run.one", episode_id="episode.one", task_id="task.one",
        operation=ComponentOperation.RENDER, status=ComponentStatus.EXECUTED,
        input_value={"candidate_artifact_ids": ["artifact.one"], "decision_id": "decision.one", "position": "system", "token_budget": 10, "render_identity": "render.one"},
    )


def test_component_audit_accepts_a_known_observation_only_envelope() -> None:
    report = audit_component_observations(
        envelopes=reference_thin_component_envelopes(), observations=[_observation()],
    )
    assert report.accepted is True
    assert report.component_counts == {"exposure": 1}


def test_component_audit_rejects_policy_leakage() -> None:
    observation = _observation()
    object.__setattr__(observation, "policy_version", "forbidden.policy.v1")
    report = audit_component_observations(
        envelopes=reference_thin_component_envelopes(), observations=[observation],
    )
    assert report.accepted is False
    assert "thin_component_policy_leakage" in report.issues
