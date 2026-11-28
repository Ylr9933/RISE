"""Adapters from existing process evidence to observation-only components."""

from __future__ import annotations

from typing import Mapping

from .component_policy import (
    ComponentEnvelope,
    ComponentObservationEvidence,
    ComponentObservationRuntime,
    ComponentOperation,
    ComponentStatus,
    MemoryComponent,
)
from .process_feedback import ProcessEvent, ProcessEventKind, ProcessEventStatus


_KIND_TO_COMPONENT = {
    ProcessEventKind.SOURCE_SELECTION: MemoryComponent.ORGANIZATION,
    ProcessEventKind.RETRIEVAL: MemoryComponent.RETRIEVAL,
    ProcessEventKind.EXPOSURE: MemoryComponent.EXPOSURE,
    ProcessEventKind.TASK_OUTCOME: MemoryComponent.USE,
}

_STATUS = {
    ProcessEventStatus.SUCCESS: ComponentStatus.EXECUTED,
    ProcessEventStatus.EXECUTED: ComponentStatus.EXECUTED,
    ProcessEventStatus.SKIPPED: ComponentStatus.NOT_TRIGGERED,
    ProcessEventStatus.DEFERRED: ComponentStatus.NOT_APPLICABLE,
    ProcessEventStatus.REJECTED: ComponentStatus.REJECTED,
    ProcessEventStatus.FAILED: ComponentStatus.FAILED,
    ProcessEventStatus.PENDING: ComponentStatus.NOT_TRIGGERED,
    ProcessEventStatus.UNKNOWN: ComponentStatus.FAILED,
}


def observe_process_event(
    *, envelope: ComponentEnvelope, event: ProcessEvent,
    operation: ComponentOperation | str, identity_metadata: Mapping[str, object],
) -> ComponentObservationEvidence:
    """Project an existing content-safe process event into one thin component.

    The metadata is deliberately supplied by the caller because process ledgers
    retain only digests. It may contain IDs, ranks, counts, and rendering
    identities, but is validated by the component runtime before hashing.
    """

    expected = _KIND_TO_COMPONENT.get(event.kind)
    if expected is None or expected is not envelope.component:
        raise ValueError("process event does not match component observation hook")
    runtime = ComponentObservationRuntime(envelope)
    status = _STATUS[event.status]
    input_value = {
        **dict(identity_metadata),
        "process_event_id": event.event_id,
        "process_input_digest": event.input_digest,
        "process_output_digest": event.output_digest,
    }
    if status is ComponentStatus.EXECUTED:
        output_value: Mapping[str, object] | None = {"host_event_id": event.host_event_id}
    else:
        output_value = None
    return runtime.observe(
        run_id=event.run_id, episode_id=event.episode_id, task_id=event.task_id,
        operation=operation, status=status, input_value=input_value,
        output_value=output_value, reason_code=event.reason_codes[0],
    )


__all__ = ["observe_process_event"]
