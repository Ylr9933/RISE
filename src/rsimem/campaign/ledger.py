"""The campaign ledger: memory of the update process itself (gap D).

Layer 1 changes memory *content*.  Layer 2 changes the memory *system*, and this
module is the record of that process: one entry per attempt to change the system,
carrying what was tried, what the gate saw, what was decided, and what it cost.

The record is what makes an update operator able to learn from its own history
rather than repeat itself.  Two surveyed methods independently ask for exactly
this: Recuris re-injects review / lessons / ledger tail / changelog / regression
suspects each round and bans already-failed patches, and EvolveMem feeds the last
twelve ACCEPTED/REJECTED attempts back into its diagnosis prompt
(``evolution.py:566-577, 613``).  Neither ships it as a contract, so a campaign
here records it once and any operator can read it.

Two boundaries are enforced rather than documented:

* **Content.**  An entry may carry identifiers, numbers and a declared evidence
  plane -- never task material.  ``lessons`` in particular is natural language
  and could smuggle an answer, so every entry is scanned by normalized key
  before it is written, and a forbidden key fails the write closed.
* **Selection.**  ``blocked_attempt_keys`` is a do-not-repeat *record*, not a
  policy: it reports what was rejected, and the method decides whether to care.
  Layer 2 does not decide for the method (``docs/archive/legacy/layer2_architecture.md`` §1).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping

Decision = Literal["accepted", "rejected", "abstained"]

#: Keys that would carry task material into the update-process record.  Kept
#: local on purpose: importing the benchmark's own guard would point this module
#: at ``rsimem.benchmarks``, the layering inversion that was just removed.
_FORBIDDEN_KEYS = frozenset({
    "answer", "gold_answer", "golden_feedback", "grader", "judge", "official_score",
    "score", "hidden_answer", "reference_answer", "future_evaluation", "task_score",
    "raw_payload", "source_messages", "expected_actions", "nl_assertions",
})
_NORMALIZED_FORBIDDEN = frozenset(
    re.sub(r"[^a-z0-9]", "", key.lower()) for key in _FORBIDDEN_KEYS
)

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,255}$")


def _identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{name} must be a stable identifier")
    return value


def _digest(value: object) -> str:
    canonical = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _assert_content_free(value: object, *, path: str = "$") -> None:
    """Reject task material anywhere in an entry, by normalized key."""
    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if normalized in _NORMALIZED_FORBIDDEN:
                raise ValueError(
                    f"campaign ledger entry carries forbidden field at {path}: {key}"
                )
            _assert_content_free(child, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _assert_content_free(child, path=f"{path}[{index}]")


@dataclass(frozen=True, slots=True)
class ResourceSample:
    """What one attempt cost.  Gap C, in its minimal honest form.

    ``None`` means *not measured*, which is different from zero: no surveyed
    method accounts for its own evolution cost (MemPro excludes offline
    evolution calls outright), so an unmeasured value must stay visibly absent
    instead of reading as free.
    """

    input_tokens: int | None = None
    output_tokens: int | None = None
    wall_seconds: float | None = None
    provider_calls: int | None = None

    def __post_init__(self) -> None:
        for name in ("input_tokens", "output_tokens", "provider_calls"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"resource sample {name} must be a non-negative integer")
        if self.wall_seconds is not None and (
            not isinstance(self.wall_seconds, (int, float)) or self.wall_seconds < 0
        ):
            raise ValueError("resource sample wall_seconds must be non-negative")

    def payload(self) -> dict[str, object]:
        return {
            "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
            "wall_seconds": self.wall_seconds, "provider_calls": self.provider_calls,
        }

    @property
    def measured(self) -> bool:
        return any(
            value is not None
            for value in (self.input_tokens, self.output_tokens,
                          self.wall_seconds, self.provider_calls)
        )


@dataclass(frozen=True, slots=True)
class UpdateAttempt:
    """One attempt to change the memory system, and what came of it."""

    attempt_key: tuple[str, str, str]      # (component, action, target) -- bannable
    signature: Mapping[str, Any]           # grouping key for calibration (§5)
    parent_policy_version: str
    candidate_policy_version: str | None
    decision: Decision
    decision_evidence: Mapping[str, float]  # the quantities the gate used (§4)
    run_id: str
    episode_id: str
    evidence_plane: str
    cost: ResourceSample = ResourceSample()
    observed_delta: float | None = None     # backfilled by ``resolve``, for calibration

    def __post_init__(self) -> None:
        if (
            not isinstance(self.attempt_key, tuple)
            or len(self.attempt_key) != 3
            or not all(isinstance(part, str) and part for part in self.attempt_key)
        ):
            raise ValueError("attempt key must be a (component, action, target) triple")
        _identifier(self.parent_policy_version, "parent policy version")
        if self.candidate_policy_version is not None:
            _identifier(self.candidate_policy_version, "candidate policy version")
        if self.decision not in ("accepted", "rejected", "abstained"):
            raise ValueError("campaign decision must be accepted, rejected or abstained")
        if self.decision == "accepted" and self.candidate_policy_version is None:
            raise ValueError("an accepted attempt must name the candidate policy version")
        if not isinstance(self.signature, Mapping) or not self.signature:
            raise ValueError("attempt signature must be a non-empty mapping")
        _identifier(self.run_id, "run ID")
        _identifier(self.episode_id, "episode ID")
        _identifier(self.evidence_plane, "evidence plane")
        for key, value in self.decision_evidence.items():
            if not isinstance(key, str) or not isinstance(value, (int, float)):
                raise ValueError("decision evidence must map names to numbers")

    def payload(self) -> dict[str, object]:
        return {
            "attempt_key": list(self.attempt_key),
            "signature": dict(self.signature),
            "parent_policy_version": self.parent_policy_version,
            "candidate_policy_version": self.candidate_policy_version,
            "decision": self.decision,
            "decision_evidence": dict(self.decision_evidence),
            "run_id": self.run_id,
            "episode_id": self.episode_id,
            "evidence_plane": self.evidence_plane,
            "cost": self.cost.payload(),
            "observed_delta": self.observed_delta,
        }

    @property
    def attempt_id(self) -> str:
        return "campaign-attempt." + _digest(self.payload())[:40]


class CampaignLedger:
    """Append-only record of update attempts, plus the resolutions that follow.

    Written one JSON object per line, appended with ``O_APPEND`` and fsynced, so
    a killed campaign leaves every completed attempt readable -- the property
    that matters when a run dies hours in.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    # -- write ---------------------------------------------------------------
    def record(self, attempt: UpdateAttempt) -> str:
        self._append({"kind": "attempt", **attempt.payload()})
        return attempt.attempt_id

    def resolve(self, attempt_key: tuple[str, str, str], observed_delta: float) -> None:
        """Backfill what an attempt actually did, once the outcome is known."""
        if not isinstance(observed_delta, (int, float)):
            raise ValueError("observed delta must be a number")
        self._append({
            "kind": "resolution",
            "attempt_key": list(attempt_key),
            "observed_delta": float(observed_delta),
        })

    def _append(self, record: Mapping[str, object]) -> None:
        _assert_content_free(record)
        line = json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)

    # -- read ----------------------------------------------------------------
    def _records(self) -> tuple[dict[str, Any], ...]:
        if not self.path.is_file():
            return ()
        out: list[dict[str, Any]] = []
        for raw in self.path.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                out.append(json.loads(raw))
        return tuple(out)

    def attempts(self) -> tuple[UpdateAttempt, ...]:
        """Replay every attempt, with any resolution already folded in."""
        deltas: dict[tuple[str, str, str], float] = {
            tuple(record["attempt_key"]): record["observed_delta"]
            for record in self._records() if record.get("kind") == "resolution"
        }
        out: list[UpdateAttempt] = []
        for record in self._records():
            if record.get("kind") != "attempt":
                continue
            key = tuple(record["attempt_key"])
            out.append(UpdateAttempt(
                attempt_key=key,
                signature=record["signature"],
                parent_policy_version=record["parent_policy_version"],
                candidate_policy_version=record["candidate_policy_version"],
                decision=record["decision"],
                decision_evidence=record["decision_evidence"],
                run_id=record["run_id"],
                episode_id=record["episode_id"],
                evidence_plane=record["evidence_plane"],
                cost=ResourceSample(**record["cost"]),
                observed_delta=deltas.get(key, record.get("observed_delta")),
            ))
        return tuple(out)

    def blocked_attempt_keys(self) -> frozenset[tuple[str, str, str]]:
        """Attempts that must not be repeated: anything not accepted.

        This is a record, not a policy -- see the module docstring.
        """
        return frozenset(
            attempt.attempt_key for attempt in self.attempts()
            if attempt.decision != "accepted"
        )

    def recent(self, count: int) -> tuple[UpdateAttempt, ...]:
        """The most recent attempts, for re-injection into a diagnosis prompt."""
        if type(count) is not int or count < 1:
            raise ValueError("recent() needs a positive count")
        return self.attempts()[-count:]

    def observed_deltas_for(self, signature: Mapping[str, Any]) -> tuple[float, ...]:
        """Observed deltas of attempts sharing a signature -- calibration input.

        Deliberately excludes unresolved attempts rather than treating them as
        zero: a missing measurement is not a measured no-effect.
        """
        wanted = json.dumps(dict(signature), ensure_ascii=True, sort_keys=True)
        return tuple(
            attempt.observed_delta for attempt in self.attempts()
            if json.dumps(dict(attempt.signature), ensure_ascii=True, sort_keys=True) == wanted
            and attempt.observed_delta is not None
        )


__all__ = ["CampaignLedger", "Decision", "ResourceSample", "UpdateAttempt"]
