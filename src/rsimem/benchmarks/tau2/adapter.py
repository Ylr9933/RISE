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
from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class Tau2Case:
    """One case, materialized: the host sees the environment, never the task.

    The task is what a method could read the answer from, so it stays on this side of the
    boundary; the environment is what the host's tools must call.
    """

    request: Any
    environment: Any
    task: Any
    user_constructor: Any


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
        selection: Mapping[BenchmarkSplit | str, Sequence[str]] | None = None,
        max_turns: int = 100,
        tool_budget: int = 64,
        final_score_digest_provider: Callable[[BenchmarkTaskRequest], str] | None = None,
        retrieval_variant: str | None = None,
    ) -> None:
        self.root = Path(benchmark_root).expanduser().resolve()
        self.domain = str(domain)
        if not self.domain.strip():
            raise Tau2AdapterError("tau2 adapter requires a domain")
        #: How a knowledge domain exposes its corpus (``banking_knowledge`` only).  Part of the
        #: *benchmark* rather than of a host or a method: tau2 ships the variants itself, along
        #: with the one that hands a task's required documents over outright
        #: (``golden_retrieval``), so the ladder from "no corpus" to "the corpus you needed" is
        #: the benchmark's own and can be used as it stands.  ``None`` means tau2's default.
        self.retrieval_variant = retrieval_variant or None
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
        #: An explicit task selection per role, overriding tau2's own split.  A selection
        #: borrowed from another campaign encodes *that* campaign's measurement of which
        #: tasks are improvable, so running it is a deliberate act -- and the ids are
        #: validated against this domain so a typo cannot silently shrink a run.
        self._selection: dict[BenchmarkSplit, tuple[str, ...]] = {}
        for role, task_ids in (selection or {}).items():
            resolved = tuple(str(task_id) for task_id in task_ids)
            if not resolved:
                raise Tau2AdapterError(
                    f"{BenchmarkSplit(role).value} selection must be nonempty"
                )
            unknown = sorted(set(resolved) - set(self._task_ids))
            if unknown:
                raise Tau2AdapterError(
                    f"{BenchmarkSplit(role).value} selection names tasks that do not exist: "
                    f"{unknown[:3]}"
                )
            self._selection[BenchmarkSplit(role)] = resolved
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
        if role in self._selection:
            return self._selection[role]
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
        """The content-free identity of one case: ``(domain, task)`` and nothing else.

        The split is deliberately *not* part of it.  A case is a task; which role enumerated
        it is a property of the run, not of the case -- and hashing the role in gave the same
        task two identities, so a baseline measured in one role could not be paired with a
        candidate measured in another.  That is exactly the comparison a headroom check is,
        and it silently produced "one task each" instead of a pairing.
        """

        return f"tau2-case.{_digest(self.domain, task_id)[:40]}"

    # -- the contract ------------------------------------------------------------------

    def enumerate_cases(self, split: BenchmarkSplit) -> Sequence[BenchmarkTaskRequest]:
        role = BenchmarkSplit(split)
        requests: list[BenchmarkTaskRequest] = []
        for task_id in self.task_ids_for(role):
            identity = _digest(self.domain, task_id)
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

    # -- what the run layer drives, without it knowing tau2 exists ----------------------

    def materialize(self, request: BenchmarkTaskRequest) -> "Tau2Case":
        """The live objects for one case, with the task kept on this side.

        The case-to-task mapping stays here.  A case ID is content-free by design, so the
        run layer cannot look the task up -- and should not be able to, since holding the
        task is how a method or a host could read the answer.  The host is handed the
        environment (it has to call the tools) and never the task.
        """

        from tau2.registry import registry as tau2_registry
        from tau2.user.user_simulator import UserSimulator

        task_id = self._task_id_for(request)
        task = next(
            (t for t in tau2_registry.get_tasks_loader(self.domain)(None)
             if str(t.id) == task_id),
            None,
        )
        if task is None:
            raise Tau2AdapterError(f"task {task_id!r} is not in domain {self.domain!r}")
        constructor = tau2_registry.get_env_constructor(self.domain)
        kwargs = environment_kwargs(retrieval_variant=self.retrieval_variant, task=task)
        try:
            environment = constructor(**kwargs)
        except TypeError as error:
            if not kwargs:
                raise
            # A retrieval variant was asked for and this domain cannot express it.  Refusing
            # loudly matters more than usual here: the variant is the independent variable of
            # the knowledge-domain comparison, and silently dropping it would run every arm as
            # tau2's default while the results file claimed otherwise.
            raise Tau2AdapterError(
                f"domain {self.domain!r} takes no retrieval variant, but "
                f"{self.retrieval_variant!r} was requested ({error})"
            ) from error
        return Tau2Case(
            request=request,
            environment=environment,
            task=task,
            user_constructor=UserSimulator,
        )

    def _task_id_for(self, request: BenchmarkTaskRequest) -> str:
        """The task behind one case, resolved by re-enumerating *that* case's split.

        Per split rather than across all of them: a domain need not back every contract
        role, and asking for the roles it does not back would refuse a case that is
        perfectly valid in the role it claims.
        """

        for task_id, case in zip(
            self.task_ids_for(request.split), self.enumerate_cases(request.split)
        ):
            if case.case_id == request.case_id:
                return task_id
        raise Tau2AdapterError("benchmark case is not registered in this domain")

    def run(
        self,
        case: "Tau2Case",
        *,
        agent_turn: Callable[..., Any],
        executed: Any = None,
        max_steps: int = 100,
        options: Mapping[str, Any] | None = None,
    ):
        """Run one materialized case through tau2's own protocol.

        ``options`` is how the run layer hands over configuration this adapter interprets
        -- the customer model, for one -- without the run layer having to know that tau2
        has such a thing.
        """

        from .episode import run_episode

        settings = dict(options or {})
        user_llm = settings.get("user_llm")
        user_llm_args = settings.get("user_llm_args")
        user = case.user_constructor(
            llm=user_llm or _default_user_llm(),
            instructions=case.task.user_scenario,
            tools=_user_tools(case.environment, case.task),
            llm_args=dict(user_llm_args or {"temperature": 0.0}),
        )
        return run_episode(
            domain=self.domain,
            task=case.task,
            environment=case.environment,
            user_simulator=user,
            agent_turn=agent_turn,
            executed=executed,
            max_steps=max_steps,
        )

    def save_episode(self, result: Any, path: Path) -> Path:
        """Write a finished episode where it can be scored again.

        Called *before* scoring, deliberately: the whole point is that a scoring failure
        leaves the work recoverable, and a write after the score would recover nothing when
        the score is what broke.
        """

        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(result.to_json(), ensure_ascii=True) + "\n", encoding="utf-8"
        )
        return target

    def load_episode(self, path: Path):
        from .episode import EpisodeResult

        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise Tau2AdapterError(f"stored episode {Path(path).name} cannot be read") from exc
        return EpisodeResult.from_json(payload)

    def score(self, result: Any, request: BenchmarkTaskRequest):
        """tau2's own evaluation of one finished episode.

        The evaluator rebuilds an environment to replay the trajectory against, so it is handed
        the same retrieval variant the episode ran under.  Without that it falls back to tau2's
        default -- which for ``banking_knowledge`` needs a dense-embedding endpoint this
        campaign does not have, so every knowledge-domain episode would run to completion and
        then be recorded as unscored, for a reason that looks like an infrastructure blip and
        is really a missing argument.
        """

        from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation

        case = self.materialize(request)
        return evaluate_simulation(
            simulation=result.to_simulation_run(
                simulation_id=f"tau2-{request.case_id}"
            ),
            task=case.task,
            evaluation_type=EvaluationType.ALL,
            solo_mode=False,
            domain=self.domain,
            env_kwargs=environment_kwargs(retrieval_variant=self.retrieval_variant, task=case.task),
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


def load_selection(
    path: Path, *, roles: Mapping[str, BenchmarkSplit | str]
) -> dict[BenchmarkSplit, tuple[str, ...]]:
    """Read a selection file written by another campaign, mapping its keys onto our roles.

    The file's own keys are kept -- ``train`` and ``dev`` in the one we borrow -- so the
    bytes on disk stay identical to the source and can be checked against the checksum the
    source's manifest publishes.  What those keys *mean* for our two phases is the caller's
    mapping, which is the part that must not be guessed.
    """

    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Tau2AdapterError(f"selection file {Path(path).name} cannot be read") from exc
    if not isinstance(payload, Mapping):
        raise Tau2AdapterError("a selection file must be a JSON object")
    resolved: dict[BenchmarkSplit, tuple[str, ...]] = {}
    for key, role in roles.items():
        members = payload.get(key)
        if members is None:
            raise Tau2AdapterError(f"selection file has no {key!r} key")
        if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
            raise Tau2AdapterError(f"selection {key!r} must be a list of task IDs")
        resolved[BenchmarkSplit(role)] = tuple(members)
    return resolved


def _default_user_llm() -> str:
    """tau2's own default customer model, read from tau2 rather than guessed."""

    try:
        from tau2.config import DEFAULT_LLM_USER

        return f"openai/{DEFAULT_LLM_USER}"
    except Exception:
        return "openai/gpt-4.1-2025-04-14"


def _user_tools(environment: Any, task: Any):
    """The customer's tools, or ``None`` -- retail and airline raise rather than empty."""

    try:
        return environment.get_user_tools(include=task.user_tools) or None
    except Exception:
        return None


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


#: tau2's reward is the *product* of its criteria, so one unmet criterion takes the whole
#: number to zero and the score alone cannot say which.  These are the four it can apply,
#: named as its own ``RewardType`` values are.
_CRITERIA = {
    "DB": lambda info: [_db(info)] if _db(info) is not None else [],
    "COMMUNICATE": lambda info: list(getattr(info, "communicate_checks", None) or ()),
    "NL_ASSERTION": lambda info: list(getattr(info, "nl_assertions", None) or ()),
    "ACTION": lambda info: list(getattr(info, "action_checks", None) or ()),
    "ENV_ASSERTION": lambda info: list(getattr(info, "env_assertions", None) or ()),
}


def _db(info: Any) -> Any:
    return getattr(info, "db_check", None)


def criterion_summary(reward_info: Any) -> dict[str, str]:
    """How much of each criterion the episode met: ``{"DB": "1/1", "COMMUNICATE": "0/1"}``.

    Kept because the product hides its factors.  A task whose database ends correct and whose
    reward is nonetheless zero is a *different* finding from one where the agent never acted
    correctly -- different for the method that is supposed to fix it, and different for the
    claim the benchmark is being used to support.  Measured on the airline hard set: task 7
    reached a correct database in 17 of 31 episodes and scored zero in all 31, because the
    natural-language criterion wanted a figure the agent never stated.

    A criterion tau2 did not apply is absent from the result rather than reported as met.
    """

    summary: dict[str, str] = {}
    for name, getter in _CRITERIA.items():
        try:
            checks = getter(reward_info)
        except Exception:
            continue
        if not checks:
            continue
        met = 0
        for check in checks:
            if name == "DB":
                met += 1 if getattr(check, "db_match", False) else 0
            elif name == "ACTION":
                met += 1 if getattr(check, "action_match", False) else 0
            else:
                met += 1 if getattr(check, "met", False) else 0
        summary[name] = f"{met}/{len(checks)}"
    return summary


def environment_kwargs(
    *, retrieval_variant: str | None, task: Any = None
) -> dict[str, Any]:
    """The keyword arguments a domain's environment constructor needs, or none at all.

    Kept as a function rather than inlined because the two domains differ in a way that has to
    stay visible: airline, retail and telecom build an environment from nothing, while
    ``banking_knowledge`` must be told *how its corpus is exposed* and, for the variant that
    inlines them, *which task's documents* to inline.  Passing those to a domain that does not
    accept them would be a silent no-op at best; the caller checks.
    """

    if not retrieval_variant:
        return {}
    return {"retrieval_variant": str(retrieval_variant), "task": task}


__all__ = [
    "Tau2AdapterError",
    "Tau2BenchmarkAdapter",
    "Tau2Case",
    "criterion_summary",
    "environment_kwargs",
    "load_selection",
    "score_digest",
]
