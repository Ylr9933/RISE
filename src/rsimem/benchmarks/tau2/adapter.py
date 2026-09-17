"""tau2-Bench as a benchmark slot: deterministic case identity, final-only scores.

Every benchmark in this repository exposes the same four operations, so the run layer can
compose one with any host and any method without knowing which it got.  This is tau2's
implementation of that contract, and it is deliberately a peer of ``benchmarks/past``
rather than part of the host glue: a second host must be able to run tau2 episodes without
reimplementing tau2's conversation rules, and that is only true if the rules live here.

Three properties are worth stating, because a benchmark adapter is where a leak would be
invisible in the numbers.

**Case identity carries no task content.**  A task in tau2 is prose plus a gold action
list; none of it crosses the boundary, and none of it appears in a case ID.  The ID is a
digest of the domain, the task ID and the split, so a case can be named in a log without
the log becoming a copy of the benchmark.

**Splits are tau2's own, not something we invented.**  retail and airline ship
``train``/``test``; mock ships only ``base``, which is the whole domain.  A role tau2 does
not ship is refused unless the caller names its case IDs explicitly: falling back to
``base`` for a held-out role would report an in-sample number as an out-of-sample one, and
that is the one mistake a benchmark adapter must not make quietly.

**The score is final-only.**  ``evaluate_final`` needs a provider supplied at construction;
without one it refuses, and nothing about the reward is reachable from ``reset`` or
``step``.  That is what keeps a grader out of a method's view.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from rsimem.run_contract import (
    AdapterResult,
    AdapterStatus,
    BenchmarkPublicEvent,
    BenchmarkSplit,
    BenchmarkTaskRequest,
    FinalEvaluationRecord,
)

#: Which tau2 split name backs each contract role.  ``base`` is the whole domain and is
#: deliberately reachable only for TRAIN: it is not held out from anything, so using it for
#: FINAL (or VALIDATION) would dress an in-sample reading up as a generalisation one.
_TAU2_SPLIT_FOR_ROLE = {
    BenchmarkSplit.TRAIN: ("train", "base"),
    BenchmarkSplit.FINAL: ("test",),
    BenchmarkSplit.VALIDATION: (),
}


class Tau2AdapterError(ValueError):
    """The adapter cannot answer without inventing something."""


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


class Tau2BenchmarkAdapter:
    """Deterministic, content-free case enumeration over one tau2 domain."""

    def __init__(
        self,
        benchmark_root: Path,
        domain: str,
        *,
        split_case_ids: Mapping[BenchmarkSplit | str, Sequence[str]] | None = None,
        max_turns: int = 100,
        tool_budget: int = 64,
        final_score_digest_provider: Callable[[BenchmarkTaskRequest], str] | None = None,
    ) -> None:
        self.root = Path(benchmark_root).expanduser().resolve()
        self.domain = str(domain)
        if not self.domain.strip():
            raise Tau2AdapterError("tau2 adapter requires a domain")
        self._domain_dir = self.root / "data" / "tau2" / "domains" / self.domain
        if not self._domain_dir.is_dir():
            raise Tau2AdapterError(
                f"no tau2 data for domain {self.domain!r}; run benchmarks/tau2-bench/setup.sh"
            )
        if max_turns < 1 or tool_budget < 1:
            raise Tau2AdapterError("tau2 adapter limits must be positive")
        self.max_turns = int(max_turns)
        self.tool_budget = int(tool_budget)

        self._task_ids = self._read_task_ids()
        self._splits = self._read_splits()
        overrides: dict[BenchmarkSplit, tuple[str, ...]] = {}
        for role, members in (split_case_ids or {}).items():
            resolved = tuple(members)
            if not resolved:
                raise Tau2AdapterError(f"{BenchmarkSplit(role).value} case IDs must be nonempty")
            if len(set(resolved)) != len(resolved):
                raise Tau2AdapterError(f"{BenchmarkSplit(role).value} case IDs must be unique")
            unknown = sorted(set(resolved) - set(self._task_ids))
            if unknown:
                raise Tau2AdapterError(
                    f"{BenchmarkSplit(role).value} names tasks that do not exist: {unknown[:3]}"
                )
            overrides[BenchmarkSplit(role)] = resolved
        self._split_case_ids = overrides
        self._final_score_digest_provider = final_score_digest_provider

    # -- the data, read as files so identity works without tau2 installed ---------------

    def _read_task_ids(self) -> tuple[str, ...]:
        try:
            payload = json.loads((self._domain_dir / "tasks.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise Tau2AdapterError(f"tau2 tasks for {self.domain!r} cannot be read") from exc
        if not isinstance(payload, list):
            raise Tau2AdapterError("tau2 tasks must be a list")
        ids: list[str] = []
        for task in payload:
            task_id = task.get("id") if isinstance(task, Mapping) else None
            if not isinstance(task_id, str) or not task_id.strip():
                raise Tau2AdapterError("a tau2 task has no usable identity")
            ids.append(task_id)
        if not ids:
            raise Tau2AdapterError("tau2 domain has no tasks")
        return tuple(ids)

    def _read_splits(self) -> Mapping[str, tuple[str, ...]]:
        path = self._domain_dir / "split_tasks.json"
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise Tau2AdapterError("tau2 split file cannot be read") from exc
        if not isinstance(payload, Mapping):
            raise Tau2AdapterError("tau2 split file must be an object")
        splits: dict[str, tuple[str, ...]] = {}
        for name, members in payload.items():
            if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
                raise Tau2AdapterError(f"tau2 split {name!r} must be a list of task IDs")
            unknown = sorted(set(members) - set(self._task_ids))
            if unknown:
                raise Tau2AdapterError(
                    f"tau2 split {name!r} names tasks that do not exist: {unknown[:3]}"
                )
            splits[str(name)] = tuple(members)
        return splits

    @property
    def split_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._splits))

    def task_ids_for(self, split: BenchmarkSplit) -> tuple[str, ...]:
        """The tau2 task IDs behind one contract split, resolved explicitly."""

        role = BenchmarkSplit(split)
        if role in self._split_case_ids:
            return self._split_case_ids[role]
        for name in _TAU2_SPLIT_FOR_ROLE[role]:
            if name in self._splits:
                return self._splits[name]
        if not self._splits and role is BenchmarkSplit.TRAIN:
            # No split file at all: the domain is its own training set, which is a claim
            # about training only.
            return self._task_ids
        raise Tau2AdapterError(
            f"domain {self.domain!r} ships splits {self.split_names} and none backs "
            f"{role.value}; name its case IDs explicitly to claim that role"
        )

    def case_id_for(self, split: BenchmarkSplit, task_id: str) -> str:
        """The content-free identity of one case, stable across runs and machines."""

        return f"tau2-case.{_digest(self.domain, task_id, BenchmarkSplit(split).value)[:40]}"

    # -- the contract ------------------------------------------------------------------

    def enumerate_cases(self, split: BenchmarkSplit) -> Sequence[BenchmarkTaskRequest]:
        role = BenchmarkSplit(split)
        requests: list[BenchmarkTaskRequest] = []
        for task_id in self.task_ids_for(role):
            identity = _digest(self.domain, task_id, role.value)
            requests.append(
                BenchmarkTaskRequest(
                    case_id=f"tau2-case.{identity[:40]}",
                    split=role,
                    task_template_id=f"tau2-template.{_digest(self.domain, task_id)[:40]}",
                    seed=f"tau2-seed.{identity[40:64]}",
                    tool_budget=self.tool_budget,
                    max_turns=self.max_turns,
                )
            )
        return tuple(requests)

    def _known(self, request: BenchmarkTaskRequest) -> None:
        """Refuse a request this adapter did not enumerate.

        Re-enumeration rather than a stored map, for the same reason the PAST adapter does
        it: nothing mutable crosses the boundary, and a request that cannot be re-derived
        is by definition not one of ours.
        """

        if request not in self.enumerate_cases(request.split):
            raise Tau2AdapterError("benchmark case is not registered in this domain")

    def reset(self, request: BenchmarkTaskRequest) -> AdapterResult:
        self._known(request)
        return AdapterResult(AdapterStatus.SUPPORTED, f"operation.tau2.reset.{request.case_id}")

    def step(
        self, request: BenchmarkTaskRequest
    ) -> tuple[AdapterResult, BenchmarkPublicEvent]:
        self._known(request)
        state_digest = _digest(request.case_id, request.split.value)
        event = BenchmarkPublicEvent(
            event_id=f"benchmark-event.ready.{request.case_id}",
            case_id=request.case_id,
            stage="task",
            event_type="task.ready",
            public_state_digest=state_digest,
        )
        return (
            AdapterResult(
                AdapterStatus.SUPPORTED,
                f"operation.tau2.step.{request.case_id}",
                output_digest=state_digest,
            ),
            event,
        )

    def evaluate_final(self, request: BenchmarkTaskRequest) -> FinalEvaluationRecord:
        self._known(request)
        if self._final_score_digest_provider is None:
            raise Tau2AdapterError(
                "final score provider is required at the final evaluation boundary"
            )
        return FinalEvaluationRecord(
            evaluation_id=f"evaluation.tau2.{request.case_id}",
            case_id=request.case_id,
            metric_id="tau2.official_task_metric.v1",
            score_digest=self._final_score_digest_provider(request),
        )


def score_digest(reward: float, *, passed: bool | None = None) -> str:
    """The digest a final-evaluation record carries for one tau2 reward.

    The reward itself never travels in the contract; the campaign reads it from the final
    evaluation plane and this digest is what lets the two be tied together without a
    second copy of the number.
    """

    payload: dict[str, Any] = {"reward": float(reward)}
    if passed is not None:
        payload["passed"] = bool(passed)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


__all__ = ["Tau2AdapterError", "Tau2BenchmarkAdapter", "score_digest"]
