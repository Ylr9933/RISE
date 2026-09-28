"""Calibration must distinguish a scored zero from a trial that never got a score.

The Harbor pilot showed job aggregates can put an errored trial under reward=0 as well as
under exception_stats. Calibration must use per-trial result files and treat any failed
attempt as unmeasured rather than silently lowering a baseline.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib


def _module():
    path = pathlib.Path("tools/calibrate.py")
    spec = importlib.util.spec_from_file_location("rise_calibrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _job(tmp_path, trials):
    job = tmp_path / "job"
    job.mkdir()
    for index, data in enumerate(trials):
        task_dir = job / f"task__trial{index}"
        task_dir.mkdir()
        (task_dir / "result.json").write_text(json.dumps(data))
    # Deliberately misleading aggregate: the errored attempt is in reward=0 too.
    (job / "result.json").write_text(json.dumps({
        "stats": {"evals": {"agent": {
            "reward_stats": {"reward": {"0.0": ["task__trial0", "task__trial1"]}},
            "exception_stats": {"EnvironmentStartTimeoutError": ["task__trial1"]},
        }}}
    }))
    return job


def test_a_scored_zero_is_a_trial_but_an_exception_is_unmeasured(tmp_path):
    module = _module()
    job = _job(tmp_path, [
        {"task_name": "task", "exception_info": None,
         "verifier_result": {"rewards": {"reward": 0.0}}},
        {"task_name": "task", "exception_info": {"exception_type": "EnvironmentStartTimeoutError"},
         "verifier_result": {"rewards": {"reward": None}}},
    ])
    outcomes = module.outcomes_by_task(job)
    successes, scored_trials, note = module.scored_attempts(job)
    assert (successes, scored_trials) == (0, 0)
    assert "unmeasured" in note
    assert outcomes["task"]["rewards"] == [0.0]
    assert outcomes["task"]["errors"] == ["EnvironmentStartTimeoutError"]


def test_per_trial_zero_stays_zero_and_per_trial_error_stays_error(tmp_path):
    module = _module()
    job = _job(tmp_path, [
        {"task_name": "zero", "exception_info": None,
         "verifier_result": {"rewards": {"reward": 0.0}}},
        {"task_name": "error", "exception_info": {"exception_type": "RuntimeError"},
         "verifier_result": {"rewards": {"reward": None}}},
        {"task_name": "pass", "exception_info": None,
         "verifier_result": {"rewards": {"reward": 1.0}}},
    ])
    outcomes = module.outcomes_by_task(job)
    assert outcomes["zero"]["rewards"] == [0.0]
    assert outcomes["zero"]["errors"] == []
    assert outcomes["error"]["rewards"] == []
    assert outcomes["error"]["errors"] == ["RuntimeError"]
    assert outcomes["pass"]["rewards"] == [1.0]
    summary = module.summary(outcomes)
    assert summary["n_scored"] == 2
    assert summary["n_errored"] == 1
    assert summary["mean_reward_of_scored"] == 0.5
    # Because one attempt errored, the task's calibration is unmeasured rather than a
    # partial denominator. A separate clean job is what can produce a scored 0/1 estimate.
    successes, scored_trials, note = module.scored_attempts(job)
    assert successes == 0 and scored_trials == 0 and "unmeasured" in note
