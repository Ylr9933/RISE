"""Project RSIMem provenance into the exact input MemQ's TD(lambda)-over-DAG update wants.

MemQ's update (`memq/service/memory_service.py:697-803`,
``compute_bellman_td_and_accumulate``) consumes two things per epoch:

    edge      = {"reward": float, "retrieved_ids": [parent_mem_ids],
                 "new_mem_id": child_mem_id | None}
    memid_pair: {child_mem_id: [parent_mem_ids]}      # the DAG

Both are epistemic claims about *its own store*, not about our instrumentation, and
that is where the two failure modes live:

* a parent id the store cannot resolve is skipped **silently**
  (``if parent_item is None: continue``), so a projection that emits operation or
  artifact ids MemQ never stored produces ``td_count == 0`` while the run reports
  success -- the same "zero edges" degradation the method is famous for, arriving
  through the adapter instead of the harness;
* a declared provenance channel cannot influence the update at all unless the
  discount factors are non-zero: with ``gamma = 0`` the child value term is skipped
  (``if child_id and gamma > 0``) and every BFS depth has ``(gamma*lambda)**depth <
  1e-12``, so the DAG half is provably inert even when it is handed over perfectly
  (``gamma`` defaults to ``0.0`` in ``value_driven.RLConfig``).

So this module converts and refuses; it never converts and hopes.  ``None`` is kept
distinct from absent throughout: an evidence item that is *missing* from the caller's
new-memory mapping is an unresolved question and raises, whereas an explicit ``None``
means "this task created no memory", which MemQ represents as ``new_mem_id: None``.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from rsimem.memory.evidence_planes import validate_pure_process_payload
from rsimem.memory.use_attribution import MemoryUseEvidence

MEMQ_PROJECTION_SCHEMA_VERSION = 1

#: ``memid_pair`` is FIFO-evicted at this many children in MemQ's own runner
#: (``bfcl_rl_runner.py:506-520``).  We expose it so the adapter can report the cap
#: it applied instead of silently dropping history at a number only MemQ knows.
MEMQ_DAG_CAPACITY = 10_000

#: Below this per-depth discount MemQ stops the BFS (``if discount < 1e-12: continue``).
MEMQ_DISCOUNT_FLOOR = 1e-12

_EDGE_PAYLOAD_KEYS = frozenset(
    {"schema_version", "edge_id", "evidence_id", "reward", "retrieved_ids", "new_memory_id"}
)


class MemQProjectionError(RuntimeError):
    """The projection cannot honestly produce MemQ's input."""


class MemQStructureInert(MemQProjectionError):
    """The DAG was requested under discounts that make it dead on arrival."""

    def __init__(self, gamma: float, lambd: float) -> None:
        self.gamma = gamma
        self.lambd = lambd
        super().__init__(
            "provenance structure cannot influence MemQ's update at gamma="
            f"{gamma} lambda={lambd}: the child-value term is skipped and every BFS "
            "depth is below the discount floor"
        )


class MemQUnresolvableMemory(MemQProjectionError):
    """An id MemQ's store does not hold; it would be skipped without a trace."""

    def __init__(self, unresolvable: Iterable[str], *, field: str) -> None:
        self.unresolvable = tuple(sorted(set(unresolvable)))
        self.field = field
        super().__init__(
            f"MemQ {field} contains ids its store cannot resolve (it would skip them "
            "silently): " + ",".join(self.unresolvable)
        )


class MemQUnresolvedNewMemory(MemQProjectionError):
    """The caller never said which memory this task created (absent, not ``None``)."""

    def __init__(self, evidence_id: str) -> None:
        self.evidence_id = evidence_id
        super().__init__(
            f"no new-memory decision recorded for evidence {evidence_id}: an absent "
            "entry is an unresolved question, an explicit None is 'created nothing'"
        )


class MemQRewardUndefined(MemQProjectionError):
    """An ungraded observation has no reward, and guessing one fabricates a TD target."""

    def __init__(self, evidence_id: str) -> None:
        self.evidence_id = evidence_id
        super().__init__(
            f"evidence {evidence_id} has no resolved outcome; MemQ's edge requires a "
            "reward and defaulting it would invent the TD target"
        )


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _stable_id(prefix: str, value: object) -> str:
    return f"{prefix}.{hashlib.sha256(_canonical_json(value).encode('utf-8')).hexdigest()[:40]}"


def _require_finite_reward(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"MemQ {name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"MemQ {name} must be finite")
    return number


@dataclass(frozen=True, slots=True)
class MemQDiscounts:
    """The three RL knobs that decide whether the DAG is load-bearing.

    Defaults mirror ``memq/service/value_driven.py``, where ``gamma`` is ``0.0``.
    That default is exactly the trap this class exists to surface: it is a
    single-step (MemRL) configuration wearing a MemQ name.
    """

    gamma: float = 0.0
    lambd: float = 0.8
    structural_max_depth: int = 7

    def __post_init__(self) -> None:
        object.__setattr__(self, "gamma", _require_finite_reward(self.gamma, "gamma"))
        object.__setattr__(self, "lambd", _require_finite_reward(self.lambd, "lambd"))
        if self.gamma < 0 or self.lambd < 0:
            raise ValueError("MemQ discount factors must not be negative")
        if self.structural_max_depth < 1:
            raise ValueError("MemQ structural depth must be at least one")

    @property
    def structural_bfs_is_active(self) -> bool:
        """False when the BFS cannot contribute, whatever the graph contains."""

        return self.gamma > 0.0 and self.lambd > 0.0

    @property
    def bootstrap_is_active(self) -> bool:
        """False when the next-state value term is skipped (``gamma > 0`` gate)."""

        return self.gamma > 0.0

    def effective_depth(self) -> int:
        """How deep the BFS actually reaches under ``(gamma*lambda)**depth``.

        MemQ stops a branch once the discount falls below ``1e-12``, so the
        configured ``structural_max_depth`` is an upper bound that is often never
        reached; reporting the effective depth keeps a "depth 7" claim from being
        read as "credit propagates 7 hops".
        """

        if not self.structural_bfs_is_active:
            return 0
        decay = self.gamma * self.lambd
        depth = 0
        while depth < self.structural_max_depth and decay ** (depth + 1) >= MEMQ_DISCOUNT_FLOOR:
            depth += 1
        return depth


@dataclass(frozen=True, slots=True)
class MemQMemoryEdge:
    """One task occurrence, in MemQ's own edge vocabulary."""

    edge_id: str
    evidence_id: str
    reward: float
    retrieved_ids: tuple[str, ...]
    new_memory_id: str | None
    schema_version: int = MEMQ_PROJECTION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != MEMQ_PROJECTION_SCHEMA_VERSION:
            raise ValueError("unsupported MemQ projection schema version")
        if not self.evidence_id.strip():
            raise ValueError("MemQ edge requires an evidence identity")
        object.__setattr__(self, "reward", _require_finite_reward(self.reward, "reward"))
        object.__setattr__(self, "retrieved_ids", tuple(self.retrieved_ids))
        if len(set(self.retrieved_ids)) != len(self.retrieved_ids):
            raise ValueError("MemQ retrieved ids must be unique within an occurrence")
        if self.edge_id != _stable_id("memq-edge", self._identity()):
            raise ValueError("MemQ edge ID mismatch")

    def _identity(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "evidence_id": self.evidence_id,
            "reward": self.reward,
            "retrieved_ids": self.retrieved_ids,
            "new_memory_id": self.new_memory_id,
        }

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "edge_id": self.edge_id,
            "evidence_id": self.evidence_id,
            "reward": self.reward,
            "retrieved_ids": list(self.retrieved_ids),
            "new_memory_id": self.new_memory_id,
        }

    def to_memq_edge(self) -> dict[str, object]:
        """The dict shape MemQ's accumulator indexes, and nothing else."""

        return {
            "reward": self.reward,
            "retrieved_ids": list(self.retrieved_ids),
            "new_mem_id": self.new_memory_id,
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, object]) -> "MemQMemoryEdge":
        """Read an edge back, refusing any payload that escaped the schema."""

        undeclared = frozenset(str(key) for key in value) - _EDGE_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "MemQ edge payload has undeclared fields: " + ",".join(sorted(undeclared))
            )
        new_memory_id = value.get("new_memory_id")
        return cls(
            edge_id=str(value["edge_id"]),
            evidence_id=str(value["evidence_id"]),
            reward=float(value["reward"]),  # type: ignore[arg-type]
            retrieved_ids=tuple(str(item) for item in value["retrieved_ids"]),  # type: ignore[union-attr]
            new_memory_id=None if new_memory_id is None else str(new_memory_id),
            schema_version=int(value["schema_version"]),  # type: ignore[arg-type]
        )


def project_memory_edges(
    evidence_items: Iterable[MemoryUseEvidence],
    *,
    memory_artifact_ids: Iterable[str],
    new_memory_ids: Mapping[str, str | None],
    discounts: MemQDiscounts | None = None,
    success_reward: float = 1.0,
    failure_reward: float = -1.0,
    require_structure: bool = True,
) -> tuple[MemQMemoryEdge, ...]:
    """One reward edge per graded task occurrence, or a refusal.

    ``memory_artifact_ids`` must be the ids MemQ's store actually holds -- not our
    artifact ids and not operation ids.  ``new_memory_ids`` maps an evidence id to
    the memory that occurrence created, with ``None`` meaning "created nothing";
    a *missing* key raises, because "not recorded" and "recorded as nothing" are
    different claims and only one of them is safe to assume.
    """

    resolved = MemQDiscounts() if discounts is None else discounts
    if not isinstance(resolved, MemQDiscounts):
        raise TypeError("MemQ discounts must be MemQDiscounts")
    if require_structure and not resolved.structural_bfs_is_active:
        raise MemQStructureInert(resolved.gamma, resolved.lambd)
    success = _require_finite_reward(success_reward, "success_reward")
    failure = _require_finite_reward(failure_reward, "failure_reward")
    store_ids = frozenset(memory_artifact_ids)
    edges: list[MemQMemoryEdge] = []
    for evidence in evidence_items:
        if not isinstance(evidence, MemoryUseEvidence):
            raise TypeError("MemQ projection requires MemoryUseEvidence")
        evidence_id = evidence.evidence_id
        if evidence_id not in new_memory_ids:
            raise MemQUnresolvedNewMemory(evidence_id)
        if evidence.outcome_success is None:
            raise MemQRewardUndefined(evidence_id)
        new_memory_id = new_memory_ids[evidence_id]
        unresolvable = [item for item in evidence.retrieved_artifact_ids if item not in store_ids]
        if new_memory_id is not None and new_memory_id not in store_ids:
            unresolvable.append(new_memory_id)
        if unresolvable:
            raise MemQUnresolvableMemory(unresolvable, field="retrieved/new-memory ids")
        edges.append(
            MemQMemoryEdge(
                edge_id=_stable_id(
                    "memq-edge",
                    {
                        "schema_version": MEMQ_PROJECTION_SCHEMA_VERSION,
                        "evidence_id": evidence_id,
                        "reward": success if evidence.outcome_success else failure,
                        "retrieved_ids": tuple(evidence.retrieved_artifact_ids),
                        "new_memory_id": new_memory_id,
                    },
                ),
                evidence_id=evidence_id,
                reward=success if evidence.outcome_success else failure,
                retrieved_ids=tuple(evidence.retrieved_artifact_ids),
                new_memory_id=new_memory_id,
            )
        )
    return tuple(edges)


def project_memid_pair(
    edges: Iterable[MemQMemoryEdge],
    *,
    capacity: int = MEMQ_DAG_CAPACITY,
) -> dict[str, tuple[str, ...]]:
    """Build ``memid_pair`` the way MemQ does: ``extend``, never replace or dedupe.

    ``memid_pair[key].extend(values)`` in ``bfcl_rl_runner.py:506-520`` means a child
    that is created more than once accumulates every retrieval list, and the runner
    FIFO-evicts whole children past ``capacity``.  Order is therefore load-bearing:
    the depth-0 loop spends ``alpha*delta`` per listed parent, duplicates included.
    """

    if capacity < 1:
        raise ValueError("MemQ DAG capacity must be positive")
    accumulated: dict[str, list[str]] = {}
    for edge in edges:
        if edge.new_memory_id is None:
            continue
        accumulated.setdefault(edge.new_memory_id, []).extend(edge.retrieved_ids)
        while len(accumulated) > capacity:
            oldest = next(iter(accumulated))
            del accumulated[oldest]
    return {key: tuple(values) for key, values in accumulated.items()}


def memq_update_input(
    edges: Sequence[MemQMemoryEdge],
    *,
    discounts: MemQDiscounts | None = None,
    capacity: int = MEMQ_DAG_CAPACITY,
) -> dict[str, object]:
    """The drop-in payload for ``compute_bellman_td_and_accumulate``.

    Returned together with the discount facts the caller would otherwise have to
    trust: whether the DAG is live, and how deep credit actually propagates.
    """

    resolved = MemQDiscounts() if discounts is None else discounts
    pair = project_memid_pair(edges, capacity=capacity)
    payload: dict[str, object] = {
        "schema_version": MEMQ_PROJECTION_SCHEMA_VERSION,
        "edges": [edge.to_memq_edge() for edge in edges],
        "memid_pair": {key: list(value) for key, value in pair.items()},
        "dag_is_live": resolved.structural_bfs_is_active,
        "bootstrap_is_live": resolved.bootstrap_is_active,
        "effective_depth": resolved.effective_depth(),
    }
    validate_pure_process_payload(payload)
    return payload


__all__ = [
    "MEMQ_DAG_CAPACITY",
    "MEMQ_DISCOUNT_FLOOR",
    "MEMQ_PROJECTION_SCHEMA_VERSION",
    "MemQDiscounts",
    "MemQMemoryEdge",
    "MemQProjectionError",
    "MemQRewardUndefined",
    "MemQStructureInert",
    "MemQUnresolvableMemory",
    "MemQUnresolvedNewMemory",
    "memq_update_input",
    "project_memid_pair",
    "project_memory_edges",
]
