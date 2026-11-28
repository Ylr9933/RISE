"""The update-process channel: what the memory system itself has tried, and what happened.

``update_process_memory`` is the one channel that is *about the updater* rather than
about the task.  It is also the channel our central claim rests on: a memory system can
only improve its own update operator if that operator's input contains the record of its
own earlier updates.  So this module builds that record -- attempts, their gate
decisions, the quantities the gate used, and the observed effect once it is known -- and
hands it over as one content-free payload.

Two rules carry the intent, and they are why this is not a ``list(ledger.attempts())``:

* **A window is reported as a window.**  The record a prompt can hold is bounded, so the
  payload carries the last ``window`` attempts *together with* the total count and a
  ``truncated`` flag.  Recuris injects its ledger tail the same way but says nothing
  about the cut, which invites a reader to treat twelve lines as the whole history.
* **Absence is starvation, never an empty record.**  A consumer that declares it needs
  this channel and is handed "no attempts" has not been given a thinner instrument; it
  has been given a broken one, silently.  ``require`` refuses instead.

Everything here is content-free: identifiers, enum values, numbers and booleans.  The
attempt's own evidence is the *numbers* the gate used, never a policy's text.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from .evidence_planes import validate_pure_process_payload

UPDATE_PROCESS_MEMORY_SCHEMA_VERSION = 1

#: How many attempts a prompt-sized record keeps by default.  Chosen to match the size
#: of the records this is meant to replace (Recuris injects its last twelve ledger
#: lines), and reported honestly when it bites.
DEFAULT_WINDOW = 12

_ATTEMPT_PAYLOAD_KEYS = frozenset(
    {
        "attempt_id",
        "attempt_key",
        "parent_policy_version",
        "candidate_policy_version",
        "decision",
        "decision_evidence",
        "observed_delta",
        "resolved",
        "cost",
    }
)
_RECORD_PAYLOAD_KEYS = frozenset(
    {
        "schema_version",
        "record",
        "window",
        "total_attempts",
        "truncated",
        "blocked_keys",
        "decisions",
        "resolved_count",
        "attempts",
    }
)


class UpdateProcessStarved(RuntimeError):
    """A declared update-process requirement has nothing behind it."""

    def __init__(self, missing: Iterable[str], detail: str = "") -> None:
        self.missing = tuple(sorted(set(missing)))
        self.detail = detail
        message = "update-process memory is starved for: " + ",".join(self.missing)
        if detail:
            message += f" ({detail})"
        super().__init__(message)


class UpdateProcessRequirement(StrEnum):
    """What a consumer declares it cannot do without.

    ``DECISIONS`` is the minimum a self-improving updater needs (what was tried, and
    whether it survived); ``RESOLUTIONS`` additionally needs at least one attempt whose
    effect was actually measured; ``BLOCKED`` needs the do-not-repeat set to be
    meaningful, i.e. at least one attempt that was *not* accepted.
    """

    DECISIONS = "decisions"
    RESOLUTIONS = "resolutions"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class UpdateProcessAttempt:
    """One row of the update history, content-free."""

    attempt_id: str
    attempt_key: tuple[str, str, str]
    decision: str
    parent_policy_version: str
    candidate_policy_version: str | None = None
    # ``None`` rather than a ``MappingProxyType`` default: an immutable mapping is
    # unhashable and dataclasses reject it as a field default, so the mapping is frozen
    # in ``__post_init__`` instead.
    decision_evidence: Mapping[str, float] | None = None
    observed_delta: float | None = None
    cost: Mapping[str, object] | None = None
    schema_version: int = UPDATE_PROCESS_MEMORY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != UPDATE_PROCESS_MEMORY_SCHEMA_VERSION:
            raise ValueError("unsupported update-process schema version")
        for value, name in (
            (self.attempt_id, "attempt identity"),
            (self.parent_policy_version, "parent policy version"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"update-process {name} must not be empty")
        if (
            not isinstance(self.attempt_key, tuple)
            or len(self.attempt_key) != 3
            or not all(isinstance(part, str) and part for part in self.attempt_key)
        ):
            raise ValueError("update-process attempt key must be a (component, action, target) triple")
        if self.decision not in {"accepted", "rejected", "abstained"}:
            raise ValueError("update-process decision must be accepted, rejected or abstained")
        if self.candidate_policy_version is not None and not str(self.candidate_policy_version).strip():
            raise ValueError("update-process candidate policy version must not be empty")
        raw_evidence = dict(self.decision_evidence or {})
        if any(isinstance(value, bool) for value in raw_evidence.values()):
            raise TypeError("update-process evidence must be numeric, not boolean")
        object.__setattr__(
            self,
            "decision_evidence",
            MappingProxyType({str(key): float(value) for key, value in raw_evidence.items()}),
        )
        if self.observed_delta is not None and (
            isinstance(self.observed_delta, bool)
            or not isinstance(self.observed_delta, (int, float))
        ):
            raise TypeError("observed delta must be a number or None")
        if self.observed_delta is not None:
            object.__setattr__(self, "observed_delta", float(self.observed_delta))
        object.__setattr__(self, "cost", MappingProxyType(dict(self.cost or {})))

    @property
    def resolved(self) -> bool:
        """Whether the effect of this attempt was measured -- ``None`` is not zero."""

        return self.observed_delta is not None

    def to_payload(self) -> dict[str, object]:
        return {
            "attempt_id": self.attempt_id,
            "attempt_key": list(self.attempt_key),
            "parent_policy_version": self.parent_policy_version,
            "candidate_policy_version": self.candidate_policy_version,
            "decision": self.decision,
            "decision_evidence": dict(self.decision_evidence),
            "observed_delta": self.observed_delta,
            "resolved": self.resolved,
            "cost": dict(self.cost),
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "UpdateProcessAttempt":
        undeclared = frozenset(str(key) for key in value) - _ATTEMPT_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "update-process attempt payload has undeclared fields: "
                + ",".join(sorted(undeclared))
            )
        return cls(
            attempt_id=str(value["attempt_id"]),
            attempt_key=tuple(str(item) for item in value["attempt_key"]),  # type: ignore[arg-type]
            decision=str(value["decision"]),
            parent_policy_version=str(value["parent_policy_version"]),
            candidate_policy_version=(
                None
                if value.get("candidate_policy_version") is None
                else str(value["candidate_policy_version"])
            ),
            decision_evidence={
                str(key): float(item)  # type: ignore[arg-type]
                for key, item in dict(value.get("decision_evidence") or {}).items()
            },
            observed_delta=(
                None if value.get("observed_delta") is None else float(value["observed_delta"])  # type: ignore[arg-type]
            ),
            cost=dict(value.get("cost") or {}),
        )


@dataclass(frozen=True, slots=True)
class UpdateProcessHistory:
    """The bounded, content-free record of the memory system's own updates."""

    attempts: tuple[UpdateProcessAttempt, ...]
    total_attempts: int
    window: int = DEFAULT_WINDOW
    schema_version: int = UPDATE_PROCESS_MEMORY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != UPDATE_PROCESS_MEMORY_SCHEMA_VERSION:
            raise ValueError("unsupported update-process schema version")
        object.__setattr__(self, "attempts", tuple(self.attempts))
        if type(self.total_attempts) is not int or self.total_attempts < 0:
            raise ValueError("total attempts must be a non-negative integer")
        if type(self.window) is not int or self.window < 1:
            raise ValueError("update-process window must be a positive integer")
        if self.total_attempts < len(self.attempts):
            raise ValueError("total attempts cannot be fewer than the kept attempts")

    @property
    def truncated(self) -> bool:
        return self.total_attempts > len(self.attempts)

    @property
    def is_empty(self) -> bool:
        return not self.attempts

    @property
    def blocked_keys(self) -> tuple[tuple[str, str, str], ...]:
        """The do-not-repeat set: every attempt that was not accepted."""

        seen: list[tuple[str, str, str]] = []
        for attempt in self.attempts:
            if attempt.decision != "accepted" and attempt.attempt_key not in seen:
                seen.append(attempt.attempt_key)
        return tuple(seen)

    def decisions(self) -> Mapping[str, int]:
        counts: dict[str, int] = {}
        for attempt in self.attempts:
            counts[attempt.decision] = counts.get(attempt.decision, 0) + 1
        return MappingProxyType(counts)

    def resolved_attempts(self) -> tuple[UpdateProcessAttempt, ...]:
        return tuple(attempt for attempt in self.attempts if attempt.resolved)

    def to_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "record": "update_process_memory",
            "window": self.window,
            "total_attempts": self.total_attempts,
            "truncated": self.truncated,
            "blocked_keys": [list(key) for key in self.blocked_keys],
            "decisions": dict(self.decisions()),
            "resolved_count": len(self.resolved_attempts()),
            "attempts": [attempt.to_payload() for attempt in self.attempts],
        }
        validate_pure_process_payload(payload)
        return payload

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "UpdateProcessHistory":
        undeclared = frozenset(str(key) for key in value) - _RECORD_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "update-process payload has undeclared fields: " + ",".join(sorted(undeclared))
            )
        return cls(
            attempts=tuple(
                UpdateProcessAttempt.from_payload(item)
                for item in value.get("attempts", ())
            ),
            total_attempts=int(value["total_attempts"]),  # type: ignore[arg-type]
            window=int(value.get("window") or DEFAULT_WINDOW),
        )

    def channel_payload(self) -> dict[str, object]:
        """The ``{channel: value}`` shape the feedback channels already use."""

        return {"update_process_memory": self.to_payload()}

    def require(
        self, requirements: Iterable[UpdateProcessRequirement | str]
    ) -> "UpdateProcessHistory":
        """Fail closed unless every declared requirement is actually satisfied."""

        resolved = tuple(
            sorted({UpdateProcessRequirement(item) for item in requirements}, key=str)
        )
        if not resolved:
            return self
        if self.is_empty:
            raise UpdateProcessStarved(
                (item.value for item in resolved),
                "the record holds no update attempts at all",
            )
        missing: list[str] = []
        for requirement in resolved:
            if requirement is UpdateProcessRequirement.DECISIONS:
                continue  # non-empty attempts already satisfy it
            if requirement is UpdateProcessRequirement.RESOLUTIONS:
                if not self.resolved_attempts():
                    missing.append(requirement.value)
            elif requirement is UpdateProcessRequirement.BLOCKED:
                if not self.blocked_keys:
                    missing.append(requirement.value)
        if missing:
            raise UpdateProcessStarved(missing)
        return self


def build_update_process_memory(
    ledger: Any,
    *,
    window: int = DEFAULT_WINDOW,
) -> UpdateProcessHistory:
    """Read a ``CampaignLedger`` into the bounded update-process record.

    The ledger is the authoritative cross-round record, so this only *reads* it: a
    producer that could invent an attempt would be able to fabricate the very history
    the updater is supposed to learn from.
    """

    if type(window) is not int or window < 1:
        raise ValueError("update-process window must be a positive integer")
    from ..campaign.ledger import CampaignLedger, UpdateAttempt

    if not isinstance(ledger, CampaignLedger):
        raise TypeError("update-process memory reads a CampaignLedger")
    attempts = ledger.attempts()
    kept = attempts[-window:] if len(attempts) > window else attempts
    return UpdateProcessHistory(
        attempts=tuple(_attempt_row(item, UpdateAttempt) for item in kept),
        total_attempts=len(attempts),
        window=window,
    )


def _attempt_row(attempt: Any, attempt_type: type) -> UpdateProcessAttempt:
    if not isinstance(attempt, attempt_type):
        raise TypeError("update-process memory reads UpdateAttempt records")
    return UpdateProcessAttempt(
        attempt_id=attempt.attempt_id,
        attempt_key=tuple(attempt.attempt_key),  # type: ignore[arg-type]
        decision=attempt.decision,
        parent_policy_version=attempt.parent_policy_version,
        candidate_policy_version=attempt.candidate_policy_version,
        decision_evidence=dict(attempt.decision_evidence),
        observed_delta=attempt.observed_delta,
        cost=dict(attempt.cost.payload()),
    )


__all__ = [
    "DEFAULT_WINDOW",
    "UPDATE_PROCESS_MEMORY_SCHEMA_VERSION",
    "UpdateProcessAttempt",
    "UpdateProcessHistory",
    "UpdateProcessRequirement",
    "UpdateProcessStarved",
    "build_update_process_memory",
]
