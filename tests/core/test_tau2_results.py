"""The tau2 reader: numbers in, prose never, and an incomplete matrix refused.

A tau2 `results.json` mixes the score with the benchmark's own content -- task scenarios,
trajectories, assertion prose -- so the content-safety tests here matter as much as the
scoring ones.  The refusals mirror what our PAST and Recuris readers already do: a run
that is not a complete trial matrix is starved, not averaged.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rsimem.benchmarks.tau2 import (
    Tau2ArtifactError,
    Tau2Episode,
    Tau2Run,
    Tau2RunIncomplete,
    read_results,
)

_TASK_PROSE = "The customer wants to exchange the blue jacket from order W1234567."
_TRAJECTORY_PROSE = "assistant: I will look up order W1234567 for you right away."
_ASSERTION_PROSE = "The agent must confirm the order id before promising an exchange."
_JUSTIFICATION_PROSE = "The agent did confirm the order id, so this assertion is met."


def _check(met: bool, reward: float = 1.0) -> dict:
    return {"met": met, "reward": reward}


def _sim(
    task_id: str,
    trial: int,
    reward: float | None = 1.0,
    *,
    seed: int | None = 7,
    reason: str | None = "user_stop",
    db_match: bool | None = True,
    messages: list | None = None,
    env: list | None = None,
    nl: list | None = None,
) -> dict:
    reward_info: dict = {}
    if reward is not None:
        reward_info["reward"] = reward
    if db_match is not None:
        reward_info["db_check"] = {"db_match": db_match, "db_reward": 1.0 if db_match else 0.0}
    reward_info["env_assertions"] = env if env is not None else [_check(True)]
    reward_info["nl_assertions"] = nl if nl is not None else [
        {"nl_assertion": _ASSERTION_PROSE, "met": True, "justification": _JUSTIFICATION_PROSE}
    ]
    return {
        "id": f"sim-{task_id}-{trial}",
        "task_id": task_id,
        "trial": trial,
        "seed": seed,
        "termination_reason": reason,
        "duration": 12.5,
        "reward_info": reward_info,
        "messages": messages
        if messages is not None
        else [
            {"role": "user", "content": _TASK_PROSE},
            {"role": "assistant", "content": _TRAJECTORY_PROSE},
        ],
    }


def _write(tmp_path: Path, simulations: list, *, num_trials: int | None = 2) -> Path:
    info: dict = {} if num_trials is None else {"num_trials": num_trials, "git_commit": "a" * 40}
    data = {
        "timestamp": "2026-09-17T09:15:22",
        "info": info,
        "tasks": [{"id": "0", "user_scenario": {"instructions": {"reason_for_call": _TASK_PROSE}}}],
        "simulations": simulations,
    }
    path = tmp_path / "results.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _complete(tmp_path: Path, **kwargs) -> Path:
    return _write(
        tmp_path,
        [_sim("0", 0), _sim("0", 1, 0.0), _sim("1", 0, 0.0, reason="max_steps"), _sim("1", 1)],
        **kwargs,
    )


# -- a complete run ------------------------------------------------------------


def test_a_complete_matrix_reads_into_episodes_and_totals(tmp_path: Path) -> None:
    run = read_results(_complete(tmp_path))
    assert run.required_trials == 2
    assert run.task_ids == ("0", "1")
    assert run.episode_count == 4
    assert run.pass_rate() == pytest.approx(0.5)
    assert run.reward_mean() == pytest.approx(0.5)
    first = run.trials_for("0")[0]
    assert first.passed is True and first.seed == 7 and first.message_count == 2
    assert run.trials_for("1")[0].termination_reason == "max_steps"


def test_a_directory_resolves_its_results_json(tmp_path: Path) -> None:
    _complete(tmp_path)
    assert read_results(tmp_path).episode_count == 4


def test_required_trials_defaults_to_the_runs_own_declaration(tmp_path: Path) -> None:
    assert read_results(_complete(tmp_path, num_trials=2)).required_trials == 2
    with pytest.raises(Tau2RunIncomplete, match="declare num_trials"):
        read_results(_complete(tmp_path), required_trials=3)
    path = _complete(tmp_path, num_trials=None)
    with pytest.raises(Tau2ArtifactError, match="num_trials"):
        read_results(path)
    assert read_results(path, required_trials=2).episode_count == 4


def test_the_threshold_decides_the_pass_bit(tmp_path: Path) -> None:
    path = _write(tmp_path, [_sim("0", 0, 0.4), _sim("0", 1, 0.9)], num_trials=2)
    assert read_results(path, pass_threshold=0.5).pass_rate() == pytest.approx(0.5)
    assert read_results(path).pass_rate() == 0.0  # tau2's scale is 0..1


# -- the refusals --------------------------------------------------------------


def test_a_missing_trial_is_refused_with_the_missing_index(tmp_path: Path) -> None:
    path = _write(tmp_path, [_sim("0", 0), _sim("1", 0)])
    with pytest.raises(Tau2RunIncomplete) as excinfo:
        read_results(path, required_trials=2)
    assert "incomplete trial matrix" in str(excinfo.value)
    assert "missing=[1]" in str(excinfo.value)


def test_a_duplicate_trial_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Tau2RunIncomplete, match="duplicate trial"):
        read_results(_write(tmp_path, [_sim("0", 0), _sim("0", 0)], num_trials=1), required_trials=1)


def test_an_out_of_range_trial_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Tau2RunIncomplete, match="out-of-range trial"):
        read_results(_write(tmp_path, [_sim("0", 2)], num_trials=1), required_trials=1)


def test_a_non_integer_trial_is_refused(tmp_path: Path) -> None:
    simulation = _sim("0", 0)
    simulation["trial"] = True
    with pytest.raises(Tau2ArtifactError, match="invalid trial"):
        read_results(_write(tmp_path, [simulation], num_trials=1), required_trials=1)


def test_a_missing_reward_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Tau2RunIncomplete, match="no numeric reward"):
        read_results(_write(tmp_path, [_sim("0", 0, None)], num_trials=1), required_trials=1)


@pytest.mark.parametrize("reward", [float("nan"), float("inf")])
def test_a_non_finite_reward_is_refused(tmp_path: Path, reward: float) -> None:
    with pytest.raises(Tau2ArtifactError, match="finite"):
        read_results(_write(tmp_path, [_sim("0", 0, reward)], num_trials=1), required_trials=1)


def test_task_set_reconciliation(tmp_path: Path) -> None:
    path = _complete(tmp_path)
    with pytest.raises(Tau2RunIncomplete, match="missing="):
        read_results(path, expected_task_ids=("0", "1", "2"))
    with pytest.raises(Tau2RunIncomplete, match="extra="):
        read_results(path, expected_task_ids=("0",))


def test_an_empty_or_malformed_run_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Tau2RunIncomplete, match="no simulations"):
        read_results(_write(tmp_path, [], num_trials=1), required_trials=1)
    with pytest.raises(Tau2ArtifactError, match="does not exist"):
        read_results(tmp_path / "absent.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(Tau2ArtifactError, match="cannot read"):
        read_results(bad)
    listing = tmp_path / "list.json"
    listing.write_text("[1]", encoding="utf-8")
    with pytest.raises(Tau2ArtifactError, match="JSON object"):
        read_results(listing)


def test_a_simulation_without_a_task_identity_is_refused(tmp_path: Path) -> None:
    simulation = _sim("0", 0)
    del simulation["task_id"]
    with pytest.raises(Tau2ArtifactError, match="no task_id"):
        read_results(_write(tmp_path, [simulation], num_trials=1), required_trials=1)


# -- content safety: the point of the whitelist --------------------------------


def test_no_task_trajectory_or_assertion_prose_reaches_the_payload(tmp_path: Path) -> None:
    run = read_results(_complete(tmp_path))
    serialized = json.dumps(run.to_payload(), ensure_ascii=False)
    for prose in (_TASK_PROSE, _TRAJECTORY_PROSE, _ASSERTION_PROSE, _JUSTIFICATION_PROSE):
        assert prose not in serialized, prose
    # Nor in the feedback channel's payload.
    assert _TASK_PROSE not in json.dumps(run.terminal_outcome_payload(), ensure_ascii=False)
    assert _TRAJECTORY_PROSE not in json.dumps(run.terminal_outcome_payload(), ensure_ascii=False)


def test_only_identifiers_and_counts_survive(tmp_path: Path) -> None:
    episode = read_results(_complete(tmp_path)).trials_for("0")[0]
    assert set(episode.to_payload()) == {
        "task_id", "trial", "seed", "reward", "passed", "termination_reason",
        "duration_seconds", "message_count", "db_check_passed", "db_reward",
        "env_assertions", "action_checks", "nl_assertions", "communicate_checks",
    }
    # A count of the messages is kept; the messages are not.
    assert episode.message_count == 2


def test_run_info_keeps_identifiers_and_drops_the_rest(tmp_path: Path) -> None:
    run = read_results(_complete(tmp_path))
    info = dict(run.run_info or {})
    assert info["num_trials"] == 2 and info["git_commit"] == "a" * 40
    assert "user_info" not in info and "tasks" not in info


# -- checks, breakdown and the channel shape -----------------------------------


def test_check_counts_and_the_db_check_are_read(tmp_path: Path) -> None:
    simulation = _sim(
        "0", 0, 0.0, db_match=False,
        env=[_check(True), _check(False), _check(False)],
        nl=[{"nl_assertion": _ASSERTION_PROSE, "met": False, "justification": _JUSTIFICATION_PROSE}],
    )
    episode = read_results(_write(tmp_path, [simulation], num_trials=1), required_trials=1).episodes[0]
    assert episode.db_check_passed is False and episode.db_reward == 0.0
    assert episode.env_assertions == (1, 3)
    assert episode.nl_assertions == (0, 1)


def test_the_failure_breakdown_counts_only_failures(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        [
            _sim("0", 0, 1.0),                       # passed: contributes nothing
            _sim("0", 1, 0.0, reason="max_steps", db_match=False, env=[_check(False)]),
            _sim("1", 0, 0.0, reason="max_steps"),
            _sim("1", 1, 0.0, reason="user_stop"),
        ],
    )
    breakdown = dict(read_results(path).failure_breakdown())
    assert breakdown["termination.max_steps"] == 2
    assert breakdown["termination.user_stop"] == 1
    assert breakdown["unmet.db_check"] == 1
    assert breakdown["unmet.env_assertions"] == 1
    assert "termination.user_stop" in breakdown and len(breakdown) >= 4


def test_the_terminal_outcome_payload_matches_the_channel_shape(tmp_path: Path) -> None:
    payload = read_results(_complete(tmp_path)).terminal_outcome_payload()
    assert payload["terminal_outcome"]["graded_episode_count"] == 4
    assert payload["terminal_outcome"]["passed_count"] == 2
    assert set(payload["terminal_outcome"]["outcomes"][0]) == {"task_id", "passed"}


def test_payload_round_trips_and_refuses_undeclared_fields(tmp_path: Path) -> None:
    run = read_results(_complete(tmp_path))
    payload = run.to_payload()
    assert Tau2Run.from_payload(payload).to_payload() == payload
    with pytest.raises(ValueError):
        Tau2Run.from_payload({**payload, "scenario": "leaked"})
    episode = run.episodes[0].to_payload()
    with pytest.raises(ValueError):
        Tau2Episode.from_payload({**episode, "messages": []})


def test_an_empty_run_reports_absent_totals_rather_than_zero(tmp_path: Path) -> None:
    run = Tau2Run(episodes=(), required_trials=1)
    payload = run.to_payload()
    assert payload["totals"]["reward_mean"] is None and payload["totals"]["pass_rate"] is None
    with pytest.raises(Tau2RunIncomplete):
        run.reward_mean()
    with pytest.raises(Tau2RunIncomplete):
        run.terminal_outcome_payload()


# -- against a real tau2 run, when one is on disk -------------------------------

_REAL = Path(
    ".scratch/w10/tau2-bench/data/simulations/rsimem_smoke_20260917_a/results.json"
)


@pytest.mark.skipif(not _REAL.is_file(), reason="no real tau2 run on disk to read")
def test_a_real_tau2_run_is_either_read_or_refused_and_never_leaks_content() -> None:
    """The honest contract against a file tau2 is still writing.

    Either the matrix is complete and we read it, or it is not and we refuse -- both are
    correct.  What must hold either way is that no task scenario or trajectory text
    appears in what we produce.
    """

    raw = json.loads(_REAL.read_text(encoding="utf-8"))
    prose: list[str] = []
    for task in raw.get("tasks") or []:
        scenario = ((task.get("user_scenario") or {}).get("instructions") or {})
        for value in scenario.values():
            if isinstance(value, str) and len(value) > 40:
                prose.append(value[:40])
    try:
        run = read_results(_REAL)
        serialized = json.dumps(run.to_payload(), ensure_ascii=False)
        assert run.episode_count >= 1
    except Tau2RunIncomplete as exc:
        serialized = str(exc)
        assert "trial matrix" in serialized or "no simulations" in serialized
    for fragment in prose:
        assert fragment not in serialized


def test_a_truncated_run_is_only_caught_by_the_declared_task_set(tmp_path: Path) -> None:
    """The concrete trap: a run interrupted part-way reads as complete on its own.

    tau2 was asked for two tasks and produced one.  Nothing inside the file says so --
    ``info`` carries no task list -- so the reader accepts it unless the caller supplies
    the declared set.  A formal row therefore *must* thread the declared task ids in,
    which is why ``expected_task_ids`` exists and why tau2's own scorer reconciles
    against the benchmark's task list.
    """

    truncated = _write(tmp_path, [_sim("0", 0)], num_trials=1)
    assert read_results(truncated).task_ids == ("0",)          # reads as complete
    with pytest.raises(Tau2RunIncomplete, match="missing="):
        read_results(truncated, expected_task_ids=("0", "1"))
