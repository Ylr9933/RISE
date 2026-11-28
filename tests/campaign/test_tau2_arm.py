"""The arm layer: three slots composed, and what a row must be able to answer.

This is the run layer, so these tests are about its own contract rather than about tau2 or
hermes: what a method may ask for, how a failed episode differs from a failed score, and
what an aggregation must refuse to call a result.  Fakes stand in for all three slots --
which is the point of the design, and the reason this file runs in milliseconds without
either tau2 or hermes installed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from rsimem.campaign import tau2_arm
from rsimem.campaign.tau2_arm import (
    BenchmarkSlot,
    EpisodeRecord,
    HostTurn,
    MethodContribution,
    no_memory_arm,
    run_arm,
    summarize,
)


@pytest.fixture(autouse=True)
def _no_retry_backoff(monkeypatch):
    """Prove the retry happened without spending its backoff."""

    monkeypatch.setattr(tau2_arm, "SCORE_RETRY_DELAY_SECONDS", 0.0)


# -- fakes standing in for the three slots ---------------------------------------------


@dataclass
class FakeTermination:
    value: str


@dataclass
class FakeResult:
    termination_reason: FakeTermination
    harness_error: str | None = None
    step_count: int = 3
    num_errors: int = 0
    messages: tuple = ("m",)

    def to_json(self) -> dict:
        """The episode as the run layer can re-read it.

        Not decoration: the ``canonical_events`` channel is a pure function of this payload, so
        a result that cannot render itself cannot produce the channel -- and the real
        ``EpisodeResult`` can, which is the shape a fake has to keep in step with.
        """

        return {
            "domain": "retail",
            "task_id": "t1",
            "termination_reason": self.termination_reason.value,
            "step_count": self.step_count,
            "num_errors": self.num_errors,
            "harness_error": self.harness_error,
            "messages": [
                {"role": "user", "content": "hello"},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {"id": "c1", "name": "get_order", "arguments": {}, "requestor": "assistant"}
                    ],
                },
                {"id": "c1", "role": "tool", "content": "ok", "requestor": "assistant", "error": False},
            ],
        }


@dataclass
class FakeCase:
    case_id: str
    environment: Any = None
    task: Any = None
    fails: bool = False
    scores: float = 1.0
    scoring_raises: bool = False


class FakeBenchmark:
    def __init__(self, cases: list[FakeCase]) -> None:
        self.cases = cases
        self.scored: list[str] = []

    def enumerate_cases(self, split):
        return tuple(self.cases)

    def materialize(self, case: FakeCase):
        return case

    def run(self, case, *, agent_turn, executed, max_steps, options=None):
        assert options is not None and "user_llm" in options, "run options must arrive"
        if case.fails:
            raise RuntimeError("the episode blew up before producing anything")
        agent_turn("hello", ())
        return FakeResult(termination_reason=FakeTermination("user_stop"))

    def score(self, result, case):
        self.scored.append(case.case_id)
        if case.scoring_raises:
            raise RuntimeError("judge unavailable")
        return type("Reward", (), {"reward": case.scores, "db_check": None})()


def fake_host(seen: list[dict]):
    def factory(environment, *, method: MethodContribution, state_dir: Path, case_id: str):
        seen.append({"method": method, "state_dir": state_dir, "case_id": case_id})
        return HostTurn(turn=lambda message, history: [{"role": "assistant", "content": "ok"}],
                        executed=[object()])

    return factory


def _run(cases, *, method=None, host_seen=None, learn=True, **kwargs):
    benchmark = FakeBenchmark(cases)
    records = run_arm(
        arm="test",
        benchmark=benchmark,
        cases=cases,
        host=fake_host(host_seen if host_seen is not None else []),
        method=method or no_memory_arm(),
        state_dir=Path(".scratch/does-not-matter"),
        split="train",
        strategy={"agent_model": "a", "user_model": "u", "judge_model": "j",
                  "updater_model": ""},
        max_steps=10,
        learn=learn,
        options={"user_llm": "openai/x"},
        **kwargs,
    )
    return benchmark, records


# -- what a method may ask for ---------------------------------------------------------


def test_no_memory_is_a_named_choice_not_an_absence() -> None:
    assert no_memory_arm().method_id == "none"
    assert no_memory_arm().toolsets == ()


def test_a_contribution_carries_tools_the_environment_and_a_wrapper() -> None:
    wrapped = MethodContribution(
        method_id="memq", toolsets=("memory",), environment={"HERMES_HOME": "/tmp/x"},
        wrap_turn=lambda turn: turn,
    )
    assert wrapped.toolsets == ("memory",)
    assert wrapped.environment == {"HERMES_HOME": "/tmp/x"}
    assert callable(wrapped.wrap_turn)


@pytest.mark.parametrize("kwargs, match", [
    ({"method_id": ""}, "non-empty string"),
    ({"method_id": "  "}, "non-empty string"),
    ({"method_id": 7}, "non-empty string"),
    ({"method_id": "m", "wrap_turn": "not callable"}, "must be callable"),
])
def test_a_malformed_contribution_is_refused(kwargs, match) -> None:
    with pytest.raises((TypeError, ValueError), match=match):
        MethodContribution(**kwargs)


def test_the_method_reaches_the_host_and_is_recorded() -> None:
    seen: list[dict] = []
    _, records = _run(
        [FakeCase("case.1")],
        method=MethodContribution(method_id="memq", toolsets=("memory",)),
        host_seen=seen,
    )
    assert seen[0]["method"].method_id == "memq"
    assert records[0].method == "memq"


# -- what a row must answer ------------------------------------------------------------


def test_a_row_carries_the_configuration_that_produced_it() -> None:
    """A number whose configuration lives in a shell history is not attributable."""

    _, records = _run([FakeCase("case.1")])
    row = records[0]
    assert (row.agent_model, row.user_model, row.judge_model) == ("a", "u", "j")
    assert row.arm == "test" and row.domain == "train"
    assert row.case_id == "case.1"
    assert row.measured is True


def test_a_failed_episode_and_a_failed_score_are_different_rows() -> None:
    """The distinction exists because the hardest retail episodes were lost with it absent:
    an episode that ran is real work, and a judge outage must not erase it."""

    _, records = _run([FakeCase("case.bad", fails=True), FakeCase("case.unjudged", scoring_raises=True)])
    broke, unjudged = records
    assert broke.harness_error and "blew up" in broke.harness_error
    assert broke.score_error is None and broke.measured is False
    assert unjudged.harness_error is None
    assert unjudged.score_error and "judge unavailable" in unjudged.score_error
    # the episode's own figures survive the scoring failure
    assert unjudged.step_count == 3 and unjudged.tool_calls == 1
    assert unjudged.measured is False


def test_a_case_that_raises_never_stops_the_arm() -> None:
    _, records = _run([FakeCase("a", fails=True), FakeCase("b")])
    assert len(records) == 2
    assert records[1].measured is True


# -- what an aggregation must refuse to call a result ----------------------------------


def test_the_summary_keeps_failures_out_of_the_mean() -> None:
    _, records = _run([
        FakeCase("passes", scores=1.0),
        FakeCase("fails", scores=0.0),
        FakeCase("broke", fails=True),
        FakeCase("unjudged", scoring_raises=True),
    ])
    summary = summarize("test", records)
    assert summary.episodes == 4
    assert summary.measured == 2
    assert summary.harness_failures == 1
    assert summary.unscored == 1
    assert summary.mean_reward == pytest.approx(0.5)
    assert summary.always_failed == ("fails",)


def test_a_case_every_episode_fails_is_named_rather_than_averaged_away() -> None:
    """A constant is not a reading: left in, it lowers every arm's mean equally."""

    _, records = _run([FakeCase("impossible", scores=0.0), FakeCase("ok", scores=1.0)])
    assert summarize("test", records).always_failed == ("impossible",)


def test_an_arm_with_nothing_measured_reports_no_number() -> None:
    _, records = _run([FakeCase("broke", fails=True)])
    summary = summarize("test", records)
    assert summary.mean_reward is None and summary.reward_min is None
    assert summary.harness_failures == 1


# -- a broken apparatus must stop the run, not consume it -------------------------------


def test_a_repeating_failure_before_any_tool_call_stops_the_arm() -> None:
    """Thirty copies of one error cost an hour and say the same thing as three."""

    cases = [FakeCase(f"c{i}", fails=True) for i in range(10)]
    _, records = _run(cases)
    assert len(records) == tau2_arm.SYSTEMIC_FAILURE_STREAK
    assert all(r.harness_error for r in records)


def test_a_recurring_failure_after_real_work_does_not_stop_the_arm() -> None:
    """An episode that got as far as calling a tool was a run, not a broken apparatus."""

    class WorkingThenFailing(FakeBenchmark):
        def run(self, case, *, agent_turn, executed, max_steps, options=None):
            agent_turn("hello", ())
            if case.fails:
                return FakeResult(
                    termination_reason=FakeTermination("agent_error"),
                    harness_error="HTTP 429 from the provider",
                )
            return FakeResult(termination_reason=FakeTermination("user_stop"))

    benchmark = WorkingThenFailing([FakeCase(f"c{i}", fails=True) for i in range(6)])
    records = run_arm(
        arm="t", benchmark=benchmark, cases=benchmark.cases, host=fake_host([]),
        method=no_memory_arm(), state_dir=Path(".scratch/x"), split="train",
        strategy={}, max_steps=5, options={"user_llm": "x"},
    )
    assert len(records) == 6  # the streak that would have stopped it: different reason


def test_different_failures_do_not_accumulate_into_a_streak(monkeypatch) -> None:
    """Only the *same* failure three times is systemic; three unrelated ones are not."""

    messages = iter(["boom one", "boom two", "boom three", "boom four"])

    class VariedFailures(FakeBenchmark):
        def run(self, case, *, agent_turn, executed, max_steps, options=None):
            raise RuntimeError(next(messages))

    cases = [FakeCase(f"c{i}") for i in range(4)]
    records = run_arm(
        arm="t", benchmark=VariedFailures(cases), cases=cases, host=fake_host([]),
        method=no_memory_arm(), state_dir=Path(".scratch/x"), split="train",
        strategy={}, max_steps=5, options={"user_llm": "x"},
    )
    assert len(records) == 4


def test_the_fingerprint_ignores_what_a_provider_changes_between_calls() -> None:
    first = "ServiceUnavailableError: no channel (request id: 202609170841056258325690PFeme3kY)"
    second = "ServiceUnavailableError: no channel (request id: 202609170904366934457350PFeme3kwFx)"
    assert tau2_arm.failure_fingerprint(first) == tau2_arm.failure_fingerprint(second)


# -- frozen phases: use the artifact, do not change it ----------------------------------


class _RecordingMethod:
    def __init__(self) -> None:
        self.observed: list[str] = []

    def contribution(self) -> MethodContribution:
        def observe(record) -> None:
            self.observed.append(record.case_id)

        return MethodContribution(method_id="m", observe=observe)


def test_a_frozen_run_does_not_let_the_method_update() -> None:
    """A held-out phase that kept updating would measure the artifact it is changing."""

    recorder = _RecordingMethod()
    _, records = _run([FakeCase("case.1")], method=recorder.contribution(), learn=False)
    assert recorder.observed == []
    assert records[0].learning is False


def test_a_learning_run_does_update() -> None:
    recorder = _RecordingMethod()
    _, records = _run([FakeCase("case.1")], method=recorder.contribution(), learn=True)
    assert recorder.observed == ["case.1"]
    assert records[0].learning is True


def test_the_run_layer_renders_the_event_channel_for_whoever_declares_it() -> None:
    """The channel is produced once, by the run, and carried on the record.

    Produced by the run layer rather than by the method on purpose: two arms declaring the same
    channel must receive the same stream, or a contrast between them measures their renderings
    instead of the information.  An unmeasured episode gets one too -- the apparatus describes
    the episode it has, and refusing to render it would leave the reading unexplained.
    """

    _, records = _run([FakeCase("case.1")], method=no_memory_arm(), learn=False)
    events = records[0].canonical_events
    assert events == (
        "start domain=retail task=t1",
        'user.say text="hello"',
        'agent.call tool=get_order args={}',
        'tool.result tool=get_order by=assistant ok=true chars=2 text="ok"',
        "end termination=user_stop steps=3 errors=0",
    )
    assert "canonical_events" in records[0].to_json()


def test_an_unmeasured_episode_is_never_fed_back_even_while_learning() -> None:
    """Otherwise the method writes lessons from the apparatus rather than from the task."""

    recorder = _RecordingMethod()
    _, records = _run([FakeCase("broke", fails=True)], method=recorder.contribution())
    assert recorder.observed == []


def test_every_row_says_which_phase_it_belongs_to() -> None:
    """Without it, a train and a held-out file cannot be told apart afterwards."""

    _, train = _run([FakeCase("case.1")], learn=True)
    _, held_out = _run([FakeCase("case.1")], learn=False)
    assert train[0].learning is True and held_out[0].learning is False
    assert train[0].to_json()["learning"] is True


def test_a_failing_updater_is_recorded_without_losing_the_reading() -> None:
    """An arm whose updater never worked is not the condition it claims to be -- but the
    episode it failed to learn from is still a measurement."""

    def explode(record) -> None:
        raise RuntimeError("the updater returned no readable content")

    _, records = _run(
        [FakeCase("case.1")], method=MethodContribution(method_id="m", observe=explode)
    )
    row = records[0]
    assert row.reward == 1.0 and row.measured is True
    assert row.method_error and "no readable content" in row.method_error
    assert summarize("test", records).method_failures == 1


def test_a_healthy_arm_reports_no_method_failures() -> None:
    recorder = _RecordingMethod()
    _, records = _run([FakeCase("case.1")], method=recorder.contribution())
    assert records[0].method_error is None
    assert summarize("test", records).method_failures == 0


# -- what an episode cost ---------------------------------------------------------------


def _host_with_usage(entries):
    def factory(environment, *, method, state_dir, case_id):
        return HostTurn(
            turn=lambda message, history: [{"role": "assistant", "content": "ok"}],
            executed=[object()],
            usage=list(entries),
        )

    return factory


def test_a_host_that_reports_usage_has_it_summed_into_the_row() -> None:
    """A campaign that cannot cost an episode cannot plan one."""

    benchmark = FakeBenchmark([FakeCase("case.1")])
    records = run_arm(
        arm="t", benchmark=benchmark, cases=benchmark.cases,
        host=_host_with_usage([
            {"total_tokens": 1200, "estimated_cost_usd": 0.002, "api_calls": 2},
            {"total_tokens": 800, "estimated_cost_usd": 0.001, "api_calls": 1},
        ]),
        method=no_memory_arm(), state_dir=Path(".scratch/x"), split="train",
        strategy={}, max_steps=5, options={"user_llm": "x"},
    )
    row = records[0]
    assert row.agent_tokens == 2000
    assert row.agent_cost_usd == pytest.approx(0.003)
    assert row.api_calls == 3
    assert summarize("t", records).tokens == 2000


def test_a_host_that_reports_nothing_says_none_rather_than_zero() -> None:
    """"Cost nothing" and "was not accounted for" are different claims."""

    benchmark = FakeBenchmark([FakeCase("case.1")])
    records = run_arm(
        arm="t", benchmark=benchmark, cases=benchmark.cases,
        host=_host_with_usage([]), method=no_memory_arm(),
        state_dir=Path(".scratch/x"), split="train", strategy={}, max_steps=5,
        options={"user_llm": "x"},
    )
    assert records[0].agent_tokens is None
    assert summarize("t", records).tokens is None


# -- an ablation derives its arms, so the only difference is the channel -----------------


def test_add_one_varies_exactly_one_channel_from_the_base() -> None:
    subsets = tau2_arm.channel_subsets(
        base=["terminal_outcome", "trajectory"],
        vary=["update_process_memory", "provenance_joins"],
        mode="add-one",
    )
    assert subsets[0] == frozenset({"terminal_outcome", "trajectory"})
    assert subsets[1] == frozenset({"terminal_outcome", "trajectory", "update_process_memory"})
    assert subsets[2] == frozenset({"terminal_outcome", "trajectory", "provenance_joins"})
    for subset in subsets[1:]:
        assert len(subset ^ subsets[0]) == 1


def test_leave_one_out_removes_exactly_one_channel() -> None:
    subsets = tau2_arm.channel_subsets(
        base=["terminal_outcome", "trajectory", "update_process_memory"],
        vary=["trajectory", "update_process_memory"],
        mode="leave-one-out",
    )
    assert subsets[0] == frozenset(
        {"terminal_outcome", "trajectory", "update_process_memory"}
    )
    assert subsets[1] == frozenset({"terminal_outcome", "update_process_memory"})
    assert subsets[2] == frozenset({"terminal_outcome", "trajectory"})


def test_an_ablation_that_would_differ_in_more_than_the_channel_is_refused() -> None:
    """This is the mistake it exists to prevent: two arms differing in two things."""

    with pytest.raises(ValueError, match="does not already declare"):
        tau2_arm.channel_subsets(
            base=["terminal_outcome", "trajectory"], vary=["trajectory"], mode="add-one"
        )
    with pytest.raises(ValueError, match="must vary channels the base declares"):
        tau2_arm.channel_subsets(
            base=["terminal_outcome"], vary=["provenance_joins"], mode="leave-one-out"
        )


@pytest.mark.parametrize("kwargs, match", [
    ({"base": [], "vary": ["x"]}, "needs a base"),
    ({"base": ["a"], "vary": []}, "at least one channel"),
    ({"base": ["a"], "vary": ["b", "b"]}, "must be unique"),
    ({"base": ["a"], "vary": ["b"], "mode": "sideways"}, "unknown ablation mode"),
])
def test_a_malformed_ablation_is_refused(kwargs, match) -> None:
    with pytest.raises(ValueError, match=match):
        tau2_arm.channel_subsets(**kwargs)


# -- picking a run back up ---------------------------------------------------------------


def test_only_the_cases_not_already_recorded_are_run_again(tmp_path: Path) -> None:
    """A retail arm is hours of wall-clock; starting over because case 27 failed is waste."""

    results = tmp_path / "arm.jsonl"
    results.write_text(
        json.dumps({"case_id": "case.1", "reward": 1.0}) + "\n"
        + json.dumps({"case_id": "case.2", "reward": None}) + "\n",
        encoding="utf-8",
    )
    done = tau2_arm.completed_case_ids(results)
    # a failed case is a result too: re-running it would spend an episode to learn the same
    assert done == frozenset({"case.1", "case.2"})
    pending = tau2_arm.pending_cases([FakeCase("case.1"), FakeCase("case.2"), FakeCase("case.3")], done)
    assert [case.case_id for case in pending] == ["case.3"]


def test_a_missing_or_unreadable_results_file_means_start_from_the_beginning(tmp_path: Path) -> None:
    """Refusing to start is worse than repeating one episode."""

    assert tau2_arm.completed_case_ids(tmp_path / "absent.jsonl") == frozenset()
    broken = tmp_path / "broken.jsonl"
    broken.write_text("{not json}\n", encoding="utf-8")
    assert tau2_arm.completed_case_ids(broken) == frozenset()


def test_nothing_to_do_when_every_case_is_already_recorded() -> None:
    cases = [FakeCase("case.1")]
    assert tau2_arm.pending_cases(cases, ["case.1"]) == ()


# -- an episode survives the process that produced it ------------------------------------


class _StoringBenchmark(FakeBenchmark):
    """Records the order of saving and scoring, which is the whole point."""

    def __init__(self, cases, *, scoring_raises: bool = False) -> None:
        super().__init__(cases)
        self.events: list[str] = []
        self._scoring_raises = scoring_raises

    def save_episode(self, result, path) -> None:
        self.events.append("save")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("{}", encoding="utf-8")

    def score(self, result, case):
        self.events.append("score")
        if self._scoring_raises:
            raise RuntimeError("judge unavailable")
        return super().score(result, case)


def _run_with_trajectories(tmp_path, benchmark, *, learn=False):
    return run_arm(
        arm="t", benchmark=benchmark, cases=benchmark.cases, host=fake_host([]),
        method=no_memory_arm(), state_dir=tmp_path, split="train", strategy={},
        max_steps=5, learn=learn, options={"user_llm": "x"},
        trajectory_dir=tmp_path / "trajectories",
    )


def test_the_episode_is_stored_before_it_is_scored(tmp_path: Path) -> None:
    """Storing afterwards would recover nothing when scoring is what broke."""

    benchmark = _StoringBenchmark([FakeCase("case.1")])
    _run_with_trajectories(tmp_path, benchmark)
    assert benchmark.events == ["save", "score"]
    stored = list((tmp_path / "trajectories").glob("*.json"))
    assert len(stored) == 1 and stored[0].stem == "case.1"


def test_a_scoring_failure_leaves_a_recoverable_episode(tmp_path: Path) -> None:
    """The gap this closes: a judge outage used to cost the episode's score permanently,
    because the trajectory never existed outside the process."""

    benchmark = _StoringBenchmark([FakeCase("case.1")], scoring_raises=True)
    records = _run_with_trajectories(tmp_path, benchmark)
    assert records[0].score_error is not None
    assert (tmp_path / "trajectories" / "case.1.json").is_file()


def test_a_storing_failure_does_not_destroy_the_reading(tmp_path: Path) -> None:
    """Bookkeeping must never be able to take a measured episode down with it."""

    class CannotStore(_StoringBenchmark):
        def save_episode(self, result, path) -> None:
            raise OSError("disk full")

    benchmark = CannotStore([FakeCase("case.1")])
    records = _run_with_trajectories(tmp_path, benchmark)
    assert records[0].reward == 1.0 and records[0].measured is True


def test_nothing_is_stored_unless_it_was_asked_for(tmp_path: Path) -> None:
    benchmark = _StoringBenchmark([FakeCase("case.1")])
    run_arm(
        arm="t", benchmark=benchmark, cases=benchmark.cases, host=fake_host([]),
        method=no_memory_arm(), state_dir=tmp_path, split="train", strategy={},
        max_steps=5, options={"user_llm": "x"},
    )
    assert benchmark.events == ["score"] and not (tmp_path / "trajectories").exists()
