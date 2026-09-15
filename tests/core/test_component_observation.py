from __future__ import annotations

import pytest

from rsimem.memory.component_observation import observe_process_event
from rsimem.memory.component_policy import (
    ComponentOperation,
    MemoryComponent,
    reference_thin_component_envelopes,
)
from rsimem.memory.contracts import MemoryKind
from rsimem.memory.process_feedback import ProcessEvent, ProcessEventKind, ProcessEventStatus


def _event(kind: ProcessEventKind) -> ProcessEvent:
    return ProcessEvent.create(
        kind=kind, status=ProcessEventStatus.SUCCESS, run_id="run.one", variant="variant.one",
        trace_id="trace.one", episode_id="episode.one", session_id="session.one",
        task_id="task.one", host_event_id="host.one", source_revision="revision.one",
        input_payload={"count": 1}, output_payload={"count": 1},
    )


@pytest.mark.parametrize(
    ("component", "event_kind", "operation", "identity_metadata"),
    (
        (MemoryComponent.ORGANIZATION, ProcessEventKind.SOURCE_SELECTION, ComponentOperation.CONSOLIDATE, {"source_ids": ["source.one"], "candidate_artifact_ids": ["artifact.one"]}),
        (MemoryComponent.RETRIEVAL, ProcessEventKind.RETRIEVAL, ComponentOperation.QUERY, {"source_id": "source.one", "query_id": "query.one", "ranked_artifact_ids": ["artifact.one"], "selected_artifact_ids": ["artifact.one"]}),
        (MemoryComponent.EXPOSURE, ProcessEventKind.EXPOSURE, ComponentOperation.RENDER, {"candidate_artifact_ids": ["artifact.one"], "decision_id": "decision.one", "position": "system", "token_budget": 10, "render_identity": "render.one"}),
        (MemoryComponent.USE, ProcessEventKind.TASK_OUTCOME, ComponentOperation.ATTRIBUTE, {"adopted_artifact_ids": ["artifact.one"], "verified_artifact_ids": [], "rejected_artifact_ids": [], "deployment_signal_id": "signal.one"}),
    ),
)
def test_process_events_project_to_observation_only_envelopes(
    component: MemoryComponent,
    event_kind: ProcessEventKind,
    operation: ComponentOperation,
    identity_metadata: dict[str, object],
) -> None:
    envelope = next(item for item in reference_thin_component_envelopes() if item.component is component and item.owner_memory_kind is MemoryKind.SEMANTIC)
    evidence = observe_process_event(
        envelope=envelope, event=_event(event_kind), operation=operation,
        identity_metadata=identity_metadata,
    )
    assert evidence.payload()["component"] == component.value
    assert evidence.policy_version is None


def test_adapter_rejects_unrelated_event_and_hidden_metadata() -> None:
    envelope = next(item for item in reference_thin_component_envelopes() if item.component is MemoryComponent.RETRIEVAL and item.owner_memory_kind is MemoryKind.SEMANTIC)
    with pytest.raises(ValueError, match="does not match"):
        observe_process_event(
            envelope=envelope, event=_event(ProcessEventKind.EXPOSURE), operation=ComponentOperation.QUERY,
            identity_metadata={},
        )
    with pytest.raises(ValueError, match="forbidden"):
        observe_process_event(
            envelope=envelope, event=_event(ProcessEventKind.RETRIEVAL), operation=ComponentOperation.QUERY,
            identity_metadata={"official_score": 1},
        )
