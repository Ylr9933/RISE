"""A tau2-Bench run as content-free RSIMem evidence, scored by tau2 itself.

tau2-Bench is the second dataset our framework has to run methods on, and its own
scoring is the terminal outcome: every simulation carries ``reward_info.reward`` plus the
checks that produced it (database match, environment assertions, action checks, NL
assertions, communication checks).  This module reads a run back so those numbers enter
our evidence planes, and so an aggregation step can consume them.

**The content hazard is larger here than in the PAST path**, which is why the reader
whitelists fields instead of filtering them: a tau2 ``results.json`` carries the *task
definitions* (``tasks[].user_scenario`` is the whole scenario), the *trajectories*
(``simulations[].messages``), and per-assertion prose (``nl_assertion`` and its
``justification``) in the same file as the score.  None of that may travel: an evidence
plane that quietly carried a task's scenario would leak the benchmark into the learner.
So only identifiers, numbers and booleans are read, and the tests prove the prose cannot
appear.

Refusals mirror tau2's own expectations and our PAST/Recuris readers: a run that is not
a complete trial matrix is **starved**, never averaged over whatever happens to be there.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from rsimem.memory.evidence_planes import validate_pure_process_payload

TAU2_RESULTS_SCHEMA_VERSION = 1

#: The per-episode check families tau2 reports, and the boolean each one contributes.
#: ``db_check`` is a single check; the rest are lists.
_CHECK_LISTS = ("env_assertions", "action_checks", "nl_assertions", "communicate_checks")

_EPISODE_PAYLOAD_KEYS = frozenset(
    {
        "task_id", "trial", "seed", "reward", "passed", "termination_reason",
        "duration_seconds", "message_count", "db_check_passed", "db_reward",
        "env_assertions", "action_checks", "nl_assertions", "communicate_checks",
    }
)
_RUN_PAYLOAD_KEYS = frozenset(
    {
        "schema_version", "record", "benchmark", "required_trials", "declared_task_ids",
        "task_ids", "episode_count", "episodes", "run_info", "totals",
        "failure_breakdown",
    }
)


class Tau2ArtifactError(ValueError):
    """A tau2 artifact that cannot be read as a scoreable run."""


class Tau2RunIncomplete(Tau2ArtifactError):
    """The trial matrix is not complete, so no aggregate may be formed."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(
            "tau2 run is not a complete, scoreable trial matrix: " + detail
        )


def _check_counts(value: object) -> tuple[int, int, float | None]:
    """``(met, total, mean_reward)`` for one check list, ignoring all its prose."""

    if not isinstance(value, list):
        return (0, 0, None)
    met = 0
    rewards: list[float] = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        if item.get("met") is True:
            met += 1
        reward = item.get("reward")
        if isinstance(reward, (int, float)) and not isinstance(reward, bool):
            if math.isfinite(float(reward)):
                rewards.append(float(reward))
    mean = sum(rewards) / len(rewards) if rewards else None
    return (met, len(value), mean)


@dataclass(frozen=True, slots=True)
class Tau2Episode:
    """One graded simulation, reduced to numbers and identifiers."""

    task_id: str
    trial: int
    reward: float
    passed: bool
    seed: int | None = None
    termination_reason: str | None = None
    duration_seconds: float | None = None
    message_count: int = 0
    db_check_passed: bool | None = None
    db_reward: float | None = None
    env_assertions: tuple[int, int] = (0, 0)
    action_checks: tuple[int, int] = (0, 0)
    nl_assertions: tuple[int, int] = (0, 0)
    communicate_checks: tuple[int, int] = (0, 0)
    schema_version: int = TAU2_RESULTS_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != TAU2_RESULTS_SCHEMA_VERSION:
            raise ValueError("unsupported tau2 results schema version")
        if not isinstance(self.task_id, str) or not self.task_id.strip():
            raise Tau2ArtifactError("tau2 episode requires a task identity")
        if isinstance(self.trial, bool) or not isinstance(self.trial, int) or self.trial < 0:
            raise Tau2ArtifactError(f"tau2 episode has invalid trial: {self.trial!r}")
        if isinstance(self.reward, bool) or not isinstance(self.reward, (int, float)):
            raise Tau2ArtifactError("tau2 episode reward must be numeric")
        object.__setattr__(self, "reward", float(self.reward))
        if not math.isfinite(self.reward):
            raise Tau2ArtifactError("tau2 episode reward must be finite")
        if type(self.passed) is not bool:
            raise TypeError("tau2 episode pass verdict must be bool")
        if self.db_check_passed is not None and type(self.db_check_passed) is not bool:
            raise TypeError("tau2 db check verdict must be bool or None")
        for name in ("env_assertions", "action_checks", "nl_assertions", "communicate_checks"):
            met, total = getattr(self, name)
            if type(met) is not int or type(total) is not int or met < 0 or total < 0 or met > total:
                raise Tau2ArtifactError(f"tau2 {name} counts are invalid: {(met, total)!r}")

    @property
    def failed(self) -> bool:
        return not self.passed

    def to_payload(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "trial": self.trial,
            "seed": self.seed,
            "reward": self.reward,
            "passed": self.passed,
            "termination_reason": self.termination_reason,
            "duration_seconds": self.duration_seconds,
            "message_count": self.message_count,
            "db_check_passed": self.db_check_passed,
            "db_reward": self.db_reward,
            "env_assertions": list(self.env_assertions),
            "action_checks": list(self.action_checks),
            "nl_assertions": list(self.nl_assertions),
            "communicate_checks": list(self.communicate_checks),
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "Tau2Episode":
        undeclared = frozenset(str(key) for key in value) - _EPISODE_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "tau2 episode payload has undeclared fields: " + ",".join(sorted(undeclared))
            )
        return cls(
            task_id=str(value["task_id"]),
            trial=int(value["trial"]),  # type: ignore[arg-type]
            reward=float(value["reward"]),  # type: ignore[arg-type]
            passed=bool(value["passed"]),
            seed=None if value.get("seed") is None else int(value["seed"]),  # type: ignore[arg-type]
            termination_reason=(
                None if value.get("termination_reason") is None else str(value["termination_reason"])
            ),
            duration_seconds=(
                None if value.get("duration_seconds") is None else float(value["duration_seconds"])  # type: ignore[arg-type]
            ),
            message_count=int(value.get("message_count") or 0),
            db_check_passed=(
                None if value.get("db_check_passed") is None else bool(value["db_check_passed"])
            ),
            db_reward=None if value.get("db_reward") is None else float(value["db_reward"]),  # type: ignore[arg-type]
            env_assertions=tuple(int(item) for item in value.get("env_assertions", ())),  # type: ignore[arg-type]
            action_checks=tuple(int(item) for item in value.get("action_checks", ())),  # type: ignore[arg-type]
            nl_assertions=tuple(int(item) for item in value.get("nl_assertions", ())),  # type: ignore[arg-type]
            communicate_checks=tuple(int(item) for item in value.get("communicate_checks", ())),  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class Tau2Run:
    """A complete tau2 run, plus the run-level facts an aggregation needs."""

    episodes: tuple[Tau2Episode, ...]
    required_trials: int
    declared_task_ids: tuple[str, ...] = ()
    run_info: Mapping[str, object] | None = None
    schema_version: int = TAU2_RESULTS_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != TAU2_RESULTS_SCHEMA_VERSION:
            raise ValueError("unsupported tau2 results schema version")
        object.__setattr__(self, "episodes", tuple(self.episodes))
        if type(self.required_trials) is not int or self.required_trials < 1:
            raise ValueError("tau2 required_trials must be a positive integer")
        object.__setattr__(self, "declared_task_ids", tuple(self.declared_task_ids))
        info = {str(key): value for key, value in dict(self.run_info or {}).items()}
        validate_pure_process_payload(info)
        object.__setattr__(self, "run_info", MappingProxyType(info))

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(sorted({item.task_id for item in self.episodes}))

    @property
    def episode_count(self) -> int:
        return len(self.episodes)

    def trials_for(self, task_id: str) -> tuple[Tau2Episode, ...]:
        return tuple(
            sorted(
                (item for item in self.episodes if item.task_id == task_id),
                key=lambda item: item.trial,
            )
        )

    def reward_mean(self) -> float:
        if not self.episodes:
            raise Tau2RunIncomplete("an empty tau2 run has no mean reward")
        return sum(item.reward for item in self.episodes) / len(self.episodes)

    def pass_rate(self) -> float:
        if not self.episodes:
            raise Tau2RunIncomplete("an empty tau2 run has no pass rate")
        return sum(1 for item in self.episodes if item.passed) / len(self.episodes)

    def failure_breakdown(self) -> Mapping[str, int]:
        """Why the failures failed, as counts -- tau2's counterpart of a fingerprint.

        Only categories and counts: ``termination_reason`` values and, per check family,
        how many assertions went unmet.  The assertion text itself stays in tau2's file.
        """

        breakdown: dict[str, int] = {}
        for item in self.episodes:
            if item.passed:
                continue
            key = f"termination.{item.termination_reason or 'unknown'}"
            breakdown[key] = breakdown.get(key, 0) + 1
            for name in _CHECK_LISTS:
                met, total = getattr(item, name)
                unmet = total - met
                if unmet:
                    breakdown[f"unmet.{name}"] = breakdown.get(f"unmet.{name}", 0) + unmet
            if item.db_check_passed is False:
                breakdown["unmet.db_check"] = breakdown.get("unmet.db_check", 0) + 1
        return MappingProxyType(breakdown)

    def to_payload(self) -> dict[str, object]:
        passed = sum(1 for item in self.episodes if item.passed)
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "record": "tau2_run",
            "benchmark": "tau2",
            "required_trials": self.required_trials,
            "declared_task_ids": list(self.declared_task_ids),
            "task_ids": list(self.task_ids),
            "episode_count": len(self.episodes),
            "episodes": [item.to_payload() for item in self.episodes],
            "run_info": dict(self.run_info or {}),
            "totals": {
                "passed_count": passed,
                "failed_count": len(self.episodes) - passed,
                "reward_mean": self.reward_mean() if self.episodes else None,
                "pass_rate": self.pass_rate() if self.episodes else None,
            },
            "failure_breakdown": dict(self.failure_breakdown()),
        }
        validate_pure_process_payload(payload)
        return payload

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "Tau2Run":
        undeclared = frozenset(str(key) for key in value) - _RUN_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "tau2 run payload has undeclared fields: " + ",".join(sorted(undeclared))
            )
        return cls(
            episodes=tuple(
                Tau2Episode.from_payload(item) for item in value.get("episodes", ())
            ),
            required_trials=int(value["required_trials"]),  # type: ignore[arg-type]
            declared_task_ids=tuple(str(item) for item in value.get("declared_task_ids", ())),
            run_info=dict(value.get("run_info") or {}),
        )

    def terminal_outcome_payload(self) -> dict[str, object]:
        """The feedback channel's own shape: ``terminal_outcome``.

        tau2's score is the terminal outcome our channels already speak, so a tau2 row
        needs no new vocabulary -- one outcome per graded simulation, carrying the task
        identity and the pass bit and nothing else.
        """

        if not self.episodes:
            raise Tau2RunIncomplete("no graded simulations to report as outcomes")
        outcomes = [
            {"task_id": item.task_id, "passed": item.passed} for item in self.episodes
        ]
        passed = sum(1 for item in outcomes if item["passed"])
        return {
            "terminal_outcome": {
                "graded_episode_count": len(outcomes),
                "passed_count": passed,
                "failed_count": len(outcomes) - passed,
                "outcomes": outcomes,
            }
        }


def _episode_from_simulation(simulation: Mapping[str, Any], *, threshold: float) -> Tau2Episode:
    task_id = simulation.get("task_id")
    if task_id is None:
        raise Tau2ArtifactError("tau2 simulation has no task_id")
    trial = simulation.get("trial")
    if isinstance(trial, bool) or not isinstance(trial, int):
        raise Tau2ArtifactError(f"tau2 simulation has invalid trial value: {trial!r}")
    reward_info = simulation.get("reward_info")
    reward = reward_info.get("reward") if isinstance(reward_info, Mapping) else None
    if isinstance(reward, bool) or not isinstance(reward, (int, float)):
        raise Tau2RunIncomplete(
            f"tau2 task {task_id} trial {trial} has no numeric reward"
        )
    reward = float(reward)
    if not math.isfinite(reward):
        raise Tau2ArtifactError(f"tau2 task {task_id} trial {trial} has a non-finite reward")

    db_check = reward_info.get("db_check") if isinstance(reward_info, Mapping) else None
    db_passed = db_check.get("db_match") if isinstance(db_check, Mapping) else None
    db_reward = db_check.get("db_reward") if isinstance(db_check, Mapping) else None
    messages = simulation.get("messages")
    seed = simulation.get("seed")
    duration = simulation.get("duration")
    counts = {
        # Each family is reduced to (met, total); the assertion text is never read.
        name: _check_counts(
            reward_info.get(name) if isinstance(reward_info, Mapping) else None
        )[:2]
        for name in _CHECK_LISTS
    }
    return Tau2Episode(
        task_id=str(task_id),
        trial=trial,
        reward=reward,
        passed=reward >= threshold,
        seed=None if isinstance(seed, bool) or not isinstance(seed, int) else seed,
        termination_reason=(
            None
            if simulation.get("termination_reason") is None
            else str(simulation.get("termination_reason"))
        ),
        duration_seconds=(
            float(duration)
            if isinstance(duration, (int, float)) and not isinstance(duration, bool)
            else None
        ),
        message_count=len(messages) if isinstance(messages, list) else 0,
        db_check_passed=db_passed if type(db_passed) is bool else None,
        db_reward=(
            float(db_reward)
            if isinstance(db_reward, (int, float)) and not isinstance(db_reward, bool)
            else None
        ),
        env_assertions=counts["env_assertions"],
        action_checks=counts["action_checks"],
        nl_assertions=counts["nl_assertions"],
        communicate_checks=counts["communicate_checks"],
    )


def _run_info(info: object) -> dict[str, object]:
    """The run-level facts worth keeping, with every content-bearing key left out.

    ``info`` also carries the user simulator's prompt configuration and, in some
    versions, the task list; only the identifiers and counts below are copied.
    """

    if not isinstance(info, Mapping):
        return {}
    keep: dict[str, object] = {}
    for key in ("git_commit", "num_trials", "max_steps", "max_errors", "domain", "agent_llm"):
        value = info.get(key)
        if isinstance(value, (str, int, float, bool)) and value is not None:
            keep[str(key)] = value
    for key in ("agent_info", "user_info"):
        nested = info.get(key)
        if isinstance(nested, Mapping) and isinstance(nested.get("llm"), str):
            keep[f"{key}.llm"] = nested["llm"]
    return keep


def read_results(
    path: Path,
    *,
    required_trials: int | None = None,
    expected_task_ids: Iterable[str] | None = None,
    pass_threshold: float = 1.0,
) -> Tau2Run:
    """Read one tau2 ``results.json`` and refuse anything unscoreable.

    ``required_trials`` defaults to the run's own declared ``info.num_trials``, and
    giving both is allowed only if they agree.  **``expected_task_ids`` is not optional
    for a formal row**: ``info`` carries no task list, so a run interrupted part-way
    reads as complete on its own (a run asked for two tasks and holding one is the
    concrete case in the tests).  Passing the declared set is what turns that into a
    refusal, and it is the same reconciliation tau2's own scorer performs against the
    benchmark's task list.
    """

    target = Path(path)
    if target.is_dir():
        target = target / "results.json"
    if not target.is_file():
        raise Tau2ArtifactError(f"tau2 results file does not exist: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Tau2ArtifactError(f"cannot read tau2 results file {target}: {exc}") from exc
    if not isinstance(data, Mapping):
        raise Tau2ArtifactError("tau2 results root must be a JSON object")

    info = data.get("info")
    declared_trials = info.get("num_trials") if isinstance(info, Mapping) else None
    if required_trials is None:
        if isinstance(declared_trials, bool) or not isinstance(declared_trials, int):
            raise Tau2ArtifactError(
                "tau2 results declare no integer info.num_trials; pass required_trials"
            )
        required_trials = declared_trials
    if type(required_trials) is not int or required_trials < 1:
        raise Tau2ArtifactError("required_trials must be a positive integer")
    if (
        isinstance(declared_trials, int)
        and not isinstance(declared_trials, bool)
        and declared_trials != required_trials
    ):
        raise Tau2RunIncomplete(
            f"tau2 results declare num_trials={declared_trials}; expected {required_trials}"
        )

    simulations = data.get("simulations")
    if not isinstance(simulations, list) or not simulations:
        raise Tau2RunIncomplete("tau2 results carry no simulations")

    threshold = float(pass_threshold)
    episodes: list[Tau2Episode] = []
    seen: dict[str, set[int]] = {}
    for index, simulation in enumerate(simulations):
        if not isinstance(simulation, Mapping):
            raise Tau2ArtifactError(f"tau2 simulation {index} must be an object")
        episode = _episode_from_simulation(simulation, threshold=threshold)
        if episode.trial >= required_trials:
            raise Tau2RunIncomplete(
                f"tau2 task {episode.task_id} has out-of-range trial {episode.trial}; "
                f"expected 0..{required_trials - 1}"
            )
        if episode.trial in seen.setdefault(episode.task_id, set()):
            raise Tau2RunIncomplete(
                f"tau2 task {episode.task_id} has duplicate trial {episode.trial}"
            )
        seen[episode.task_id].add(episode.trial)
        episodes.append(episode)

    expected_trials = set(range(required_trials))
    for task_id, trials in sorted(seen.items()):
        if trials != expected_trials:
            raise Tau2RunIncomplete(
                f"tau2 task {task_id} has an incomplete trial matrix; "
                f"missing={sorted(expected_trials - trials)}, "
                f"extra={sorted(trials - expected_trials)}"
            )

    declared = tuple(str(item) for item in (expected_task_ids or ()))
    observed = set(seen)
    if declared:
        declared_set = set(declared)
        if len(declared) != len(declared_set):
            raise Tau2ArtifactError("expected task identities must be unique")
        if declared_set != observed:
            raise Tau2RunIncomplete(
                "observed task set does not match the declared tasks; "
                f"missing={sorted(declared_set - observed)}, "
                f"extra={sorted(observed - declared_set)}"
            )

    return Tau2Run(
        episodes=tuple(sorted(episodes, key=lambda item: (item.task_id, item.trial))),
        required_trials=required_trials,
        declared_task_ids=declared,
        run_info=_run_info(info),
    )


__all__ = [
    "TAU2_RESULTS_SCHEMA_VERSION",
    "Tau2ArtifactError",
    "Tau2Episode",
    "Tau2Run",
    "Tau2RunIncomplete",
    "read_results",
]
