"""Recuris' card writing as thin-layer ORGANIZATION evidence.

Recuris' `M = (E, W, rho, C)` separates cleanly onto our components: `E` (experiential
cards distilled from prior failures) is **ORGANIZATION**, `rho` (when a card is
delivered) is retrieval/exposure, and `C` (checkers) is use.  This module covers the
first, so a Recuris campaign's writes are audited by the same thin-layer contract that
audits our own organization path.

Two things make it more than a field rename.

**Content.** A plan fix carries `sketch` ("what the card will teach, 2-4 sentences") and
a cluster carries `symptom` -- prose, every bit of it.  The key-based guard cannot catch
prose under an innocuous name, so this module **whitelists** the fields it takes
(`action`, `card_id`, `em_type`, `trigger_event`, `trigger_tool`) and drops the rest by
construction, rather than forwarding a plan and trusting a blacklist.

**Identity.** Recuris' own `plan_schema.ledger_key(component, action, target)` is the very
triple RSIMem bans repeats by, so the two vocabularies already agree; the actions
accepted here are Recuris' own `ACTIONS_BY_COMPONENT["E"]`, not a list invented on this
side.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from rsimem.memory.component_policy import (
    ComponentEnvelope,
    ComponentObservationRuntime,
    ComponentOperation,
    MemoryComponent,
    MemoryKind,
    reference_component_capabilities,
)
from rsimem.memory.contracts import MemoryEvent

#: Recuris' own legal `E` actions (`plan_schema.ACTIONS_BY_COMPONENT["E"]`).  A plan
#: naming anything else is one Recuris' own lint would reject, so it is refused here
#: too rather than quietly accepted as a card write.
CARD_ACTIONS: frozenset[str] = frozenset({"add_card", "edit_card", "remove_card"})

#: The only fix fields this module reads.  Everything else in a fix -- `sketch`,
#: `cfg`, free text -- is dropped by construction.
_CARD_FIELDS = ("action", "card_id", "em_type", "trigger_event", "trigger_tool")

RECURIS_ORGANIZATION_BACKEND_ID = "recuris-skill-memory-v1"
RECURIS_ORGANIZATION_METHOD_ID = "recuris"
RECURIS_ORGANIZATION_COMPONENT_ID = "recuris-organization-v1"


class RecurisOrganizationError(ValueError):
    """A plan whose card writing cannot be turned into honest evidence."""


def organization_envelope() -> ComponentEnvelope:
    """The observation boundary for Recuris' card writing."""

    return ComponentEnvelope(
        component_id=RECURIS_ORGANIZATION_COMPONENT_ID,
        component=MemoryComponent.ORGANIZATION,
        owner_memory_kind=MemoryKind.SEMANTIC,
        hook="recuris-plan-cards",
        evidence_schema="recuris-plan-v1",
        capability_backend_id=RECURIS_ORGANIZATION_BACKEND_ID,
        capability_method_id=RECURIS_ORGANIZATION_METHOD_ID,
    )


def organization_runtime() -> ComponentObservationRuntime:
    return ComponentObservationRuntime(
        organization_envelope(), registry=reference_component_capabilities()
    )


@dataclass(frozen=True, slots=True)
class RecurisCardWrite:
    """One card a plan will write, stripped to its identifiers."""

    action: str
    card_id: str
    em_type: str | None = None
    trigger_event: str | None = None
    trigger_tool: str | None = None

    def __post_init__(self) -> None:
        if self.action not in CARD_ACTIONS:
            raise RecurisOrganizationError(
                f"Recuris plan action {self.action!r} is not a legal E action"
            )
        if not isinstance(self.card_id, str) or not self.card_id.strip():
            raise RecurisOrganizationError(
                "a card write must name its card; without an id the artifact it "
                "produces cannot be attributed"
            )

    def to_payload(self) -> dict[str, object]:
        return {
            "action": self.action,
            "card_id": self.card_id,
            "em_type": self.em_type,
            "trigger_event": self.trigger_event,
            "trigger_tool": self.trigger_tool,
        }


@dataclass(frozen=True, slots=True)
class RecurisOrganizationChange:
    """One `E` cluster: the cards it writes and the failures that motivated them."""

    cluster_id: str
    source_ids: tuple[str, ...]
    writes: tuple[RecurisCardWrite, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.cluster_id, str) or not self.cluster_id.strip():
            raise RecurisOrganizationError("an organization change needs a cluster identity")
        object.__setattr__(self, "source_ids", tuple(self.source_ids))
        object.__setattr__(self, "writes", tuple(self.writes))
        if not self.source_ids:
            raise RecurisOrganizationError(
                f"cluster {self.cluster_id} cites no evidence task; a card written "
                "without a source has no provenance to record"
            )
        if not self.writes:
            raise RecurisOrganizationError(
                f"cluster {self.cluster_id} writes no card"
            )

    @property
    def candidate_artifact_ids(self) -> tuple[str, ...]:
        return tuple(write.card_id for write in self.writes)

    def input_value(self, task_id: str) -> dict[str, object]:
        """The thin evidence contract's own two fields, and nothing else.

        A plain ``dict``, because the contract digests these with ``json.dumps``;
        identity is frozen by that digest, not by the mapping's type.
        """

        return {
            "source_ids": [task_id],
            "candidate_artifact_ids": list(self.candidate_artifact_ids),
        }

    def output_value(self) -> dict[str, object]:
        """Ours, kept out of the contract fields so the digest stays meaningful."""

        return {
            "cluster_id": self.cluster_id,
            "card_count": len(self.writes),
            "actions": sorted({write.action for write in self.writes}),
            "source_count": len(self.source_ids),
        }


def read_plan(path: Path) -> Mapping[str, Any]:
    """Read `plan.json`, refusing anything Recuris' own validator would refuse."""

    target = Path(path)
    if not target.is_file():
        raise RecurisOrganizationError(f"Recuris plan file is absent: {target}")
    try:
        plan = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RecurisOrganizationError(f"cannot read Recuris plan: {exc}") from exc
    if not isinstance(plan, Mapping):
        raise RecurisOrganizationError("Recuris plan root must be an object")
    if type(plan.get("round")) is not int:
        raise RecurisOrganizationError("Recuris plan must declare an integer round")
    clusters = plan.get("clusters")
    if not isinstance(clusters, list):
        raise RecurisOrganizationError("Recuris plan must declare a cluster list")
    return plan


def organization_changes(plan: Mapping[str, Any]) -> tuple[RecurisOrganizationChange, ...]:
    """The `E` clusters of a plan, in the order the plan lists them."""

    changes: list[RecurisOrganizationChange] = []
    for index, cluster in enumerate(plan.get("clusters") or ()):
        if not isinstance(cluster, Mapping):
            raise RecurisOrganizationError(f"plan cluster {index} must be an object")
        component = str(cluster.get("component") or "")
        if component != "E":
            # Not ours to record here: `rho` and `C` are other components, and
            # pretending otherwise would put a delivery change in the card ledger.
            continue
        tasks = cluster.get("evidence_tasks")
        if not isinstance(tasks, list) or any(not isinstance(item, str) for item in tasks):
            raise RecurisOrganizationError(
                f"plan cluster {cluster.get('cluster_id')!r} has malformed evidence tasks"
            )
        fixes = cluster.get("fixes")
        if not isinstance(fixes, list) or not fixes:
            raise RecurisOrganizationError(
                f"plan cluster {cluster.get('cluster_id')!r} declares no fix"
            )
        writes: list[RecurisCardWrite] = []
        for fix in fixes:
            if not isinstance(fix, Mapping):
                raise RecurisOrganizationError(
                    f"plan cluster {cluster.get('cluster_id')!r} has a malformed fix"
                )
            kept = {name: fix.get(name) for name in _CARD_FIELDS if fix.get(name) is not None}
            writes.append(
                RecurisCardWrite(
                    action=str(kept.get("action") or ""),
                    card_id=str(kept.get("card_id") or ""),
                    em_type=None if kept.get("em_type") is None else str(kept["em_type"]),
                    trigger_event=(
                        None if kept.get("trigger_event") is None else str(kept["trigger_event"])
                    ),
                    trigger_tool=(
                        None if kept.get("trigger_tool") is None else str(kept["trigger_tool"])
                    ),
                )
            )
        changes.append(
            RecurisOrganizationChange(
                cluster_id=str(cluster.get("cluster_id") or ""),
                source_ids=tuple(tasks),
                writes=tuple(writes),
            )
        )
    return tuple(changes)


def organization_events(
    plan: Mapping[str, Any],
    *,
    run_id: str,
    episode_id: str | None = None,
) -> tuple[MemoryEvent, ...]:
    """Recuris' card writes as content-free ORGANIZATION memory events.

    One event per cited evidence task, because that is the unit Recuris itself cites
    and the unit attribution needs; a campaign round is not a task, so the cluster
    identity travels in the event attributes rather than being dressed up as one.
    """

    round_number = int(plan.get("round", 0))
    episode = episode_id or f"round-{round_number}"
    events: list[MemoryEvent] = []
    for change in organization_changes(plan):
        for task_id in change.source_ids:
            events.append(
                MemoryEvent(
                    kind="mutation_requested",
                    memory_kind=MemoryKind.SEMANTIC,
                    backend=RECURIS_ORGANIZATION_BACKEND_ID,
                    artifact_ids=change.candidate_artifact_ids,
                    attributes={
                        "run_id": run_id,
                        "episode_id": episode,
                        "task_id": task_id,
                        "cluster_id": change.cluster_id,
                        **change.input_value(task_id),
                        **change.output_value(),
                    },
                )
            )
    if not events:
        raise RecurisOrganizationError(
            "the plan contains no E cluster, so there is no card writing to record"
        )
    return tuple(events)


def organization_observations(
    plan: Mapping[str, Any],
    *,
    run_id: str,
    episode_id: str | None = None,
    runtime: ComponentObservationRuntime | None = None,
) -> tuple[Any, ...]:
    """The same card writing, as thin-layer ORGANIZATION observations.

    Emitted per cited evidence task: the thin evidence contract wants a `task_id`, and
    the honest value is a task Recuris actually cited rather than a cluster dressed up
    as one.
    """

    observer = runtime or organization_runtime()
    round_number = int(plan.get("round", 0))
    episode = episode_id or f"round-{round_number}"
    observations: list[Any] = []
    for change in organization_changes(plan):
        for task_id in change.source_ids:
            observations.append(
                observer.observe(
                    run_id=run_id,
                    episode_id=episode,
                    task_id=task_id,
                    operation="consolidate",
                    status="executed",
                    input_value=change.input_value(task_id),
                    output_value=change.output_value(),
                    reason_code="recuris_card_written",
                )
            )
    if not observations:
        raise RecurisOrganizationError(
            "the plan contains no E cluster, so there is no card writing to record"
        )
    return tuple(observations)


__all__ = [
    "CARD_ACTIONS",
    "RECURIS_ORGANIZATION_BACKEND_ID",
    "RECURIS_ORGANIZATION_COMPONENT_ID",
    "RECURIS_ORGANIZATION_METHOD_ID",
    "RecurisCardWrite",
    "RecurisOrganizationChange",
    "RecurisOrganizationError",
    "organization_changes",
    "organization_envelope",
    "organization_events",
    "organization_observations",
    "organization_runtime",
    "read_plan",
]
