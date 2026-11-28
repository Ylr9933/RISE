"""Content-free resource telemetry: what a run spent, per operation and in total.

``resource_telemetry`` is a declared feedback channel (``memory/feedback_channels.py``)
with no producer.  The channel exists because a cost-aware method has to be able to
see what its own memory system cost -- and because almost none of the surveyed
methods account for their evolution cost at all, which is exactly why an unmeasured
quantity must stay **visibly absent** rather than read as free.

Two rules carry that intent, and they are the whole reason this module is more than
a ``sum()``:

* ``None`` means *not measured*, never zero -- the same rule ``ResourceSample`` in
  ``campaign/ledger.py`` already states for attempts;
* a **partial** sum is never published as a total.  If three of five operations
  reported tokens, the total for tokens is ``None`` and ``coverage()`` says three;
  a partial number under a total's name reads as complete and would make a
  cost-aware method budget against a figure that silently omits half the run.

The metric vocabulary is ``RawResourceUsage``'s own field names plus the recorder's
``latency_ms``, and the vocabulary is *checked* against that dataclass rather than
copied, so adding a field there cannot be silently ignored here.
"""

from __future__ import annotations

import fcntl
import json
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from ..lifecycle import RawResourceUsage
from ._atomic_jsonl import replace_jsonl
from .evidence_planes import validate_pure_process_payload
from .operation_graph import OperationGraph, OperationRecord, OperationStatus

RESOURCE_TELEMETRY_SCHEMA_VERSION = 1

#: Fields ``RawResourceUsage`` types as optional, i.e. ``None`` means not measured.
OPTIONAL_USAGE_FIELDS: tuple[str, ...] = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "duration_ms",
)

#: Fields ``RawResourceUsage`` types as plain ints.  ``0`` is the only representation
#: of "none", so these are measured by contract; the distinction is stated here so
#: that a reader does not mistake them for the optional family above.
COUNTER_USAGE_FIELDS: tuple[str, ...] = (
    "model_requests",
    "retry_count",
    "storage_bytes",
)

#: Measured by the recorder itself for every operation (``operation_scope`` times the
#: scope), so it is available even when no provider usage was supplied at all.  This
#: is the one family an unwired live run can always satisfy.
LATENCY_FIELD = "latency_ms"


def _assert_vocabulary_matches_usage() -> None:
    """Fail loudly if ``RawResourceUsage`` grows a field this module ignores."""

    declared = set(RawResourceUsage.__dataclass_fields__) - {"schema_version"}
    classified = set(OPTIONAL_USAGE_FIELDS) | set(COUNTER_USAGE_FIELDS)
    if declared != classified:
        missing = sorted(declared - classified)
        unknown = sorted(classified - declared)
        raise RuntimeError(
            "resource telemetry vocabulary is out of date with RawResourceUsage"
            f" (unclassified={missing}, unknown={unknown})"
        )


_assert_vocabulary_matches_usage()

RESOURCE_METRICS: tuple[str, ...] = (
    *OPTIONAL_USAGE_FIELDS,
    *COUNTER_USAGE_FIELDS,
    LATENCY_FIELD,
)

_SAMPLE_PAYLOAD_KEYS = frozenset(
    {"operation_id", "kind", "episode_id", "policy_version", "status", "latency_ms", "usage"}
)
_TELEMETRY_PAYLOAD_KEYS = frozenset(
    {"schema_version", "record", "sample_count", "samples", "totals", "coverage"}
)


class ResourceMetric(StrEnum):
    """The families a consumer can declare it needs."""

    WALL_TIME = LATENCY_FIELD
    TOKENS = "tokens"
    PROVIDER_CALLS = "provider_calls"
    STORAGE = "storage_bytes"


#: Which concrete fields satisfy each declared family.  ``tokens`` is deliberately a
#: *family*: a method budgeting on tokens wants any of the token counters, and asking
#: for a specific cache counter would be a different question.
_FAMILY_FIELDS: Mapping[ResourceMetric, tuple[str, ...]] = MappingProxyType(
    {
        ResourceMetric.WALL_TIME: (LATENCY_FIELD,),
        ResourceMetric.TOKENS: (
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "reasoning_tokens",
        ),
        ResourceMetric.PROVIDER_CALLS: ("model_requests",),
        ResourceMetric.STORAGE: ("storage_bytes",),
    }
)


class ResourceTelemetryStarved(RuntimeError):
    """A declared resource family has nothing behind it, or only part of a run."""

    def __init__(self, missing: Iterable[str], detail: str = "") -> None:
        self.missing = tuple(sorted(set(missing)))
        self.detail = detail
        message = "resource telemetry is starved for: " + ",".join(self.missing)
        if detail:
            message += f" ({detail})"
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class ResourceTelemetrySample:
    """One operation's measured resource usage."""

    operation_id: str
    kind: str
    episode_id: str
    policy_version: str
    status: str
    latency_ms: int
    usage: RawResourceUsage
    schema_version: int = RESOURCE_TELEMETRY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != RESOURCE_TELEMETRY_SCHEMA_VERSION:
            raise ValueError("unsupported resource telemetry schema version")
        for value, name in (
            (self.operation_id, "operation identity"),
            (self.kind, "operation kind"),
            (self.episode_id, "episode identity"),
            (self.policy_version, "policy version"),
            (self.status, "operation status"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"resource telemetry sample {name} must not be empty")
        if type(self.latency_ms) is not int or self.latency_ms < 0:
            raise ValueError("resource telemetry latency must be a non-negative integer")
        if not isinstance(self.usage, RawResourceUsage):
            raise TypeError("resource telemetry sample needs RawResourceUsage")

    def measured(self, field: str) -> bool:
        """Whether this sample actually measured ``field``."""

        if field == LATENCY_FIELD:
            return True
        if field in COUNTER_USAGE_FIELDS:
            return True
        if field not in OPTIONAL_USAGE_FIELDS:
            raise ValueError(f"unknown resource field: {field}")
        return getattr(self.usage, field) is not None

    def value(self, field: str) -> int | None:
        if field == LATENCY_FIELD:
            return self.latency_ms
        if field in (*OPTIONAL_USAGE_FIELDS, *COUNTER_USAGE_FIELDS):
            return int(getattr(self.usage, field))
        raise ValueError(f"unknown resource field: {field}")

    def to_payload(self) -> dict[str, object]:
        return {
            "operation_id": self.operation_id,
            "kind": self.kind,
            "episode_id": self.episode_id,
            "policy_version": self.policy_version,
            "status": self.status,
            "latency_ms": self.latency_ms,
            "usage": self.usage.to_dict(),
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "ResourceTelemetrySample":
        undeclared = frozenset(str(key) for key in value) - _SAMPLE_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "resource telemetry sample has undeclared fields: "
                + ",".join(sorted(undeclared))
            )
        return cls(
            operation_id=str(value["operation_id"]),
            kind=str(value["kind"]),
            episode_id=str(value["episode_id"]),
            policy_version=str(value["policy_version"]),
            status=str(value["status"]),
            latency_ms=int(value["latency_ms"]),  # type: ignore[arg-type]
            usage=RawResourceUsage(**dict(value["usage"])),  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class ResourceTelemetry:
    """Per-operation samples plus totals that refuse to be partial."""

    samples: tuple[ResourceTelemetrySample, ...] = ()
    schema_version: int = RESOURCE_TELEMETRY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != RESOURCE_TELEMETRY_SCHEMA_VERSION:
            raise ValueError("unsupported resource telemetry schema version")
        object.__setattr__(self, "samples", tuple(self.samples))

    @property
    def sample_count(self) -> int:
        return len(self.samples)

    @property
    def is_empty(self) -> bool:
        return not self.samples

    def coverage(self, field: str) -> tuple[int, int]:
        """``(measured, total)`` for one field -- the honest companion to a total."""

        return (sum(1 for item in self.samples if item.measured(field)), len(self.samples))

    def total(self, field: str) -> int | None:
        """The sum, or ``None`` when any sample left it unmeasured.

        Returning a partial sum here would be the dishonest option: it carries a
        total's name while omitting whatever was not measured.
        """

        if not self.samples:
            return None
        if any(not item.measured(field) for item in self.samples):
            return None
        return sum(int(item.value(field) or 0) for item in self.samples)

    def values(self, field: str) -> tuple[int, ...]:
        """Only the measured values, for a caller that wants to see the gaps."""

        return tuple(
            int(item.value(field))
            for item in self.samples
            if item.measured(field) and item.value(field) is not None
        )

    def to_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "record": "resource_telemetry",
            "sample_count": len(self.samples),
            "samples": [item.to_payload() for item in self.samples],
            "totals": {field: self.total(field) for field in RESOURCE_METRICS},
            "coverage": {field: self.coverage(field)[0] for field in RESOURCE_METRICS},
        }
        validate_pure_process_payload(payload)
        return payload

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "ResourceTelemetry":
        undeclared = frozenset(str(key) for key in value) - _TELEMETRY_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "resource telemetry payload has undeclared fields: "
                + ",".join(sorted(undeclared))
            )
        return cls(
            samples=tuple(
                ResourceTelemetrySample.from_payload(item)
                for item in value.get("samples", ())
            ),
            schema_version=int(value["schema_version"]),  # type: ignore[arg-type]
        )

    def require(self, families: Iterable[ResourceMetric | str]) -> "ResourceTelemetry":
        """Fail closed unless every declared family is measured across the whole run.

        Three ways to be starved, and each one is a different mistake: no samples at
        all (the producer never ran), a family nothing measured (the provider usage
        was never supplied), and a family measured for only some operations (a total
        would be partial).
        """

        resolved = tuple(sorted({ResourceMetric(item) for item in families}, key=str))
        if not resolved:
            return self
        if not self.samples:
            raise ResourceTelemetryStarved(
                (family.value for family in resolved), "no resource samples were produced"
            )
        unmeasured: list[str] = []
        partial: list[str] = []
        for family in resolved:
            fields = _FAMILY_FIELDS[family]
            per_sample = [
                any(item.measured(field) for field in fields) for item in self.samples
            ]
            if not any(per_sample):
                unmeasured.append(family.value)
            elif not all(per_sample):
                partial.append(family.value)
        if partial:
            raise ResourceTelemetryStarved(
                [*unmeasured, *partial],
                "measured for only part of the run: " + ",".join(sorted(partial)),
            )
        if unmeasured:
            raise ResourceTelemetryStarved(unmeasured)
        return self


def build_resource_telemetry(operation_graph: OperationGraph) -> ResourceTelemetry:
    """Read the telemetry off the operation graph every run already records."""

    if not isinstance(operation_graph, OperationGraph):
        raise TypeError("resource telemetry requires an OperationGraph")
    return ResourceTelemetry(
        samples=tuple(_sample(operation) for operation in operation_graph.operations)
    )


def _sample(operation: OperationRecord) -> ResourceTelemetrySample:
    return ResourceTelemetrySample(
        operation_id=operation.operation_id,
        kind=operation.kind.value,
        episode_id=operation.context.episode_id,
        policy_version=operation.context.policy_version,
        status=OperationStatus(operation.status).value,
        latency_ms=operation.latency_ms,
        usage=operation.usage,
    )


def samples_for_episode(
    telemetry: ResourceTelemetry, episode_id: str
) -> Sequence[ResourceTelemetrySample]:
    """One episode's samples, so a per-episode cost can be totalled the same way."""

    return tuple(item for item in telemetry.samples if item.episode_id == episode_id)


class JsonResourceTelemetrySnapshot:
    """One content-free snapshot per run, rewritten atomically.

    A snapshot rather than an append log, on purpose: the totals must never be
    partial, so a run's telemetry is only meaningful as a whole and the file is
    replaced rather than appended to.  One record per line keeps it readable by the
    same newline-terminated convention as the sibling evidence files.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(os.path.abspath(os.path.expanduser(os.fspath(path))))
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def _guard(self) -> None:
        if self.path.is_symlink():
            raise ValueError("resource telemetry snapshot cannot be a symlink")
        if self.lock_path.is_symlink():
            raise ValueError("resource telemetry lock cannot be a symlink")

    def read(self) -> ResourceTelemetry:
        self._guard()
        if not self.path.exists():
            return ResourceTelemetry()
        records = [
            line for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if len(records) != 1:
            raise ValueError("resource telemetry snapshot must hold exactly one record")
        return ResourceTelemetry.from_payload(json.loads(records[0]))

    def write(self, telemetry: ResourceTelemetry) -> None:
        if not isinstance(telemetry, ResourceTelemetry):
            raise TypeError("resource telemetry snapshot accepts ResourceTelemetry only")
        self._guard()
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        canonical = json.dumps(
            telemetry.to_payload(), ensure_ascii=True, sort_keys=True, separators=(",", ":")
        )
        with self.lock_path.open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                replace_jsonl(
                    self.path, (canonical,), error_name="resource telemetry snapshot"
                )
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


__all__ = [
    "COUNTER_USAGE_FIELDS",
    "LATENCY_FIELD",
    "OPTIONAL_USAGE_FIELDS",
    "RESOURCE_METRICS",
    "RESOURCE_TELEMETRY_SCHEMA_VERSION",
    "JsonResourceTelemetrySnapshot",
    "ResourceMetric",
    "ResourceTelemetry",
    "ResourceTelemetrySample",
    "ResourceTelemetryStarved",
    "build_resource_telemetry",
    "samples_for_episode",
]
