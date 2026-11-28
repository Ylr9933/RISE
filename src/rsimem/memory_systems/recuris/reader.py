"""Read a Recuris run back as RSIMem evidence, and refuse partial runs.

Recuris is a peer harness rather than a memory library, so RSIMem cannot host it the
way it hosts AdaMem; what RSIMem can do alone is read a Recuris run back.  This module
does that, and both of its refusals are copied from Recuris' own discipline rather
than invented here:

* ``tools/avgk.py`` states that its validator "fails closed on missing/duplicate
  trials, infrastructure errors, or missing rewards so partial runs cannot be mistaken
  for baseline scores" -- so an incomplete trial matrix is **starved**, never averaged
  over whatever happens to be present.  A mean over a partial matrix is a number
  wearing a mean's name, the same failure ``resource_telemetry.total()`` refuses;
* ``fingerprint.py`` states that "a run whose score moved but whose fingerprint shows
  zero mechanism activity is **VARIANCE, not effect**" -- so attribution is refused
  when the prescribed carrier never fired (``metaagent/gates.py:89-97``).

Everything this module emits is content-free: identities, counts and numbers.  The
trajectory is deliberately *not* carried here; it belongs to the ``trajectory``
channel, and mixing it into a content-free evidence plane is what the key-based guard
exists to prevent.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from rsimem.memory.evidence_planes import validate_pure_process_payload

RECURIS_READER_SCHEMA_VERSION = 1

_EPISODE_PAYLOAD_KEYS = frozenset(
    {
        "task_id",
        "trial",
        "seed",
        "reward",
        "passed",
        "termination_reason",
        "message_count",
    }
)
_RUN_PAYLOAD_KEYS = frozenset(
    {
        "schema_version",
        "record",
        "required_trials",
        "declared_task_ids",
        "task_ids",
        "episode_count",
        "episodes",
        "fingerprint",
        "fingerprint_sims",
        "totals",
    }
)


class RecurisArtifactError(ValueError):
    """A Recuris artifact that cannot be read as a scoreable run."""


class RecurisRunIncomplete(RecurisArtifactError):
    """The trial matrix is not complete, so no aggregate may be formed."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(
            "Recuris run is not a complete, scoreable trial matrix: " + detail
        )


class RecurisFingerprintMissing(RecurisArtifactError):
    """Attribution was requested but the prescribed mechanism never fired."""

    def __init__(self, carriers: Iterable[str]) -> None:
        self.carriers = tuple(sorted(set(carriers)))
        super().__init__(
            "Recuris fingerprint shows no activity for: "
            + ",".join(self.carriers)
            + " (a score that moved without the mechanism firing is variance, not effect)"
        )


@dataclass(frozen=True, slots=True)
class RecurisEpisode:
    """One graded simulation: the granularity Recuris itself scores at."""

    task_id: str
    trial: int
    reward: float
    passed: bool
    seed: int | None = None
    termination_reason: str | None = None
    message_count: int = 0
    schema_version: int = RECURIS_READER_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != RECURIS_READER_SCHEMA_VERSION:
            raise ValueError("unsupported Recuris reader schema version")
        if not isinstance(self.task_id, str) or not self.task_id.strip():
            raise RecurisArtifactError("Recuris episode requires a task identity")
        if isinstance(self.trial, bool) or not isinstance(self.trial, int) or self.trial < 0:
            raise RecurisArtifactError(f"Recuris episode has invalid trial: {self.trial!r}")
        if isinstance(self.reward, bool) or not isinstance(self.reward, (int, float)):
            raise RecurisArtifactError("Recuris episode reward must be numeric")
        object.__setattr__(self, "reward", float(self.reward))
        if not math.isfinite(self.reward):
            raise RecurisArtifactError("Recuris episode reward must be finite")
        if type(self.passed) is not bool:
            raise TypeError("Recuris episode pass verdict must be bool")
        if type(self.message_count) is not int or self.message_count < 0:
            raise RecurisArtifactError("Recuris episode message count must be a non-negative integer")

    def to_payload(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "trial": self.trial,
            "seed": self.seed,
            "reward": self.reward,
            "passed": self.passed,
            "termination_reason": self.termination_reason,
            "message_count": self.message_count,
        }

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "RecurisEpisode":
        undeclared = frozenset(str(key) for key in value) - _EPISODE_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "Recuris episode payload has undeclared fields: "
                + ",".join(sorted(undeclared))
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
            message_count=int(value.get("message_count") or 0),
        )


@dataclass(frozen=True, slots=True)
class RecurisRun:
    """A complete Recuris run, plus the fingerprint that says it did something."""

    episodes: tuple[RecurisEpisode, ...]
    required_trials: int
    declared_task_ids: tuple[str, ...] = ()
    fingerprint: Mapping[str, int] | None = None
    fingerprint_sims: int = 0
    schema_version: int = RECURIS_READER_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != RECURIS_READER_SCHEMA_VERSION:
            raise ValueError("unsupported Recuris reader schema version")
        object.__setattr__(self, "episodes", tuple(self.episodes))
        if type(self.required_trials) is not int or self.required_trials < 1:
            raise ValueError("Recuris run required_trials must be a positive integer")
        object.__setattr__(self, "declared_task_ids", tuple(self.declared_task_ids))
        counts = {
            str(key): int(value) for key, value in dict(self.fingerprint or {}).items()
        }
        if any(value < 0 for value in counts.values()):
            raise RecurisArtifactError("Recuris fingerprint counters must not be negative")
        object.__setattr__(self, "fingerprint", MappingProxyType(counts))

    @property
    def episode_count(self) -> int:
        return len(self.episodes)

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(sorted({item.task_id for item in self.episodes}))

    @property
    def has_fingerprint_activity(self) -> bool:
        return any(value > 0 for value in self.fingerprint.values())

    def trials_for(self, task_id: str) -> tuple[RecurisEpisode, ...]:
        return tuple(
            sorted(
                (item for item in self.episodes if item.task_id == task_id),
                key=lambda item: item.trial,
            )
        )

    def reward_mean(self) -> float:
        if not self.episodes:
            raise RecurisArtifactError("an empty Recuris run has no mean reward")
        return sum(item.reward for item in self.episodes) / len(self.episodes)

    def pass_rate(self) -> float:
        if not self.episodes:
            raise RecurisArtifactError("an empty Recuris run has no pass rate")
        return sum(1 for item in self.episodes if item.passed) / len(self.episodes)

    def to_payload(self) -> dict[str, object]:
        passed = sum(1 for item in self.episodes if item.passed)
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "record": "recuris_run",
            "required_trials": self.required_trials,
            "declared_task_ids": list(self.declared_task_ids),
            "task_ids": list(self.task_ids),
            "episode_count": len(self.episodes),
            "episodes": [item.to_payload() for item in self.episodes],
            "fingerprint": dict(self.fingerprint),
            "fingerprint_sims": self.fingerprint_sims,
            "totals": {
                "passed_count": passed,
                "failed_count": len(self.episodes) - passed,
                "reward_mean": self.reward_mean() if self.episodes else None,
                "pass_rate": self.pass_rate() if self.episodes else None,
            },
        }
        validate_pure_process_payload(payload)
        return payload

    @classmethod
    def from_payload(cls, value: Mapping[str, Any]) -> "RecurisRun":
        undeclared = frozenset(str(key) for key in value) - _RUN_PAYLOAD_KEYS
        if undeclared:
            raise ValueError(
                "Recuris run payload has undeclared fields: "
                + ",".join(sorted(undeclared))
            )
        return cls(
            episodes=tuple(
                RecurisEpisode.from_payload(item) for item in value.get("episodes", ())
            ),
            required_trials=int(value["required_trials"]),  # type: ignore[arg-type]
            declared_task_ids=tuple(str(item) for item in value.get("declared_task_ids", ())),
            fingerprint=dict(value.get("fingerprint") or {}),
            fingerprint_sims=int(value.get("fingerprint_sims") or 0),
        )

    def terminal_outcome_payload(self) -> dict[str, object]:
        """The existing ``terminal_outcome`` channel shape, one outcome per episode.

        Matches ``build_outcome_only_feedback`` (``experiments/adamem/adamem_runtime.py``):
        ``graded_episode_count`` counts episodes and each outcome keeps only the task
        identity and the pass bit, so a granularity mistake cannot smuggle grader
        internals through this channel.
        """

        if not self.episodes:
            raise RecurisRunIncomplete("no graded episodes to report as outcomes")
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

    def attribution_evidence(self, carriers: Iterable[str]) -> Mapping[str, int]:
        """Counter values for the carriers a mechanism claims, or a refusal.

        A run whose score moved while the prescribed carrier never fired cannot be
        credited to that mechanism, and saying so is the whole point of the check.
        """

        wanted = tuple(sorted({str(item) for item in carriers}))
        if not wanted:
            raise ValueError("attribution needs at least one carrier to look for")
        counts = {carrier: int(self.fingerprint.get(carrier, 0)) for carrier in wanted}
        silent = [carrier for carrier, value in counts.items() if value <= 0]
        if silent:
            raise RecurisFingerprintMissing(silent)
        return MappingProxyType(counts)


def read_fingerprint(path: Path) -> tuple[Mapping[str, int], int]:
    """Aggregate a Recuris fingerprint jsonl exactly as ``fingerprint.aggregate`` does.

    One line per conversation, counters summed across lines, and the number of lines
    reported so a caller can see how much of the run the fingerprint actually covers.
    """

    target = Path(path)
    if not target.is_file():
        raise RecurisArtifactError(f"fingerprint file does not exist: {target}")
    totals: dict[str, int] = {}
    sims = 0
    for line_number, raw in enumerate(
        target.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RecurisArtifactError(
                f"malformed fingerprint record at line {line_number}"
            ) from exc
        if not isinstance(record, Mapping):
            raise RecurisArtifactError(
                f"fingerprint record at line {line_number} must be an object"
            )
        counters = record.get("counters") or {}
        if not isinstance(counters, Mapping):
            raise RecurisArtifactError(
                f"fingerprint counters at line {line_number} must be an object"
            )
        sims += 1
        for name, value in counters.items():
            if isinstance(value, bool) or not isinstance(value, int):
                raise RecurisArtifactError(
                    f"fingerprint counter {name} must be an integer"
                )
            totals[str(name)] = totals.get(str(name), 0) + value
    return MappingProxyType(totals), sims


def read_run(
    results_path: Path,
    *,
    required_trials: int | None = None,
    expected_task_ids: Iterable[str] | None = None,
    fingerprint_path: Path | None = None,
    pass_threshold: float = 1.0,
) -> RecurisRun:
    """Read one ``results.json``, refusing everything Recuris' own validator refuses.

    ``required_trials`` defaults to the run's own declared ``info.num_trials``; giving
    both is allowed only if they agree, mirroring the manifest reconciliation
    ``avgk`` performs.  Without ``expected_task_ids`` a wholly missing task cannot be
    detected -- the observed tasks are all there is to compare against -- which is why
    ``avgk`` reconciles against a manifest and why this parameter exists.
    """

    target = Path(results_path)
    if target.is_dir():
        target = target / "results.json"
    if not target.is_file():
        raise RecurisArtifactError(f"results file does not exist: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RecurisArtifactError(f"cannot read results file {target}: {exc}") from exc
    if not isinstance(data, Mapping):
        raise RecurisArtifactError("results root must be a JSON object")

    info = data.get("info")
    declared_trials = info.get("num_trials") if isinstance(info, Mapping) else None
    if required_trials is None:
        if isinstance(declared_trials, bool) or not isinstance(declared_trials, int):
            raise RecurisArtifactError(
                "results declare no integer info.num_trials; pass required_trials"
            )
        required_trials = declared_trials
    if type(required_trials) is not int or required_trials < 1:
        raise RecurisArtifactError("required_trials must be a positive integer")
    if (
        isinstance(declared_trials, int)
        and not isinstance(declared_trials, bool)
        and declared_trials != required_trials
    ):
        raise RecurisRunIncomplete(
            f"results declare num_trials={declared_trials}; expected {required_trials}"
        )

    simulations = data.get("simulations")
    if not isinstance(simulations, list) or not simulations:
        raise RecurisRunIncomplete("results carry no simulations")

    threshold = float(pass_threshold)
    episodes: list[RecurisEpisode] = []
    seen: dict[str, set[int]] = {}
    for index, simulation in enumerate(simulations):
        if not isinstance(simulation, Mapping):
            raise RecurisArtifactError(f"simulation {index} must be an object")
        task_id = simulation.get("task_id")
        if task_id is None:
            raise RecurisArtifactError(f"simulation {index} has no task_id")
        task_key = str(task_id)
        trial = simulation.get("trial")
        if isinstance(trial, bool) or not isinstance(trial, int):
            raise RecurisArtifactError(
                f"simulation {index} has invalid trial value: {trial!r}"
            )
        if trial < 0 or trial >= required_trials:
            raise RecurisRunIncomplete(
                f"task {task_key} has out-of-range trial {trial}; "
                f"expected 0..{required_trials - 1}"
            )
        if trial in seen.setdefault(task_key, set()):
            raise RecurisRunIncomplete(f"task {task_key} has duplicate trial {trial}")
        seen[task_key].add(trial)
        reward_info = simulation.get("reward_info")
        reward = reward_info.get("reward") if isinstance(reward_info, Mapping) else None
        if isinstance(reward, bool) or not isinstance(reward, (int, float)):
            raise RecurisRunIncomplete(
                f"task {task_key} trial {trial} has no numeric reward"
            )
        messages = simulation.get("messages")
        seed = simulation.get("seed")
        episodes.append(
            RecurisEpisode(
                task_id=task_key,
                trial=trial,
                reward=float(reward),
                passed=float(reward) >= threshold,
                seed=None if isinstance(seed, bool) or not isinstance(seed, int) else seed,
                termination_reason=(
                    None
                    if simulation.get("termination_reason") is None
                    else str(simulation.get("termination_reason"))
                ),
                message_count=len(messages) if isinstance(messages, list) else 0,
            )
        )

    expected_trials = set(range(required_trials))
    for task_key, trials in sorted(seen.items()):
        if trials != expected_trials:
            raise RecurisRunIncomplete(
                f"task {task_key} has an incomplete trial matrix; "
                f"missing={sorted(expected_trials - trials)}, "
                f"extra={sorted(trials - expected_trials)}"
            )

    declared = tuple(str(item) for item in (expected_task_ids or ()))
    observed = set(seen)
    if declared:
        declared_set = set(declared)
        if len(declared) != len(declared_set):
            raise RecurisArtifactError("expected task identities must be unique")
        if declared_set != observed:
            raise RecurisRunIncomplete(
                "observed task set does not match the declared tasks; "
                f"missing={sorted(declared_set - observed)}, "
                f"extra={sorted(observed - declared_set)}"
            )
    # No separate simulation-count check: every simulation carries a task identity
    # and a trial, and the per-task matrices above already prove each task holds
    # exactly ``range(required_trials)``.  The total is therefore
    # ``len(observed) * required_trials`` by construction -- a count check here would
    # be unreachable code that only looks like a safeguard.

    fingerprint: Mapping[str, int] = MappingProxyType({})
    fingerprint_sims = 0
    if fingerprint_path is not None:
        fingerprint, fingerprint_sims = read_fingerprint(fingerprint_path)

    return RecurisRun(
        episodes=tuple(sorted(episodes, key=lambda item: (item.task_id, item.trial))),
        required_trials=required_trials,
        declared_task_ids=declared,
        fingerprint=fingerprint,
        fingerprint_sims=fingerprint_sims,
    )


__all__ = [
    "RECURIS_READER_SCHEMA_VERSION",
    "RecurisArtifactError",
    "RecurisEpisode",
    "RecurisFingerprintMissing",
    "RecurisRun",
    "RecurisRunIncomplete",
    "read_fingerprint",
    "read_run",
]
