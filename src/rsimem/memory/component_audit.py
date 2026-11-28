"""Fail-closed audit for component-policy and observation-only evidence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .component_policy import (
    _POLICY_UPDATABLE_THIN,
    ComponentEnvelope,
    ComponentObservationEvidence,
    ComponentOperation,
    MemoryComponent,
)


@dataclass(frozen=True, slots=True)
class ComponentAuditReport:
    accepted: bool
    evidence_count: int
    component_counts: dict[str, int]
    issues: tuple[str, ...]

    def payload(self) -> dict[str, object]:
        return {
            "schema": "rsimem-component-boundary-audit-v1",
            "accepted": self.accepted, "evidence_count": self.evidence_count,
            "component_counts": dict(self.component_counts), "issues": list(self.issues),
        }


def audit_component_observations(
    *, envelopes: Iterable[ComponentEnvelope],
    observations: Iterable[ComponentObservationEvidence],
) -> ComponentAuditReport:
    """Reject identity drift or a hidden policy/mutation path in thin layers."""

    known = {
        (item.component_id, item.owner_memory_kind): item
        for item in envelopes
    }
    issues: list[str] = []
    counts: dict[str, int] = {}
    seen: set[str] = set()
    for observation in observations:
        if observation.evidence_id in seen:
            issues.append("duplicate_observation_identity")
            continue
        seen.add(observation.evidence_id)
        envelope = known.get((
            observation.envelope.component_id,
            observation.envelope.owner_memory_kind,
        ))
        if envelope != observation.envelope:
            issues.append("unknown_or_drifted_component_envelope")
            continue
        # A policy hook is legitimate exactly where the decision is ours to
        # parameterise; on the observation-only components it is a hidden path.
        # An observation carrying a policy_version is leakage either way.
        hidden_hook = envelope.policy_hook and envelope.component not in _POLICY_UPDATABLE_THIN
        if hidden_hook or observation.policy_version is not None:
            issues.append("thin_component_policy_leakage")
        if observation.operation not in {
            ComponentOperation.OBSERVE,
            ComponentOperation.CONSOLIDATE,
            ComponentOperation.QUERY,
            ComponentOperation.ROUTE,
            ComponentOperation.SELECT,
            ComponentOperation.RENDER,
            ComponentOperation.ATTRIBUTE,
        }:
            issues.append("thin_component_unauthorized_operation")
        if observation.envelope.component in {
            MemoryComponent.ORGANIZATION, MemoryComponent.RETRIEVAL,
            MemoryComponent.EXPOSURE, MemoryComponent.USE,
        }:
            counts[observation.envelope.component.value] = counts.get(observation.envelope.component.value, 0) + 1
        else:
            issues.append("non_thin_component_observation")
    return ComponentAuditReport(
        accepted=not issues, evidence_count=len(seen), component_counts=counts,
        issues=tuple(sorted(set(issues))),
    )


__all__ = ["ComponentAuditReport", "audit_component_observations"]
