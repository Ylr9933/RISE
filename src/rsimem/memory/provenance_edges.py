"""Content-free provenance edges: the join between the two evidence planes.

Two content-free evidence planes already exist and are already produced by a live
run:

* the **write-time** plane -- :mod:`rsimem.memory.operation_graph` -- records
  artifacts, operations (with ``parent_operation_ids``), and mutation edges;
* the **use-time** plane -- :mod:`rsimem.memory.use_attribution` -- records
  retrieval/injection/use/outcome joins per observation of an artifact.

Neither plane, on its own, is the thing a method needs.  A method that improves
its own memory by looking at its past needs the **graph**: which artifact came
from which source, which operation consumed which artifact, and where the
terminal outcome attaches.  That graph is the ``provenance_joins`` feedback
channel, and it is *structure*, not reward -- retrieval events are useful as
edges of a DAG even though they are useless as a reward signal.

This module is the single production point for that graph.  It deliberately adds
no new classification vocabulary: edge kinds are keyed off the existing
``OperationKind``/``OutcomeEvidenceKind`` enums, and every edge is built from
identifiers that the two planes already emit.

Fail-closed rule
----------------

A method that declares it needs provenance and receives an *empty* graph has not
been given a thinner instrument -- it has been given a broken one, silently.  The
known failure mode in the literature is exactly this: a Q-over-DAG learner whose
DAG comes out empty degenerates to a single-step EMA over the terminal outcome
while still reporting success.  :meth:`ProvenanceJoinSet.require` therefore
raises :class:`ProvenanceStarved` instead of returning an empty graph, mirroring
the fail-closed behaviour of the feedback-channel resolver ("cannot supply
channel" is an error, never a silent downgrade).

The payload is content-free by construction: a closed key set, values limited to
identifiers, enum values, integers, booleans and ``None``.  Free-form metadata
never enters, so no prompt/response/answer text can leak through the graph.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Iterator, Mapping

from ._atomic_jsonl import replace_jsonl
from .evidence_planes import validate_pure_process_payload
from .operation_graph import (
    MutationEdge,
    OperationGraph,
    OperationKind,
    OperationStatus,
)
from .use_attribution import MemoryUseEvidence, OutcomeEvidenceKind

PROVENANCE_JOIN_SCHEMA_VERSION = 1

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}$")


class ProvenanceEdgeKind(StrEnum):
    """How two identifiers came to be related.

    ``DERIVATION`` is the operation-level parent edge (an operation that consumed
    another operation's decision), ``WRITE_TIME`` is artifact-level provenance
    inside one operation, ``MUTATION`` is a proposal becoming a durable write,
    and the remaining four are the use-time chain
    retrieval -> injection -> use -> outcome.
    """

    DERIVATION = "derivation"
    WRITE_TIME = "write_time"
    MUTATION = "mutation"
    RETRIEVAL = "retrieval"
    INJECTION = "injection"
    USE = "use"
    OUTCOME = "outcome"


class ProvenanceRequirement(StrEnum):
    """What a consumer declares it cannot do without."""

    WRITE_TIME = "write_time"
    USE_TIME = "use_time"
    OUTCOME = "outcome"


_WRITE_TIME_KINDS = frozenset(
    {
        ProvenanceEdgeKind.DERIVATION,
        ProvenanceEdgeKind.WRITE_TIME,
        ProvenanceEdgeKind.MUTATION,
    }
)
_USE_TIME_KINDS = frozenset(
    {
        ProvenanceEdgeKind.RETRIEVAL,
        ProvenanceEdgeKind.INJECTION,
        ProvenanceEdgeKind.USE,
    }
)
_OUTCOME_KINDS = frozenset({ProvenanceEdgeKind.OUTCOME})

_REQUIREMENT_KINDS: Mapping[ProvenanceRequirement, frozenset[ProvenanceEdgeKind]] = (
    MappingProxyType(
        {
            ProvenanceRequirement.WRITE_TIME: _WRITE_TIME_KINDS,
            ProvenanceRequirement.USE_TIME: _USE_TIME_KINDS,
            ProvenanceRequirement.OUTCOME: _OUTCOME_KINDS,
        }
    )
)

#: Which artifact-level edge an operation contributes, if any.  Operations that
#: produce only decisions (validation, target resolution, internal decisions) and
#: pure read paths contribute no artifact edge; their ordering is still carried by
#: ``DERIVATION`` edges, so nothing about the DAG is lost.
_EDGE_KIND_BY_OPERATION: Mapping[OperationKind, ProvenanceEdgeKind] = MappingProxyType(
    {
        OperationKind.SOURCE_OBSERVATION: ProvenanceEdgeKind.WRITE_TIME,
        OperationKind.FACT_EXTRACTION: ProvenanceEdgeKind.WRITE_TIME,
        OperationKind.SUPERSESSION: ProvenanceEdgeKind.WRITE_TIME,
        OperationKind.RECOVERY: ProvenanceEdgeKind.WRITE_TIME,
        OperationKind.RETRIEVAL: ProvenanceEdgeKind.RETRIEVAL,
        OperationKind.RELATED_MEMORY_RETRIEVAL: ProvenanceEdgeKind.RETRIEVAL,
        OperationKind.INJECTION: ProvenanceEdgeKind.INJECTION,
        OperationKind.USE: ProvenanceEdgeKind.USE,
        OperationKind.TOOL_BEHAVIOR: ProvenanceEdgeKind.USE,
        OperationKind.DOWNSTREAM_OUTCOME: ProvenanceEdgeKind.OUTCOME,
    }
)

_EDGE_PAYLOAD_KEYS = frozenset(
    {
        "schema_version",
        "edge_id",
        "kind",
        "parent_id",
        "child_id",
        "parent_kind",
        "child_kind",
        "operation_id",
        "policy_version",
        "status",
        "reason_code",
    }
)
_OUTCOME_PAYLOAD_KEYS = frozenset(
    {
        "schema_version",
        "outcome_id",
        "operation_id",
        "kind",
        "success",
        "evidence_id",
    }
)
_JOIN_PAYLOAD_KEYS = frozenset(
    {
        "schema_version",
        "record",
        "edge_count",
        "edges",
        "outcome",
    }
)

_MAX_EDGES = 4096


class ProvenanceStarved(RuntimeError):
    """A declared provenance requirement cannot be satisfied.

    This is information starvation, not an empty result: the caller asked for
    structure that the run did not produce, and silently returning an empty graph
    would let the consumer degenerate without noticing.
    """

    def __init__(
        self,
        requirements: Iterable[ProvenanceRequirement],
        missing: Iterable[str],
    ) -> None:
        self.requirements = tuple(sorted(item.value for item in requirements))
        self.missing = tuple(sorted(missing))
        super().__init__(
            "provenance information is starved: requirement(s) "
            + ",".join(self.requirements)
            + " produced no edge of kind "
            + ",".join(self.missing)
        )


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _stable_id(prefix: str, value: object) -> str:
    return f"{prefix}.{_digest(value)[:40]}"


def _require_identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{name} must be a stable identifier")
    return value


def _optional_identifier(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _require_identifier(value, name)


@dataclass(frozen=True, slots=True)
class ProvenanceEdge:
    """One directed, content-free relation between two identifiers."""

    edge_id: str
    kind: ProvenanceEdgeKind
    parent_id: str
    child_id: str
    operation_id: str | None = None
    parent_kind: str | None = None
    child_kind: str | None = None
    policy_version: str | None = None
    status: str | None = None
    reason_code: str | None = None
    schema_version: int = PROVENANCE_JOIN_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != PROVENANCE_JOIN_SCHEMA_VERSION:
            raise ValueError("unsupported provenance edge schema version")
        object.__setattr__(self, "kind", ProvenanceEdgeKind(self.kind))
        _require_identifier(self.parent_id, "provenance parent ID")
        _require_identifier(self.child_id, "provenance child ID")
        _optional_identifier(self.operation_id, "provenance operation ID")
        _optional_identifier(self.policy_version, "provenance policy version")
        _optional_identifier(self.parent_kind, "provenance parent kind")
        _optional_identifier(self.child_kind, "provenance child kind")
        _optional_identifier(self.status, "provenance status")
        _optional_identifier(self.reason_code, "provenance reason code")
        if self.edge_id != _stable_id("provenance-edge", self._identity()):
            raise ValueError("provenance edge ID mismatch")

    def _identity(self) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "parent_id": self.parent_id,
            "child_id": self.child_id,
            "operation_id": self.operation_id,
            "policy_version": self.policy_version,
        }

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "edge_id": self.edge_id,
            "kind": self.kind.value,
            "parent_id": self.parent_id,
            "child_id": self.child_id,
            "parent_kind": self.parent_kind,
            "child_kind": self.child_kind,
            "operation_id": self.operation_id,
            "policy_version": self.policy_version,
            "status": self.status,
            "reason_code": self.reason_code,
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "ProvenanceEdge":
        return cls(
            edge_id=str(value["edge_id"]),
            kind=ProvenanceEdgeKind(value["kind"]),
            parent_id=str(value["parent_id"]),
            child_id=str(value["child_id"]),
            operation_id=_payload_optional(value.get("operation_id")),
            parent_kind=_payload_optional(value.get("parent_kind")),
            child_kind=_payload_optional(value.get("child_kind")),
            policy_version=_payload_optional(value.get("policy_version")),
            status=_payload_optional(value.get("status")),
            reason_code=_payload_optional(value.get("reason_code")),
            schema_version=int(value["schema_version"]),
        )


@dataclass(frozen=True, slots=True)
class ProvenanceOutcome:
    """The terminal evaluation attached to the graph.

    This is reward, not structure, and it is kept separate on purpose: the
    channel's value to a Q-over-DAG learner is the graph, while the reward still
    comes from the benchmark's outcome surface.
    """

    outcome_id: str
    operation_id: str
    kind: OutcomeEvidenceKind | None
    success: bool | None
    evidence_id: str
    schema_version: int = PROVENANCE_JOIN_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != PROVENANCE_JOIN_SCHEMA_VERSION:
            raise ValueError("unsupported provenance outcome schema version")
        _require_identifier(self.operation_id, "provenance outcome operation ID")
        _require_identifier(self.evidence_id, "provenance outcome evidence ID")
        if self.kind is not None:
            object.__setattr__(self, "kind", OutcomeEvidenceKind(self.kind))
            if self.kind is OutcomeEvidenceKind.WEAK_STRING_MATCH:
                raise ValueError(
                    "weak string match is not attributable and cannot be an outcome"
                )
        if self.success is not None and type(self.success) is not bool:
            raise TypeError("provenance outcome success must be bool or None")
        if self.outcome_id != _stable_id("provenance-outcome", self._identity()):
            raise ValueError("provenance outcome ID mismatch")

    def _identity(self) -> dict[str, object]:
        return {
            "operation_id": self.operation_id,
            "kind": self.kind.value if self.kind is not None else None,
            "success": self.success,
            "evidence_id": self.evidence_id,
        }

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "outcome_id": self.outcome_id,
            "operation_id": self.operation_id,
            "kind": self.kind.value if self.kind is not None else None,
            "success": self.success,
            "evidence_id": self.evidence_id,
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "ProvenanceOutcome":
        raw_kind = value.get("kind")
        return cls(
            outcome_id=str(value["outcome_id"]),
            operation_id=str(value["operation_id"]),
            kind=OutcomeEvidenceKind(raw_kind) if raw_kind is not None else None,
            success=(value["success"] if value.get("success") is not None else None),
            evidence_id=str(value["evidence_id"]),
            schema_version=int(value["schema_version"]),
        )


def _payload_optional(value: object) -> str | None:
    return None if value is None else str(value)


@dataclass(frozen=True, slots=True)
class ProvenanceJoinSet:
    """A canonical, content-free provenance graph."""

    edges: tuple[ProvenanceEdge, ...] = ()
    outcome: ProvenanceOutcome | None = None
    schema_version: int = PROVENANCE_JOIN_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != PROVENANCE_JOIN_SCHEMA_VERSION:
            raise ValueError("unsupported provenance join schema version")
        if len(self.edges) > _MAX_EDGES:
            raise ValueError("provenance join set exceeds the bounded edge count")
        by_id: dict[str, ProvenanceEdge] = {}
        for edge in self.edges:
            existing = by_id.get(edge.edge_id)
            if existing is not None and existing.to_payload() != edge.to_payload():
                raise ValueError("conflicting provenance edges share an edge ID")
            by_id[edge.edge_id] = edge
        canonical = tuple(by_id[key] for key in sorted(by_id))
        object.__setattr__(self, "edges", canonical)
        if self.outcome is not None and not isinstance(self.outcome, ProvenanceOutcome):
            raise TypeError("provenance join set outcome must be ProvenanceOutcome")

    @property
    def edge_count(self) -> int:
        return len(self.edges)

    @property
    def is_empty(self) -> bool:
        return not self.edges and self.outcome is None

    def edge_kinds(self) -> frozenset[ProvenanceEdgeKind]:
        return frozenset(edge.kind for edge in self.edges)

    def children_of(self, parent_id: str) -> tuple[ProvenanceEdge, ...]:
        return tuple(edge for edge in self.edges if edge.parent_id == parent_id)

    def parents_of(self, child_id: str) -> tuple[ProvenanceEdge, ...]:
        return tuple(edge for edge in self.edges if edge.child_id == child_id)

    def terminal_artifact_ids(self) -> tuple[str, ...]:
        """Children that are never themselves a parent -- the DAG's sinks."""

        parents = {edge.parent_id for edge in self.edges}
        return tuple(sorted({edge.child_id for edge in self.edges} - parents))

    def with_edges(self, extra: Iterable[ProvenanceEdge]) -> "ProvenanceJoinSet":
        return ProvenanceJoinSet(
            edges=(*self.edges, *tuple(extra)),
            outcome=self.outcome,
        )

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "record": "provenance_joins",
            "edge_count": len(self.edges),
            "edges": [edge.to_payload() for edge in self.edges],
            "outcome": self.outcome.to_payload() if self.outcome is not None else None,
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "ProvenanceJoinSet":
        _assert_closed_payload(value)
        raw_outcome = value.get("outcome")
        return cls(
            edges=tuple(
                ProvenanceEdge.from_payload(item) for item in value.get("edges", ())
            ),
            outcome=(
                ProvenanceOutcome.from_payload(raw_outcome)
                if raw_outcome is not None
                else None
            ),
            schema_version=int(value["schema_version"]),
        )

    def require(
        self,
        requirements: Iterable[ProvenanceRequirement],
    ) -> "ProvenanceJoinSet":
        """Fail closed when a declared requirement produced nothing."""

        resolved = tuple(
            sorted({ProvenanceRequirement(item) for item in requirements}, key=str)
        )
        if not resolved:
            return self
        present = self.edge_kinds()
        missing: set[str] = set()
        for requirement in resolved:
            wanted = _REQUIREMENT_KINDS[requirement]
            satisfied = bool(present.intersection(wanted))
            if requirement is ProvenanceRequirement.OUTCOME and self.outcome is not None:
                satisfied = True
            if not satisfied:
                missing.update(kind.value for kind in wanted)
        if missing:
            raise ProvenanceStarved(resolved, missing)
        return self


def edges_from_operation_graph(graph: OperationGraph) -> tuple[ProvenanceEdge, ...]:
    """Write-time provenance: derivation, artifact-level writes, mutations."""

    if not isinstance(graph, OperationGraph):
        raise TypeError("provenance edges require an OperationGraph")
    artifact_kinds = {item.artifact_id: item.kind.value for item in graph.artifacts}
    edges: list[ProvenanceEdge] = []
    for operation in graph.operations:
        policy_version = operation.context.policy_version
        for parent_id in operation.parent_operation_ids:
            edges.append(
                _edge(
                    ProvenanceEdgeKind.DERIVATION,
                    parent_id=parent_id,
                    child_id=operation.operation_id,
                    operation_id=operation.operation_id,
                    policy_version=policy_version,
                    status=operation.status.value,
                    reason_code=operation.reason_code,
                )
            )
        mapped = _EDGE_KIND_BY_OPERATION.get(operation.kind)
        if mapped is None or operation.status is not OperationStatus.SUCCESS:
            # A failed or decision-only operation produces no artifact edge; the
            # failure is carried by the operation record and its DERIVATION edge.
            continue
        for input_id in operation.input_artifact_ids:
            for output_id in operation.output_artifact_ids:
                edges.append(
                    _edge(
                        mapped,
                        parent_id=input_id,
                        child_id=output_id,
                        operation_id=operation.operation_id,
                        policy_version=policy_version,
                        status=operation.status.value,
                        reason_code=operation.reason_code,
                        parent_kind=artifact_kinds.get(input_id),
                        child_kind=artifact_kinds.get(output_id),
                    )
                )
    policies = {
        item.operation_id: item.context.policy_version for item in graph.operations
    }
    for mutation in graph.mutations:
        edges.extend(_mutation_edges(mutation, policies))
    return tuple(edges)


def _mutation_edges(
    mutation: MutationEdge,
    policies: Mapping[str, str],
) -> tuple[ProvenanceEdge, ...]:
    if mutation.target_artifact_id is None:
        # A ``NONE`` mutation is an explicit no-op; it contributes no edge and is
        # therefore invisible to consumers, which is why the record keeps its
        # reason code on the operation instead.
        return ()
    policy_version = policies.get(mutation.operation_id)
    return tuple(
        _edge(
            ProvenanceEdgeKind.MUTATION,
            parent_id=proposal_id,
            child_id=mutation.target_artifact_id,
            operation_id=mutation.operation_id,
            policy_version=policy_version,
            status=OperationStatus.SUCCESS.value,
            reason_code=None,
        )
        for proposal_id in mutation.proposal_operation_ids
    )


def edges_from_memory_use(
    evidence: MemoryUseEvidence,
) -> tuple[ProvenanceEdge, ...]:
    """Use-time provenance: retrieval -> injection -> use -> outcome."""

    if not isinstance(evidence, MemoryUseEvidence):
        raise TypeError("provenance edges require MemoryUseEvidence")
    edges: list[ProvenanceEdge] = []
    chain = (
        (
            ProvenanceEdgeKind.RETRIEVAL,
            evidence.retrieval_operation_id,
            evidence.retrieved_artifact_ids,
        ),
        (
            ProvenanceEdgeKind.INJECTION,
            evidence.injection_operation_id,
            evidence.injected_artifact_ids,
        ),
        (
            ProvenanceEdgeKind.USE,
            evidence.downstream_operation_id,
            evidence.used_artifact_ids,
        ),
    )
    for kind, operation_id, artifact_ids in chain:
        if operation_id is None:
            continue
        for artifact_id in artifact_ids:
            edges.append(
                _edge(
                    kind,
                    parent_id=operation_id,
                    child_id=artifact_id,
                    operation_id=operation_id,
                    policy_version=None,
                    status=None,
                    reason_code=None,
                )
            )
    if evidence.outcome_operation_id is not None and evidence.outcome_kind is not None:
        for artifact_id in evidence.artifact_ids:
            edges.append(
                _edge(
                    ProvenanceEdgeKind.OUTCOME,
                    parent_id=evidence.outcome_operation_id,
                    child_id=artifact_id,
                    operation_id=evidence.outcome_operation_id,
                    policy_version=None,
                    status=None,
                    reason_code=None,
                )
            )
    return tuple(edges)


def outcome_from_memory_use(
    evidence: MemoryUseEvidence,
) -> ProvenanceOutcome | None:
    if evidence.outcome_operation_id is None or evidence.outcome_kind is None:
        return None
    return ProvenanceOutcome(
        outcome_id=_stable_id(
            "provenance-outcome",
            {
                "operation_id": evidence.outcome_operation_id,
                "kind": evidence.outcome_kind.value,
                "success": evidence.outcome_success,
                "evidence_id": evidence.evidence_id,
            },
        ),
        operation_id=evidence.outcome_operation_id,
        kind=evidence.outcome_kind,
        success=evidence.outcome_success,
        evidence_id=evidence.evidence_id,
    )


def _edge(
    kind: ProvenanceEdgeKind,
    *,
    parent_id: str,
    child_id: str,
    operation_id: str | None,
    policy_version: str | None,
    status: str | None,
    reason_code: str | None,
    parent_kind: str | None = None,
    child_kind: str | None = None,
) -> ProvenanceEdge:
    identity = {
        "kind": kind.value,
        "parent_id": parent_id,
        "child_id": child_id,
        "operation_id": operation_id,
        "policy_version": policy_version,
    }
    return ProvenanceEdge(
        edge_id=_stable_id("provenance-edge", identity),
        kind=kind,
        parent_id=parent_id,
        child_id=child_id,
        operation_id=operation_id,
        parent_kind=parent_kind,
        child_kind=child_kind,
        policy_version=policy_version,
        status=status,
        reason_code=reason_code,
    )


def build_provenance_joins(
    *,
    operation_graph: OperationGraph | None = None,
    memory_use: Iterable[MemoryUseEvidence] = (),
    require: Iterable[ProvenanceRequirement] = (),
) -> ProvenanceJoinSet:
    """Join both evidence planes into the graph, then apply the fail-closed rule."""

    edges: list[ProvenanceEdge] = []
    outcome: ProvenanceOutcome | None = None
    if operation_graph is not None:
        edges.extend(edges_from_operation_graph(operation_graph))
    for evidence in memory_use:
        edges.extend(edges_from_memory_use(evidence))
        candidate = outcome_from_memory_use(evidence)
        if candidate is not None:
            if outcome is not None and outcome.outcome_id != candidate.outcome_id:
                raise ValueError(
                    "provenance join set would carry two terminal outcomes"
                )
            outcome = candidate
    joins = ProvenanceJoinSet(edges=tuple(edges), outcome=outcome)
    joins.to_payload()  # closes the content-free key set before anything is returned
    validate_pure_process_payload(joins.to_payload())
    return joins.require(require)


def _closed_keys(payload: Mapping[str, Any]) -> frozenset[str]:
    return frozenset(str(key) for key in payload)


def _assert_closed_payload(payload: Mapping[str, Any]) -> None:
    """Reject any payload whose key set escapes the declared schema."""

    keys = _closed_keys(payload)
    if not keys.issubset(_JOIN_PAYLOAD_KEYS):
        raise ValueError(
            "provenance join payload has undeclared fields: "
            + ",".join(sorted(keys - _JOIN_PAYLOAD_KEYS))
        )
    for edge in payload.get("edges", ()):
        if not isinstance(edge, Mapping) or not _closed_keys(edge).issubset(
            _EDGE_PAYLOAD_KEYS
        ):
            raise ValueError("provenance edge payload has undeclared fields")
    outcome = payload.get("outcome")
    if outcome is not None:
        if not isinstance(outcome, Mapping) or not _closed_keys(outcome).issubset(
            _OUTCOME_PAYLOAD_KEYS
        ):
            raise ValueError("provenance outcome payload has undeclared fields")


class JsonProvenanceJoinLog:
    """Crash-safe append-only log of a run's edges and terminal outcomes.

    Edges are deduplicated by ID and never removed, so the log is monotone.  A
    run contains one terminal outcome *per graded episode*, so outcomes are keyed
    by outcome ID and many are allowed; :meth:`for_outcome` reassembles the
    episode-scoped :class:`ProvenanceJoinSet` a learner consumes.

    Each append rewrites the file atomically under its lock, so a run's write
    cost is quadratic in its own edge count.  That is bounded by the run's
    operation count and keeps the on-disk file a single consistent graph, which
    is what a consumer reads; if a run ever makes this measurable, switch to
    append-only records plus a compaction step.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(os.path.abspath(os.path.expanduser(os.fspath(path))))
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self._edges: dict[str, str] = {}
        self._outcomes: dict[str, str] = {}
        self._load()

    @staticmethod
    def _canonical(value: Mapping[str, object]) -> str:
        return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))

    def _load(self) -> None:
        if self.path.is_symlink():
            raise ValueError("provenance join log cannot be a symlink")
        if not self.path.exists():
            return
        for line_number, line in enumerate(
            self.path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                payload = record["payload"]
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError(
                    f"malformed provenance join record at line {line_number}"
                ) from exc
            if record.get("record") == "edge":
                edge = ProvenanceEdge.from_payload(payload)
                canonical = self._canonical(edge.to_payload())
                previous = self._edges.get(edge.edge_id)
                if previous is not None and previous != canonical:
                    raise ValueError("conflicting provenance edge evidence")
                self._edges[edge.edge_id] = canonical
            elif record.get("record") == "outcome":
                outcome = ProvenanceOutcome.from_payload(payload)
                canonical = self._canonical(outcome.to_payload())
                previous = self._outcomes.get(outcome.outcome_id)
                if previous is not None and previous != canonical:
                    raise ValueError("conflicting provenance outcome evidence")
                self._outcomes[outcome.outcome_id] = canonical
            else:
                raise ValueError(
                    f"unknown provenance join record at line {line_number}"
                )

    def _reload_locked(self) -> None:
        self._edges.clear()
        self._outcomes.clear()
        self._load()

    def _read_locked(self) -> tuple[tuple[ProvenanceEdge, ...], tuple[ProvenanceOutcome, ...]]:
        return (
            tuple(
                ProvenanceEdge.from_payload(json.loads(value))
                for value in self._edges.values()
            ),
            tuple(
                ProvenanceOutcome.from_payload(json.loads(value))
                for value in self._outcomes.values()
            ),
        )

    def edges(self) -> tuple[ProvenanceEdge, ...]:
        with self._lease(shared=True):
            self._reload_locked()
            return self._read_locked()[0]

    def outcomes(self) -> tuple[ProvenanceOutcome, ...]:
        with self._lease(shared=True):
            self._reload_locked()
            return self._read_locked()[1]

    def for_outcome(self, outcome_id: str) -> ProvenanceJoinSet:
        """The episode-scoped graph: all edges plus one terminal outcome."""

        _require_identifier(outcome_id, "provenance outcome ID")
        with self._lease(shared=True):
            self._reload_locked()
            edges, outcomes = self._read_locked()
            matched = [item for item in outcomes if item.outcome_id == outcome_id]
            if not matched:
                raise KeyError(f"unknown provenance outcome: {outcome_id}")
            return ProvenanceJoinSet(edges=edges, outcome=matched[0])

    @contextmanager
    def _lease(self, *, shared: bool) -> Iterator[None]:
        if self.path.is_symlink():
            raise ValueError("provenance join log cannot be a symlink")
        if self.lock_path.is_symlink():
            raise ValueError("provenance join lock cannot be a symlink")
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def append(self, joins: ProvenanceJoinSet) -> int:
        """Append new edges and the outcome; return the number of new edges."""

        if not isinstance(joins, ProvenanceJoinSet):
            raise TypeError("provenance join log accepts ProvenanceJoinSet only")
        with self._lease(shared=False):
            self._reload_locked()
            added = 0
            for edge in joins.edges:
                canonical = self._canonical(edge.to_payload())
                previous = self._edges.get(edge.edge_id)
                if previous is not None:
                    if previous != canonical:
                        raise ValueError("conflicting provenance edge evidence")
                    continue
                self._edges[edge.edge_id] = canonical
                added += 1
            changed = added > 0
            if joins.outcome is not None:
                canonical = self._canonical(joins.outcome.to_payload())
                previous = self._outcomes.get(joins.outcome.outcome_id)
                if previous is not None and previous != canonical:
                    raise ValueError("conflicting provenance outcome evidence")
                if previous is None:
                    changed = True
                self._outcomes[joins.outcome.outcome_id] = canonical
            if not changed:
                return 0
            lines = [
                self._canonical({"record": "edge", "payload": json.loads(value)})
                for _, value in sorted(self._edges.items())
            ]
            lines.extend(
                self._canonical({"record": "outcome", "payload": json.loads(value)})
                for _, value in sorted(self._outcomes.items())
            )
            replace_jsonl(self.path, tuple(lines), error_name="provenance join log")
            return added


__all__ = [
    "JsonProvenanceJoinLog",
    "PROVENANCE_JOIN_SCHEMA_VERSION",
    "ProvenanceEdge",
    "ProvenanceEdgeKind",
    "ProvenanceJoinSet",
    "ProvenanceOutcome",
    "ProvenanceRequirement",
    "ProvenanceStarved",
    "build_provenance_joins",
    "edges_from_memory_use",
    "edges_from_operation_graph",
    "outcome_from_memory_use",
]
