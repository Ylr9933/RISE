"""The Recuris reader refuses exactly what Recuris' own validator refuses.

Each refusal below mirrors a check in `tools/avgk.py` (missing/duplicate trials,
missing rewards, task-set and simulation-count reconciliation) or the fingerprint rule
in `metaagent/gates.py` (a mechanism that never fired cannot claim an improvement).
The reader is deliberately no more lenient than the method's own scorer.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rsimem.memory_systems.recuris import (
    RecurisArtifactError,
    RecurisEpisode,
    RecurisFingerprintMissing,
    RecurisRun,
    RecurisRunIncomplete,
    read_fingerprint,
    read_run,
)


def _sim(
    task_id: str,
    trial: int,
    reward: float | None,
    *,
    seed: int | None = 0,
    reason: str | None = "task_complete",
    messages: list | None = None,
) -> dict:
    record: dict = {
        "task_id": task_id,
        "trial": trial,
        "seed": seed,
        "termination_reason": reason,
        "messages": messages if messages is not None else [{"role": "user"}] * 3,
    }
    if reward is not None:
        record["reward_info"] = {"reward": reward}
    return record


def _write(tmp_path: Path, simulations: list, *, num_trials: int | None = 2) -> Path:
    info = {} if num_trials is None else {"num_trials": num_trials}
    path = tmp_path / "results.json"
    path.write_text(
        json.dumps({"info": info, "simulations": simulations}), encoding="utf-8"
    )
    return path


def _complete(tmp_path: Path, **kwargs) -> Path:
    simulations = [
        _sim("t1", 0, 1.0),
        _sim("t1", 1, 0.0, reason="max_turns"),
        _sim("t2", 0, 0.0),
        _sim("t2", 1, 1.0),
    ]
    return _write(tmp_path, simulations, **kwargs)


# -- a complete run ------------------------------------------------------------


def test_a_complete_matrix_reads_into_episodes_and_totals(tmp_path: Path) -> None:
    run = read_run(_complete(tmp_path))
    assert run.required_trials == 2
    assert run.task_ids == ("t1", "t2")
    assert run.episode_count == 4
    assert run.pass_rate() == pytest.approx(0.5)
    assert run.reward_mean() == pytest.approx(0.5)
    first = run.trials_for("t1")[0]
    assert first.passed is True
    assert first.message_count == 3
    assert run.trials_for("t1")[1].termination_reason == "max_turns"


def test_a_directory_is_accepted_and_resolves_results_json(tmp_path: Path) -> None:
    _complete(tmp_path)
    assert read_run(tmp_path).episode_count == 4


def test_required_trials_defaults_to_the_runs_own_declaration(tmp_path: Path) -> None:
    assert read_run(_complete(tmp_path, num_trials=2)).required_trials == 2


def test_a_disagreeing_trial_declaration_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecurisRunIncomplete, match="declare num_trials"):
        read_run(_complete(tmp_path), required_trials=3)


def test_a_run_with_no_trial_declaration_needs_the_caller_to_supply_one(
    tmp_path: Path,
) -> None:
    path = _complete(tmp_path, num_trials=None)
    with pytest.raises(RecurisArtifactError, match="num_trials"):
        read_run(path)
    assert read_run(path, required_trials=2).episode_count == 4


# -- refusal 1: an incomplete matrix -------------------------------------------


def test_a_missing_trial_is_refused_with_the_missing_index(tmp_path: Path) -> None:
    simulations = [_sim("t1", 0, 1.0), _sim("t1", 1, 0.0), _sim("t2", 0, 1.0)]
    with pytest.raises(RecurisRunIncomplete) as excinfo:
        read_run(_write(tmp_path, simulations))
    assert "incomplete trial matrix" in str(excinfo.value)
    assert "missing=[1]" in str(excinfo.value)


def test_a_duplicate_trial_is_refused(tmp_path: Path) -> None:
    simulations = [
        _sim("t1", 0, 1.0),
        _sim("t1", 0, 1.0),
        _sim("t1", 1, 0.0),
        _sim("t2", 0, 0.0),
        _sim("t2", 1, 0.0),
    ]
    with pytest.raises(RecurisRunIncomplete, match="duplicate trial"):
        read_run(_write(tmp_path, simulations))


def test_an_out_of_range_trial_is_refused(tmp_path: Path) -> None:
    simulations = [_sim("t1", 0, 1.0), _sim("t1", 2, 0.0)]
    with pytest.raises(RecurisRunIncomplete, match="out-of-range trial"):
        read_run(_write(tmp_path, simulations))


def test_a_non_integer_trial_is_refused(tmp_path: Path) -> None:
    simulations = [_sim("t1", 0, 1.0), _sim("t1", True, 0.0)]  # bool is not an int here
    with pytest.raises(RecurisArtifactError, match="invalid trial"):
        read_run(_write(tmp_path, simulations))


def test_a_missing_reward_is_refused(tmp_path: Path) -> None:
    """`avgk` fails closed on missing rewards so partial runs cannot look like baselines."""

    simulations = [_sim("t1", 0, None), _sim("t1", 1, 0.0)]
    with pytest.raises(RecurisRunIncomplete, match="no numeric reward"):
        read_run(_write(tmp_path, simulations))


@pytest.mark.parametrize("reward", [float("nan"), float("inf")])
def test_a_non_finite_reward_is_refused(tmp_path: Path, reward: float) -> None:
    simulations = [_sim("t1", 0, reward), _sim("t1", 1, 0.0)]
    with pytest.raises(RecurisArtifactError, match="finite"):
        read_run(_write(tmp_path, simulations))


def test_a_task_missing_from_the_declaration_is_refused(tmp_path: Path) -> None:
    path = _complete(tmp_path)
    with pytest.raises(RecurisRunIncomplete) as excinfo:
        read_run(path, expected_task_ids=("t1", "t2", "t3"))
    assert "missing=['t3']" in str(excinfo.value)


def test_an_undeclared_task_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecurisRunIncomplete, match="extra="):
        read_run(_complete(tmp_path), expected_task_ids=("t1",))


def test_a_complete_matrix_always_has_exactly_tasks_times_trials_episodes(
    tmp_path: Path,
) -> None:
    """The episode count is implied by the per-task matrices, not checked separately.

    Each simulation carries a task identity and a trial, and every task must hold
    exactly ``range(required_trials)``, so the total cannot disagree.  This pins the
    invariant that makes a separate count check unnecessary.
    """

    run = read_run(_complete(tmp_path))
    assert run.episode_count == len(run.task_ids) * run.required_trials
    for task_id in run.task_ids:
        assert [item.trial for item in run.trials_for(task_id)] == [0, 1]


def test_an_empty_run_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecurisRunIncomplete, match="no simulations"):
        read_run(_write(tmp_path, []))


def test_a_missing_or_malformed_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecurisArtifactError, match="does not exist"):
        read_run(tmp_path / "absent.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(RecurisArtifactError, match="cannot read"):
        read_run(bad)
    listing = tmp_path / "list.json"
    listing.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(RecurisArtifactError, match="JSON object"):
        read_run(listing)


# -- refusal 2: a silent mechanism ---------------------------------------------


def test_a_fingerprint_is_aggregated_the_way_recuris_aggregates_it(tmp_path: Path) -> None:
    path = tmp_path / "fp.jsonl"
    path.write_text(
        '{"sim_tag": "a", "counters": {"gate_fire": 2, "truth_bounce": 1}}\n'
        "\n"
        '{"sim_tag": "b", "counters": {"gate_fire": 3}}\n',
        encoding="utf-8",
    )
    counters, sims = read_fingerprint(path)
    assert dict(counters) == {"gate_fire": 5, "truth_bounce": 1}
    assert sims == 2


def test_attribution_is_refused_when_the_carrier_never_fired(tmp_path: Path) -> None:
    """A score that moved with no mechanism activity is variance, not effect."""

    path = _complete(tmp_path)
    fingerprint = tmp_path / "fp.jsonl"
    fingerprint.write_text('{"counters": {"gate_fire": 0}}\n', encoding="utf-8")
    run = read_run(path, fingerprint_path=fingerprint)
    assert run.has_fingerprint_activity is False
    with pytest.raises(RecurisFingerprintMissing) as excinfo:
        run.attribution_evidence({"gate_fire"})
    assert excinfo.value.carriers == ("gate_fire",)


def test_attribution_returns_the_prescribed_carrier_counts(tmp_path: Path) -> None:
    fingerprint = tmp_path / "fp.jsonl"
    fingerprint.write_text(
        '{"counters": {"gate_fire": 4, "truth_bounce": 2}}\n', encoding="utf-8"
    )
    run = read_run(_complete(tmp_path), fingerprint_path=fingerprint)
    assert dict(run.attribution_evidence({"gate_fire"})) == {"gate_fire": 4}
    assert run.attribution_evidence({"gate_fire", "truth_bounce"})["truth_bounce"] == 2


def test_an_absent_carrier_counts_as_zero_and_is_refused(tmp_path: Path) -> None:
    fingerprint = tmp_path / "fp.jsonl"
    fingerprint.write_text('{"counters": {"gate_fire": 1}}\n', encoding="utf-8")
    run = read_run(_complete(tmp_path), fingerprint_path=fingerprint)
    with pytest.raises(RecurisFingerprintMissing):
        run.attribution_evidence({"never_implemented"})


def test_attribution_needs_a_carrier_to_look_for(tmp_path: Path) -> None:
    run = read_run(_complete(tmp_path))
    with pytest.raises(ValueError, match="at least one carrier"):
        run.attribution_evidence(())


def test_a_malformed_fingerprint_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecurisArtifactError, match="does not exist"):
        read_fingerprint(tmp_path / "absent.jsonl")
    bad = tmp_path / "fp.jsonl"
    bad.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(RecurisArtifactError, match="malformed fingerprint"):
        read_fingerprint(bad)
    non_integer = tmp_path / "fp2.jsonl"
    non_integer.write_text('{"counters": {"gate_fire": 1.5}}\n', encoding="utf-8")
    with pytest.raises(RecurisArtifactError, match="must be an integer"):
        read_fingerprint(non_integer)


def test_a_run_is_not_empty_by_default(tmp_path: Path) -> None:
    run = read_run(_complete(tmp_path))
    assert run.has_fingerprint_activity is False  # no fingerprint supplied at all


# -- the channel shape and content safety --------------------------------------


def test_the_terminal_outcome_payload_matches_the_existing_channel_shape(
    tmp_path: Path,
) -> None:
    payload = read_run(_complete(tmp_path)).terminal_outcome_payload()
    assert payload["terminal_outcome"]["graded_episode_count"] == 4
    assert payload["terminal_outcome"]["passed_count"] == 2
    assert payload["terminal_outcome"]["failed_count"] == 2
    assert payload["terminal_outcome"]["outcomes"][0] == {"task_id": "t1", "passed": True}
    assert set(payload["terminal_outcome"]["outcomes"][0]) == {"task_id", "passed"}


def test_the_payload_is_content_free_and_closed(tmp_path: Path) -> None:
    run = read_run(_complete(tmp_path))
    payload = run.to_payload()
    assert "messages" not in json.dumps(payload)
    assert set(payload) == {
        "schema_version", "record", "required_trials", "declared_task_ids",
        "task_ids", "episode_count", "episodes", "fingerprint", "fingerprint_sims",
        "totals",
    }
    assert RecurisRun.from_payload(payload).to_payload() == payload
    with pytest.raises(ValueError):
        RecurisRun.from_payload({**payload, "transcript": "leaked"})


def test_an_episode_refuses_a_foreign_payload_field() -> None:
    episode = RecurisEpisode(task_id="t", trial=0, reward=1.0, passed=True)
    with pytest.raises(ValueError):
        RecurisEpisode.from_payload({**episode.to_payload(), "memory_content": "leaked"})


def test_an_episode_refuses_a_non_boolean_verdict() -> None:
    with pytest.raises(TypeError):
        RecurisEpisode(task_id="t", trial=0, reward=1.0, passed=1)  # type: ignore[arg-type]


def test_totals_on_an_empty_run_are_none_rather_than_zero(tmp_path: Path) -> None:
    """Same rule as resource_telemetry: absence must not read as a measured zero."""

    run = RecurisRun(episodes=(), required_trials=2)
    payload = run.to_payload()
    assert payload["totals"]["reward_mean"] is None
    assert payload["totals"]["pass_rate"] is None
    assert payload["totals"]["passed_count"] == 0
    with pytest.raises(RecurisArtifactError):
        run.reward_mean()
    with pytest.raises(RecurisRunIncomplete):
        run.terminal_outcome_payload()
