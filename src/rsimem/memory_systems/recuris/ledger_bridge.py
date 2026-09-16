"""Express a Recuris campaign's rounds as RSIMem update attempts.

The goal's Recuris adapter is "organization component plus ``CampaignLedger`` as its
cross-round record".  This module is that record: it reads what a Recuris campaign
wrote about each gated change and expresses it as ``UpdateAttempt`` records, so a
Recuris campaign and our own campaigns land in one ledger instead of two.

Recuris' own ledger discipline is deliberately mirrored rather than reinterpreted:

* it keeps **one atomic file per event** and treats ``ledger.jsonl`` as a *derived*
  view it can rebuild, and it refuses to resume from a legacy ledger whose atomic
  artifacts are missing ("refusing unsafe resume").  So the authoritative reader here
  reads ``ledger_events/*.json``, and the filename is checked against the sha256 of the
  event id exactly as Recuris checks it, with duplicates refused;
* it names package versions ``M0``, ``M1``, ... (``versions_dir / f"M{rnd}"``) and
  refuses to overwrite an immutable version, verifying that the candidate bytes still
  match the tree digest the evaluation admitted.  So a candidate's version is
  ``M{round}`` and its parent is ``M{round-1}``, and the admitted digest travels in the
  attempt signature.
* its ledger-facing verdict drops the private dev matrices and fingerprints
  (``private_gate_fields``).  So this module takes the *numbers* of the gate and leaves
  the matrices where Recuris left them.

Refusals are the point.  A round whose outcome cannot be classified, whose gate produced
no numbers, or whose atomic record disagrees with its own filename is an error: a
campaign ledger that silently omits or mislabels a gated change is worse than no ledger,
because the next round's diagnosis would build on it.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from rsimem.campaign.ledger import CampaignLedger, UpdateAttempt
from rsimem.memory.evidence_planes import EvidencePlane

RECURIS_LEDGER_SCHEMA_VERSION = 1

#: Recuris' round outcomes, and what each means for a change ledger.  An outcome
#: outside this table is refused rather than defaulted: "converged" genuinely changed
#: nothing, but an unknown word is not evidence of that.
_DECISION_BY_OUTCOME: Mapping[str, str] = MappingProxyType(
    {
        "accepted": "accepted",
        "rejected": "rejected",
        "converged": "abstained",
    }
)

#: The verdict fields Recuris marks private before it writes the ledger record.  They
#: are absent by design, so their absence is not an error -- but if one appears, this
#: module refuses rather than forwarding a dev matrix into a content-free ledger.
_PRIVATE_GATE_FIELDS = frozenset(
    {
        "base_dev_matrix",
        "cand_dev_matrix",
        "base_dev_fp",
        "cand_dev_fp",
        "base_dev_fp_by_task",
        "cand_dev_fp_by_task",
    }
)


class RecurisLedgerError(ValueError):
    """A Recuris campaign ledger that cannot be read as a change record."""


class RecurisLedgerIncomplete(RecurisLedgerError):
    """A record is present but does not carry what a change record needs."""


@dataclass(frozen=True, slots=True)
class RecurisChange:
    """One cluster of a round's plan: the unit Recuris itself bans repeats by."""

    component: str
    target: str
    actions: tuple[str, ...]
    tasks: tuple[str, ...]

    def __post_init__(self) -> None:
        for value, name in ((self.component, "component"), (self.target, "target")):
            if not isinstance(value, str) or not value.strip():
                raise RecurisLedgerIncomplete(f"Recuris change {name} must not be empty")
        object.__setattr__(self, "actions", tuple(self.actions))
        object.__setattr__(self, "tasks", tuple(self.tasks))

    @property
    def action(self) -> str:
        """The whole fix set, so two different fix sets are two different keys.

        Taking only the first fix would let a second, different fix for the same
        component and cluster reuse the first one's ban key.
        """

        return "+".join(self.actions) if self.actions else "noop"

    @property
    def attempt_key(self) -> tuple[str, str, str]:
        """RSIMem's ``(component, action, target)`` triple.

        Recuris keys its own ledger by ``(cluster_id, carrier, primitive)``; the two
        are the same shape -- a bannable unit of change -- with the cluster standing in
        for the target.
        """

        return (self.component, self.action, self.target)


@dataclass(frozen=True, slots=True)
class RecurisRound:
    """One gated round, ready to become update attempts."""

    round_number: int
    outcome: str
    plan_bundle_sha256: str
    verdict: Mapping[str, object]
    changes: tuple[RecurisChange, ...]
    ts: str
    ceilings: Mapping[str, object] | None = None
    schema_version: int = RECURIS_LEDGER_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != RECURIS_LEDGER_SCHEMA_VERSION:
            raise ValueError("unsupported Recuris ledger schema version")
        if type(self.round_number) is not int or self.round_number < 0:
            raise RecurisLedgerIncomplete("Recuris round number must be non-negative")
        if self.outcome not in _DECISION_BY_OUTCOME:
            raise RecurisLedgerIncomplete(
                f"unrecognised Recuris round outcome: {self.outcome!r}"
            )
        if not isinstance(self.plan_bundle_sha256, str) or not self.plan_bundle_sha256:
            raise RecurisLedgerIncomplete("Recuris round requires a plan bundle digest")
        object.__setattr__(self, "verdict", MappingProxyType(dict(self.verdict)))
        object.__setattr__(self, "ceilings", MappingProxyType(dict(self.ceilings or {})))
        object.__setattr__(self, "changes", tuple(self.changes))
        leaked = sorted(_PRIVATE_GATE_FIELDS.intersection(self.verdict))
        if leaked:
            raise RecurisLedgerIncomplete(
                "Recuris verdict carries private dev fields into the ledger: "
                + ",".join(leaked)
            )

    @property
    def decision(self) -> str:
        return _DECISION_BY_OUTCOME[self.outcome]

    @property
    def version(self) -> str:
        """Recuris' own package identity: ``M0``, ``M1``, ..."""

        return f"M{self.round_number}"

    @property
    def parent_version(self) -> str:
        return f"M{max(self.round_number - 1, 0)}"

    def verdict_evidence(self) -> Mapping[str, float]:
        """The numbers the gate itself decided on.

        Kept separate from :meth:`decision_evidence` because a round whose *verdict*
        carries no numbers cannot be calibrated, whereas ``ceilings`` are the
        configuration the gate ran under -- real evidence to record, but not a
        substitute for the decision's own quantities.
        """

        evidence: dict[str, float] = {}
        for key, value in self.verdict.items():
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                evidence[str(key)] = float(value)
            elif (
                isinstance(value, (list, tuple))
                and len(value) == 2
                and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)
            ):
                evidence[f"{key}_low"] = float(value[0])
                evidence[f"{key}_high"] = float(value[1])
            elif isinstance(value, Mapping):
                for nested_key, nested in value.items():
                    if isinstance(nested, bool) or not isinstance(nested, (int, float)):
                        continue
                    evidence[f"{key}.{nested_key}"] = float(nested)
        return MappingProxyType(evidence)

    def decision_evidence(self) -> Mapping[str, float]:
        """Everything recorded on the attempt: the verdict's numbers plus ceilings.

        Booleans are excluded even though Python types them as ints, a two-element
        ``ci`` is flattened to its bounds rather than dropped, and nested ``ceilings``
        numbers are namespaced.  Strings and matrices stay out.
        """

        evidence: dict[str, float] = dict(self.verdict_evidence())
        for key, value in self.ceilings.items():
            # ``ceilings`` sits beside the verdict in Recuris' record, not inside it,
            # and it is still a gate quantity, so it is namespaced rather than dropped.
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            evidence[f"ceilings.{key}"] = float(value)
        return MappingProxyType(evidence)

    def to_attempts(
        self,
        *,
        run_id: str,
        evidence_plane: str = EvidencePlane.BENCHMARK_AUDIT.value,
    ) -> tuple[UpdateAttempt, ...]:
        """One attempt per planned change, because each is separately bannable.

        ``evidence_plane`` defaults to the benchmark-audit plane: the gate's verdict
        comes from scored held-out evidence, not from the method's own runtime process,
        and labelling it pure-process would claim the learner saw what it did not.
        """

        if not self.changes:
            raise RecurisLedgerIncomplete(
                f"Recuris round {self.round_number} planned no change to record"
            )
        if not self.verdict_evidence():
            raise RecurisLedgerIncomplete(
                f"Recuris round {self.round_number} has no numeric gate evidence; "
                "a decision recorded without its quantities cannot be calibrated"
            )
        evidence = self.decision_evidence()
        candidate = self.version if self.decision == "accepted" else None
        return tuple(
            UpdateAttempt(
                attempt_key=change.attempt_key,
                # The signature is the calibration grouping key, so it names the thing
                # attempts are comparable by (the component) rather than the round --
                # including the round would stop any two attempts from ever pooling.
                signature=MappingProxyType(
                    {
                        "system": "recuris",
                        "component": change.component,
                        "plan_bundle_sha256": self.plan_bundle_sha256,
                    }
                ),
                parent_policy_version=self.parent_version,
                candidate_policy_version=candidate,
                decision=self.decision,
                decision_evidence=evidence,
                run_id=run_id,
                episode_id=f"round-{self.round_number}",
                evidence_plane=evidence_plane,
            )
            for change in self.changes
        )


def _round_from_record(record: Mapping[str, Any]) -> RecurisRound:
    if not isinstance(record, Mapping):
        raise RecurisLedgerIncomplete("Recuris ledger record must be an object")
    event_id = record.get("event_id")
    if not isinstance(event_id, str) or not event_id:
        raise RecurisLedgerIncomplete("Recuris ledger record lacks an event identity")
    if not isinstance(record.get("ts"), str) or not record["ts"]:
        raise RecurisLedgerIncomplete(f"Recuris ledger record {event_id} lacks a timestamp")
    round_number = record.get("round")
    if type(round_number) is not int or round_number < 0:
        raise RecurisLedgerIncomplete(f"Recuris ledger record {event_id} lacks a round number")
    outcome = record.get("outcome")
    if not isinstance(outcome, str) or not outcome:
        raise RecurisLedgerIncomplete(f"Recuris ledger record {event_id} lacks an outcome")
    # Recuris derives the event id as ``round:<rnd>:<outcome>``; a mismatch means the
    # record and its own identity disagree, which is not something to guess about.
    if event_id != f"round:{round_number}:{outcome}":
        raise RecurisLedgerIncomplete(
            f"Recuris ledger event identity disagrees with its content: {event_id}"
        )
    verdict = record.get("verdict")
    if not isinstance(verdict, Mapping):
        raise RecurisLedgerIncomplete(f"Recuris ledger record {event_id} lacks a verdict")
    digest = record.get("plan_bundle_sha256")
    if not isinstance(digest, str) or not digest:
        raise RecurisLedgerIncomplete(
            f"Recuris ledger record {event_id} lacks a plan bundle digest"
        )
    ceilings = record.get("ceilings") or {}
    if not isinstance(ceilings, Mapping):
        raise RecurisLedgerIncomplete(
            f"Recuris ledger record {event_id} has malformed ceilings"
        )
    plan_summary = record.get("plan_summary") or []
    if not isinstance(plan_summary, list):
        raise RecurisLedgerIncomplete(
            f"Recuris ledger record {event_id} has a malformed plan summary"
        )
    changes: list[RecurisChange] = []
    for entry in plan_summary:
        if not isinstance(entry, Mapping):
            raise RecurisLedgerIncomplete(
                f"Recuris ledger record {event_id} has a malformed change entry"
            )
        fixes = entry.get("fixes") or []
        if not isinstance(fixes, list) or any(not isinstance(item, str) for item in fixes):
            # Recuris writes the action names here, having already projected them from
            # the plan's fix dicts.  Coercing anything else (a dict, say) would mint a
            # plausible-looking ban key out of a record that is not the shape Recuris
            # writes, so the mismatch is refused instead.
            raise RecurisLedgerIncomplete(
                f"Recuris ledger record {event_id} has non-string fixes in its plan summary"
            )
        changes.append(
            RecurisChange(
                component=str(entry.get("component") or ""),
                target=str(entry.get("cluster") or entry.get("component") or ""),
                actions=tuple(fixes),
                tasks=tuple(str(item) for item in (entry.get("tasks") or ())),
            )
        )
    return RecurisRound(
        round_number=round_number,
        outcome=outcome,
        plan_bundle_sha256=digest,
        verdict=verdict,
        changes=tuple(changes),
        ts=str(record["ts"]),
        ceilings=ceilings,
    )


def read_ledger_events(run_dir: Path) -> tuple[RecurisRound, ...]:
    """Read the authoritative per-event ledger files, as Recuris writes them.

    The aggregate ``ledger.jsonl`` is a derived view that a crash can tear, which is
    why Recuris rebuilds it from these files and refuses to resume when they are
    missing.  Reading the authoritative form here means the same refusal applies to us.
    """

    root = Path(run_dir) / "ledger_events"
    if not root.is_dir():
        raise RecurisLedgerIncomplete(f"Recuris ledger events directory is absent: {root}")
    rounds: list[RecurisRound] = []
    seen: set[str] = set()
    for path in sorted(root.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RecurisLedgerIncomplete(f"invalid atomic ledger event: {path}") from exc
        event_id = record.get("event_id") if isinstance(record, Mapping) else None
        expected = hashlib.sha256(str(event_id).encode("utf-8")).hexdigest()
        if path.name != f"{expected}.json":
            raise RecurisLedgerIncomplete(
                f"atomic ledger event filename disagrees with its identity: {path}"
            )
        if event_id in seen:
            raise RecurisLedgerIncomplete(f"duplicate atomic ledger event: {event_id}")
        seen.add(str(event_id))
        rounds.append(_round_from_record(record))
    return tuple(sorted(rounds, key=lambda item: item.round_number))


def read_ledger_jsonl(path: Path) -> tuple[RecurisRound, ...]:
    """Read the derived aggregate, for callers that only kept ``ledger.jsonl``."""

    target = Path(path)
    if not target.is_file():
        raise RecurisLedgerIncomplete(f"Recuris ledger file is absent: {target}")
    rounds: list[RecurisRound] = []
    for line_number, raw in enumerate(
        target.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RecurisLedgerIncomplete(
                f"malformed Recuris ledger line {line_number}"
            ) from exc
        rounds.append(_round_from_record(record))
    return tuple(sorted(rounds, key=lambda item: item.round_number))


def record_campaign(
    rounds: Iterable[RecurisRound],
    *,
    ledger: CampaignLedger,
    run_id: str,
) -> tuple[str, ...]:
    """Record every planned change of every round, and return the attempt ids."""

    if not isinstance(ledger, CampaignLedger):
        raise TypeError("a Recuris campaign records into a CampaignLedger")
    attempt_ids: list[str] = []
    for round_ in rounds:
        for attempt in round_.to_attempts(run_id=run_id):
            attempt_ids.append(ledger.record(attempt))
    return tuple(attempt_ids)


def resolve_against_outcomes(
    rounds: Sequence[RecurisRound],
    *,
    ledger: CampaignLedger,
    run_id: str,
    observed_delta: float | None = None,
) -> tuple[str, ...]:
    """Backfill what each attempt did, using the round's own paired gate numbers.

    Recuris already computes the paired held-out net difference, so it is the honest
    observed delta; passing a constant instead would discard the measurement the
    campaign actually made.  A round with no numeric net is left unresolved rather
    than resolved to zero -- a missing measurement is not a measured no-effect.
    """

    resolved: list[str] = []
    for round_ in rounds:
        evidence = round_.decision_evidence()
        delta = observed_delta
        if delta is None:
            for key in ("net", "net_pp", "net_delta"):
                value = evidence.get(key)
                if value is not None:
                    delta = float(value)
                    break
        if delta is None:
            continue
        for change in round_.changes:
            ledger.resolve(change.attempt_key, float(delta))
            resolved.append(change.action)
    return tuple(resolved)


__all__ = [
    "RECURIS_LEDGER_SCHEMA_VERSION",
    "RecurisChange",
    "RecurisLedgerError",
    "RecurisLedgerIncomplete",
    "RecurisRound",
    "read_ledger_events",
    "read_ledger_jsonl",
    "record_campaign",
    "resolve_against_outcomes",
]
