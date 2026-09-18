"""One arm of a tau2 campaign: benchmark, host and method composed, and what it records.

An *arm* is the triple -- one benchmark, one host, one method -- and a campaign is several
arms compared.  They are composed here rather than inside each other, which is what lets a
method be added without touching a host and a host be swapped without touching the
benchmark.  The pieces cross the boundary as opaque callables:

* the **benchmark** supplies its cases, runs one episode and scores it
  (``benchmarks/tau2``, behind :class:`BenchmarkSlot`);
* the **host** builds the agent for one episode and returns the turn callable, applying
  whatever the method asked for (:class:`HostFactory`);
* the **method** is a :class:`MethodContribution` -- toolsets, environment, an optional
  turn wrapper -- and is the only one of the three that knows anything about memory.

This module imports neither a host nor a method.  It is the run layer, so it *may*; being
unable to is what makes the orthogonality checkable instead of aspirational.

Two things it records deliberately.  Every episode carries the configuration that produced
it -- models, endpoints, judge, arm -- because a number whose configuration lives in a shell
history is a number nobody can attribute later.  And a failed *episode* stays apart from a
failed *score*: retail's reward is judged by an LLM, and a judge outage after a completed
episode must not read as an agent that gave up.  That distinction is not hypothetical; it
is how the hardest three retail episodes were lost before it existed.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

from rsimem.benchmarks.tau2.adapter import criterion_summary
from rsimem.benchmarks.tau2.events import canonical_events


@dataclass(frozen=True, slots=True)
class MethodContribution:
    """What enabling one method means for one arm.

    Data rather than behaviour wherever it can be: toolsets and environment are what a
    memory system actually needs from a host like hermes, and keeping them declarative
    means the host stays in charge of how they are applied.
    """

    method_id: str
    #: Extra toolsets to enable for this arm (a memory tool, say).
    toolsets: tuple[str, ...] = ()
    #: Environment the host should run with -- a persistent home directory, for instance,
    #: which is what makes memory outlive an episode.
    environment: Mapping[str, str] = field(default_factory=dict)
    #: Optional wrapper around the host's turn, so a method can inject before it and read
    #: it after, without the host knowing a method exists.  Applied by the host, which is
    #: the only side that knows the turn's shape; it takes the case ID as well as the turn,
    #: because a method that accumulates has to know which episode it is in.
    wrap_turn: Callable[[Any, str], Any] | None = None
    #: Optional: called once per *measured* episode with its record, which is how a method
    #: receives feedback.  Deliberately after scoring rather than during the episode -- a
    #: method acting on a partial outcome would be doing something else -- and deliberately
    #: not called for an unmeasured one, so lessons come from tasks rather than apparatus.
    observe: Callable[[Any], None] | None = None
    #: Optional: ``hints(tool_name, arguments) -> extra search strings``, applied by the host to
    #: a *read-only* retrieval tool.  The point of it is where the result lands.  A method that
    #: writes advice into the conversation is asking the agent to act on it, and measured on
    #: `banking_knowledge` the agent read the advice, searched a third more, and found the same
    #: documents: the hint reached its context and not its behaviour.  A hook here puts what the
    #: method knows into the *tool result*, which the agent reads by definition.  The host still
    #: decides which tools are safe to apply it to, and every extra call it makes is the host's,
    #: not the model's -- any write tool is out of scope by construction.
    retrieval_hints: Callable[[str, Mapping[str, Any]], Sequence[str]] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.method_id, str) or not self.method_id.strip():
            raise ValueError("method ID must be a non-empty string")
        object.__setattr__(self, "toolsets", tuple(self.toolsets))
        object.__setattr__(self, "environment", dict(self.environment))
        for name in ("wrap_turn", "observe"):
            hook = getattr(self, name)
            if hook is not None and not callable(hook):
                raise TypeError(f"{name} must be callable when present")


def completed_case_ids(results_path: Path) -> frozenset[str]:
    """Which cases a results file already holds, so a run can pick up where it stopped.

    Deliberately reads the *measured* and the failed rows alike: a case that failed is a
    result too, and re-running it would spend an episode to learn the same thing.  A file
    that cannot be read counts as empty, because refusing to start is worse than repeating
    one episode.
    """

    path = Path(results_path)
    if not path.is_file():
        return frozenset()
    seen: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                payload = json.loads(line)
                case_id = payload.get("case_id")
                if isinstance(case_id, str) and case_id:
                    seen.add(case_id)
    except (OSError, json.JSONDecodeError):
        return frozenset()
    return frozenset(seen)


def pending_cases(cases: Sequence[Any], done: Sequence[str]) -> tuple[Any, ...]:
    """The cases still to run, in their original order."""

    finished = set(done)
    return tuple(case for case in cases if str(getattr(case, "case_id", "")) not in finished)


def channel_subsets(
    *, base: Sequence[str], vary: Sequence[str] = (), mode: str = "add-one"
) -> tuple[frozenset[str], ...]:
    """The arms of a channel ablation, derived rather than assembled by hand.

    Each returned subset differs from ``base`` in exactly one declared channel, which is the
    whole point: the independent variable has to be the only difference between two arms, and
    two runs today were launched with a hand-written pair that differed in two -- one of them
    accidentally, leaving both arms without the trajectory at all.

    ``add-one`` answers "what does adding this channel buy?", ``leave-one-out`` answers "what
    breaks without it?", and the base subset is always first so a sweep has something to
    compare against.
    """

    base_set = frozenset(str(channel) for channel in base)
    varying = tuple(str(channel) for channel in vary)
    if mode not in {"add-one", "leave-one-out"}:
        raise ValueError(f"unknown ablation mode {mode!r}")
    if not base_set:
        raise ValueError("an ablation needs a base channel set")
    if not varying:
        raise ValueError("an ablation needs at least one channel to vary")
    if len(set(varying)) != len(varying):
        raise ValueError("the varied channels must be unique")
    if mode == "add-one" and base_set & set(varying):
        raise ValueError(
            "add-one must vary channels the base does not already declare: "
            + ", ".join(sorted(base_set & set(varying)))
        )
    if mode == "leave-one-out" and not set(varying) <= base_set:
        raise ValueError(
            "leave-one-out must vary channels the base declares: "
            + ", ".join(sorted(set(varying) - base_set))
        )

    subsets = [base_set]
    for channel in varying:
        subsets.append(
            base_set | {channel} if mode == "add-one" else base_set - {channel}
        )
    return tuple(subsets)


def no_memory_arm() -> MethodContribution:
    """The baseline: the host's own tools and nothing else.

    Named rather than left as the absence of a record, so that "no method" is a choice the
    results file states.
    """

    return MethodContribution(method_id="none")


@dataclass(frozen=True, slots=True)
class HostTurn:
    """What a host hands back for one episode: the turn, and its tool-execution log."""

    turn: Callable[[str, Sequence[Mapping[str, Any]]], Sequence[Mapping[str, Any]]]
    #: The log the benchmark reads to rebuild the trajectory.  A host that runs its own
    #: tools must supply one; a host that lets the benchmark run them may pass ``None``.
    executed: list[Any] | None = None
    #: Model usage per turn, as the host reports it.  A list the host appends to while the
    #: episode runs, summed into the record when it ends.
    usage: list[Mapping[str, Any]] | None = None


class HostFactory(Protocol):  # pragma: no cover - structural typing only
    def __call__(
        self, environment: Any, *, method: MethodContribution, state_dir: Path, case_id: str
    ) -> HostTurn: ...


class ScoredEpisode(Protocol):  # pragma: no cover - structural typing only
    """What a benchmark's ``run`` must return: something scorable *and* renderable.

    ``to_json`` is not bookkeeping.  The ``canonical_events`` channel is a pure function of the
    episode payload, so a benchmark whose episode cannot render itself cannot produce that
    channel; requiring the method here is what keeps the run layer from handing a declaring
    method an empty stream and calling it the absence of information.
    """

    termination_reason: Any
    step_count: int
    num_errors: int
    harness_error: str | None

    def to_json(self) -> Mapping[str, Any]: ...


class BenchmarkSlot(Protocol):  # pragma: no cover - structural typing only
    """The three things the run layer needs from a benchmark, and nothing else."""

    def enumerate_cases(self, split: Any) -> Sequence[Any]: ...

    def materialize(self, case: Any) -> Any:
        """The live objects for one case; the result is opaque except for ``environment``."""

    def run(
        self,
        case: Any,
        *,
        agent_turn: Any,
        executed: Any,
        max_steps: int,
        options: Mapping[str, Any] | None = None,
    ) -> Any:
        """Run one materialized case and return something ``score`` accepts.

        ``options`` carries run configuration the benchmark may interpret; the run layer
        passes it through without knowing what is in it.
        """

    def score(self, result: Any, case: Any) -> Any: ...

    def save_episode(self, result: Any, path: Path) -> Any:
        """Write a finished episode somewhere it can be scored again, or raise."""

    def load_episode(self, path: Path) -> Any: ...


@dataclass(frozen=True, slots=True)
class EpisodeRecord:
    """One episode, content-free, with the configuration that produced it."""

    arm: str
    method: str
    #: Whether the method was allowed to update during this episode.  A row that does not
    #: say this cannot be placed in a train or a held-out phase after the fact, and the two
    #: phases differ in exactly this.
    learning: bool
    domain: str
    case_id: str
    agent_model: str
    agent_endpoint: str
    user_model: str
    user_endpoint: str
    judge_model: str
    #: The model a method uses to update itself, empty for a method that has no updater.  A
    #: memory result whose updater is unknown cannot be reproduced, and cannot be compared
    #: with one that used a different one.
    updater_model: str
    reasoning_effort: str
    termination: str
    reward: float | None
    db_match: bool | None
    #: The episode itself failed: nothing was measured.
    harness_error: str | None
    #: The episode ran and could not be scored: the work is real, the number is missing.
    score_error: str | None
    #: The episode was measured but the *method* failed to learn from it (a broken updater
    #: reply, a provider error in the writer).  Separate from both of the above because it
    #: says nothing about the episode and everything about the arm: a run whose updater
    #: failed every time is not the condition it claims to be.
    method_error: str | None
    step_count: int
    num_errors: int
    #: What the episode cost.  Summed from the host's own per-turn report; ``None`` when the
    #: host does not account for usage, which is different from costing nothing.
    agent_tokens: int | None
    agent_cost_usd: float | None
    api_calls: int
    tool_calls: int
    #: The tool names, in order.  Kept because a method's retrieval keys on them and a
    #: count cannot tell "cancelled the booking" from "looked up the weather".
    tools: tuple[str, ...]
    messages: int
    wall_seconds: float
    #: The episode as the ``canonical_events`` channel renders it.  Produced by the run layer
    #: rather than by the method, so that any method declaring the channel is handed the same
    #: stream.  Stored on the row because "what did the updater actually see" is not answerable
    #: afterwards from a score, and because the rendering is a pure function of the episode --
    #: keeping it here is what lets a later analysis check that claim.
    canonical_events: tuple[str, ...] = ()
    #: User turns the simulator had to be asked for more than once.  Apparatus telemetry, kept
    #: on the row because "the user model truncated twice here" is invisible in a score and
    #: would otherwise be rediscovered as an unexplained difference between arms.
    user_retries: int = 0
    #: Which of tau2's reward criteria the episode met, as ``{"DB": "1/1"}``.  tau2's reward is
    #: their product, so a zero is otherwise indistinguishable between "the agent did the wrong
    #: thing" and "the agent did the right thing and did not say so" -- and the two call for
    #: different fixes from a memory system.  Empty for a benchmark without such criteria.
    criteria: Mapping[str, str] = field(default_factory=dict)

    @property
    def measured(self) -> bool:
        """Whether this row is a reading rather than a failure of the apparatus."""

        return (
            self.harness_error is None
            and self.score_error is None
            and self.reward is not None
        )

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ArmSummary:
    arm: str
    method: str
    episodes: int
    measured: int
    harness_failures: int
    unscored: int
    #: Measured episodes whose *update* failed.  A nonzero count here means the arm did not
    #: run the condition it is named after, however healthy its scores look.
    method_failures: int
    mean_reward: float | None
    reward_min: float | None
    reward_max: float | None
    wall_minutes: float
    #: Total model cost and tokens for the arm, ``None`` when the host did not report them.
    cost_usd: float | None
    tokens: int | None
    #: Cases every measured episode failed.  A case no arm passes is a constant rather than
    #: a reading: left in, it lowers every condition's mean equally and hides the
    #: differences a campaign is looking for.
    always_failed: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


#: How many identical failures, before any tool call, mean the apparatus is broken rather
#: than unlucky.  Three, because two in a row happens and thirty in a row is a wasted hour.
SYSTEMIC_FAILURE_STREAK = 3


def failure_fingerprint(message: str) -> str:
    """An error's identity without its volatile parts (request ids, ports, timings).

    Identifiers are dropped first -- anything long that mixes letters and digits is an id,
    not prose -- and then everything but letters, so request ids, ports, timings and digests
    all disappear.  A comparison that has to know which parts of a provider's message vary
    stops working the next time the provider rewords it.
    """

    without_ids = re.sub(r"\b(?=\w*\d)(?=\w*[a-z])\w{6,}\b", " ", message.lower())
    collapsed = re.sub(r"[^a-z: ]+", " ", without_ids)
    return re.sub(r"\s+", " ", collapsed)[:160]


def run_arm(
    *,
    arm: str,
    benchmark: BenchmarkSlot,
    cases: Sequence[Any],
    host: HostFactory,
    method: MethodContribution,
    state_dir: Path,
    split: Any,
    strategy: Mapping[str, str],
    max_steps: int,
    learn: bool = True,
    options: Mapping[str, Any] | None = None,
    trajectory_dir: Path | None = None,
    on_record: Callable[[EpisodeRecord], None] | None = None,
) -> tuple[EpisodeRecord, ...]:
    """Run one arm over its cases, one episode at a time.

    Stops early when the same failure repeats before any tool call, because that is a
    broken apparatus rather than a result: it returns the episodes it did record, and the
    caller sees fewer records than cases -- which is the honest way to report it, since a
    summary of the cases that never ran would be a summary of nothing.
    """

    records: list[EpisodeRecord] = []
    repeated: dict[str, int] = {}
    for case in cases:
        record = run_case(
            arm=arm,
            benchmark=benchmark,
            case=case,
            host=host,
            method=method,
            state_dir=state_dir,
            split=split,
            strategy=strategy,
            max_steps=max_steps,
            learn=learn,
            options=options,
            trajectory_dir=trajectory_dir,
        )
        records.append(record)
        if on_record is not None:
            on_record(record)
        if record.harness_error and record.tool_calls == 0:
            key = failure_fingerprint(record.harness_error)
            repeated[key] = repeated.get(key, 0) + 1
            if repeated[key] >= SYSTEMIC_FAILURE_STREAK:
                print(
                    f"\nstopping after {len(records)} of {len(cases)} cases: the same failure "
                    f"occurred {repeated[key]} times before any tool call --\n  "
                    f"{record.harness_error}",
                    flush=True,
                )
                break
        else:
            repeated.clear()
    return tuple(records)


def run_case(
    *,
    arm: str,
    benchmark: BenchmarkSlot,
    case: Any,
    host: HostFactory,
    method: MethodContribution,
    state_dir: Path,
    split: Any,
    strategy: Mapping[str, str],
    max_steps: int,
    learn: bool = True,
    options: Mapping[str, Any] | None = None,
    trajectory_dir: Path | None = None,
) -> EpisodeRecord:
    """One case: run it, then score it -- and never let the second destroy the first."""

    base: dict[str, Any] = {
        "arm": arm,
        "method": method.method_id,
        "learning": learn,
        "domain": getattr(split, "value", str(split)),
        "case_id": str(getattr(case, "case_id", "unknown")),
        **{
            key: strategy.get(key, "")
            for key in (
                "agent_model", "agent_endpoint", "user_model", "user_endpoint",
                "judge_model", "reasoning_effort", "updater_model",
            )
        },
    }
    started = time.perf_counter()
    try:
        materialized = benchmark.materialize(case)
        # The host is handed the environment, never the task: the task is the answer key,
        # and a method that could read it would not be measuring anything.
        host_turn = host(
            materialized.environment,
            method=method,
            state_dir=state_dir,
            case_id=base["case_id"],
        )
        result = benchmark.run(
            materialized,
            agent_turn=host_turn.turn,
            executed=host_turn.executed,
            max_steps=max_steps,
            options=options,
        )
    except Exception as error:  # the episode produced nothing to score
        return EpisodeRecord(
            **base, termination="harness_crash", reward=None, db_match=None,
            harness_error=f"{type(error).__name__}: {error}", score_error=None,
            method_error=None,
            step_count=0, num_errors=0, agent_tokens=None, agent_cost_usd=None,
            api_calls=0, tool_calls=0, tools=(), messages=0,
            wall_seconds=time.perf_counter() - started,
        )

    wall = time.perf_counter() - started
    # Before scoring: an episode whose *score* fails is exactly the one worth keeping, and a
    # write afterwards would have nothing to write when scoring is what broke.
    if trajectory_dir is not None:
        try:
            benchmark.save_episode(result, Path(trajectory_dir) / f"{base['case_id']}.json")
        except Exception as error:  # never let bookkeeping destroy a reading
            print(f"  could not store the episode for {base['case_id']}: {error}", flush=True)
    reward_info, score_error = _score_with_retries(benchmark, result, case)
    db = getattr(reward_info, "db_check", None) if reward_info is not None else None
    record = EpisodeRecord(
        **base,
        termination=getattr(
            result.termination_reason, "value", str(result.termination_reason)
        ),
        reward=getattr(reward_info, "reward", None),
        db_match=getattr(db, "db_match", None),
        harness_error=result.harness_error,
        score_error=score_error,
        method_error=None,
        step_count=result.step_count,
        num_errors=result.num_errors,
        agent_tokens=_sum_usage(host_turn.usage, "total_tokens"),
        agent_cost_usd=_sum_usage(host_turn.usage, "estimated_cost_usd"),
        api_calls=int(_sum_usage(host_turn.usage, "api_calls") or 0),
        tool_calls=len(host_turn.executed or ()),
        tools=tuple(
            str(getattr(execution, "name", "")) for execution in (host_turn.executed or ())
        ),
        messages=len(result.messages),
        # The run layer produces the channel, once, for whoever declares it.  Computed from
        # the episode payload rather than from the protocol object so that the stream a run
        # recorded can be reproduced from the episode file alone.
        canonical_events=canonical_events(result.to_json()),
        criteria=criterion_summary(reward_info) if reward_info is not None else {},
        user_retries=int(getattr(result, "user_retries", 0) or 0),
        wall_seconds=wall,
    )
    if method.observe is not None and record.measured and learn:
        # Two conditions, both deliberate.  Not for an unmeasured episode: telling the
        # method about a harness failure would let it write lessons from the apparatus
        # rather than from the task.  And not when the run is frozen: a held-out phase that
        # kept updating would be measuring the artifact it is in the middle of changing.
        try:
            method.observe(record)
        except Exception as error:
            # The episode is measured and stays in the file; the *update* failed, and that
            # is what gets recorded.  Letting it propagate would throw away a perfectly good
            # reading because the method could not learn from it.
            record = replace(
                record, method_error=f"{type(error).__name__}: {error}"
            )
    return record


#: Backoff between scoring attempts.  A module constant rather than a parameter so that a
#: test can set it to zero without every caller having to thread a knob it does not care
#: about -- and a test that sleeps twelve seconds to prove a retry happened is a test that
#: stops being run.
SCORE_RETRY_DELAY_SECONDS = 2.0


def _sum_usage(usage: Sequence[Mapping[str, Any]] | None, field: str) -> float | None:
    """One field of the host's usage report, summed.  ``None`` when nothing was reported."""

    if not usage:
        return None
    values = [
        entry.get(field)
        for entry in usage
        if isinstance(entry.get(field), (int, float))
        and not isinstance(entry.get(field), bool)
    ]
    return sum(values) if values else None


def _score_with_retries(benchmark: BenchmarkSlot, result: Any, case: Any, *, attempts: int = 3):
    """Score a finished episode, retrying because the judge is not part of the episode.

    A judge outage after the agent has done the work is an apparatus failure, not a
    measurement: retrying costs seconds, and losing the episode costs the hardest sample in
    the set.
    """

    last: str | None = None
    for attempt in range(attempts):
        try:
            return benchmark.score(result, case), None
        except Exception as error:
            last = f"{type(error).__name__}: {error}"
            time.sleep(SCORE_RETRY_DELAY_SECONDS * (attempt + 1))
    return None, last


def summarize(arm: str, records: Sequence[EpisodeRecord]) -> ArmSummary:
    """One arm's totals, and the cases that no measured episode passed."""

    measured = [r for r in records if r.measured]
    rewards = [r.reward for r in measured]
    failures = [r for r in records if r.harness_error is not None]
    unscored = [r for r in records if r.harness_error is None and r.score_error is not None]
    return ArmSummary(
        arm=arm,
        method=records[0].method if records else "none",
        episodes=len(records),
        measured=len(measured),
        harness_failures=len(failures),
        unscored=len(unscored),
        method_failures=sum(1 for r in records if r.method_error is not None),
        mean_reward=(sum(rewards) / len(rewards)) if rewards else None,
        reward_min=min(rewards) if rewards else None,
        reward_max=max(rewards) if rewards else None,
        wall_minutes=sum(r.wall_seconds for r in records) / 60.0,
        cost_usd=(
            sum(r.agent_cost_usd for r in records if r.agent_cost_usd is not None)
            if any(r.agent_cost_usd is not None for r in records)
            else None
        ),
        tokens=(
            sum(r.agent_tokens for r in records if r.agent_tokens is not None)
            if any(r.agent_tokens is not None for r in records)
            else None
        ),
        always_failed=tuple(sorted({r.case_id for r in measured if r.reward == 0.0})),
    )


__all__ = [
    "SCORE_RETRY_DELAY_SECONDS",
    "SYSTEMIC_FAILURE_STREAK",
    "ArmSummary",
    "BenchmarkSlot",
    "EpisodeRecord",
    "HostFactory",
    "HostTurn",
    "MethodContribution",
    "channel_subsets",
    "completed_case_ids",
    "failure_fingerprint",
    "no_memory_arm",
    "pending_cases",
    "run_arm",
    "run_case",
    "summarize",
]
