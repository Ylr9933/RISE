"""Pool depth as arithmetic, and the two things the first draft of this module got wrong.

The requirement is a fraction, and the fraction falls fast with pool size. Calibrating a big
pool is not free either -- the rollouts are pool times attempts, and for a thousand-task pool
that exceeds the whole experiment. Both facts have to be in one place, because a plan that
widens the pool without noticing the second has traded a sampling problem for a budget one.
"""
from __future__ import annotations

import pytest

from rise.probe.pool import (
    REQUIRED_PLACEABLE,
    Pool,
    Source,
    compositions,
    recommend,
    render,
    require_placeable,
)


def test_the_requirement_is_a_fraction_and_falls_with_pool_size():
    """56 per cent of an 89-task pool against 7 per cent of a 674-task one. This is the
    argument for a second source, and it is arithmetic rather than preference."""
    assert require_placeable(89) == pytest.approx(REQUIRED_PLACEABLE / 89)
    assert require_placeable(674) == pytest.approx(REQUIRED_PLACEABLE / 674)
    assert require_placeable(89) > 2 * require_placeable(200)
    assert require_placeable(10_000) < 0.01


def test_a_pool_smaller_than_the_requirement_is_refused():
    pool = Pool(sources=(Source("tiny", tasks=20),))
    assert any("cannot hold a split" in p for p in pool.problems())


def test_a_shallow_pool_is_refused_on_the_effective_band_ground():
    """A single 89-task benchmark needs 56 per cent of its tasks in a forty-point window,
    which is the assumption the effective-band finding says not to make."""
    pool = Pool(sources=(Source("tb2", tasks=89),))
    problems = pool.problems()
    assert any("must be placeable" in p for p in problems)
    assert any("cluster in it" in p for p in problems)


def test_domain_count_is_a_cost_and_not_a_problem():
    """The first draft filed it as a blocker, which made the module recommend a pool it had
    just called broken. It is also a bad proxy: baseline spread is what the headroom rung
    needs, and TB2's own tasks span 15 to 75 per cent across one suite."""
    single = Pool(sources=(Source("tb2", tasks=674),))
    assert single.domains == 1
    assert not any("domain" in p for p in single.problems())
    assert any("measured in the calibration pass" in c for c in single.costs())


def test_a_per_source_setup_charge_is_a_cost_and_not_a_problem():
    """A problem means the split cannot be drawn; a cost means a decision about whether the
    setup is worth it."""
    pool = Pool(sources=(Source("tb2", tasks=300),
                         Source("evo", tasks=367, ships_payloads=False, domains=5)))
    assert not pool.problems()
    assert any("fetched and containerised separately" in c for c in pool.costs())
    assert pool.needs_fetching == ("evo",)


def test_staging_saves_roughly_a_third_and_the_caller_supplies_the_survival():
    """Precision matters where the decision is close and nowhere else, so a cheap first pass
    discards what is obviously far outside and the second pass spends its attempts on the
    rest. The survival fraction is a property of the pool's difficulty spread and is measured
    rather than assumed -- hence a parameter."""
    pool = Pool(sources=(Source("a", tasks=400),))
    staged = pool.staged_calibration_rollouts(first_attempts=4, second_attempts=24,
                                             survival=0.45)
    assert staged["single_stage"] == 400 * 24
    assert staged["survivors"] == 180
    assert staged["staged_total"] == 400 * 4 + 180 * 24
    assert staged["saved"] == staged["single_stage"] - staged["staged_total"]
    assert 0.2 < staged["saved_fraction"] < 0.5


def test_staging_does_not_save_when_nothing_is_discarded():
    """If the first pass resolves nothing, the two-stage plan is strictly more expensive, and
    the readout must be able to say so rather than promising a saving."""
    staged = Pool(sources=(Source("a", tasks=400),)).staged_calibration_rollouts(
        first_attempts=4, second_attempts=24, survival=1.0)
    assert staged["saved"] < 0
    assert staged["saved_fraction"] < 0


def test_calibrating_a_large_pool_costs_more_than_the_experiment():
    """The number that makes the pool decision a budget decision: a thousand-task pool at
    twenty attempts exceeds the whole four-condition run, which is nine thousand rollouts."""
    from rise.probe.instantiation import Instantiation
    experiment = Instantiation().plan()["rollouts_whole_run"]
    pool = Pool(sources=(Source("big", tasks=1041),))
    assert pool.calibration_rollouts(attempts=20) > experiment
    assert pool.staged_calibration_rollouts()["staged_total"] > 0


def test_a_zero_task_pool_raises_rather_than_dividing_by_zero():
    with pytest.raises(ValueError):
        require_placeable(0)


def test_the_recommendation_has_no_problems_of_its_own():
    """The inconsistency this tests for: the module recommended a pool it had just flagged.
    Whatever it recommends must pass its own checks."""
    chosen = recommend()
    assert chosen.problems() == [], chosen.problems()
    assert chosen.tasks > 89


def test_every_composition_is_offered_with_its_problems_and_costs():
    pools = compositions()
    assert len(pools) >= 4
    assert pools[0].tasks == 89, "the single-source baseline is what the others improve on"
    for pool in pools:
        data = pool.as_dict()
        assert "problems" in data and "costs" in data
        assert data["tasks"] == pool.tasks


def test_the_readout_separates_problems_from_costs():
    text = render(Pool(sources=(Source("tb2", tasks=300),
                                Source("evo", tasks=367, ships_payloads=False,
                                       domains=5))))
    assert "no problems" in text
    assert "cost: setup is per-source" in text


# -- the calibration script's pool handling -----------------------------------------

def test_the_calibration_script_tags_tasks_with_their_source():
    """The recommended pool is two sources, and a bare task name does not say which registry
    to run it from -- `harbor --task` needs both, and two sources can share a name."""
    import importlib.util
    import pathlib

    path = pathlib.Path("tools/calibrate.py")
    if not path.is_file():
        pytest.skip("calibration script not present")
    spec = importlib.util.spec_from_file_location("calibrate", path)
    module = importlib.util.module_from_spec(spec)
    module.__dict__["__name__"] = "calibrate"
    spec.loader.exec_module(module)

    registry = pathlib.Path("tools/rrsi/tb21_registry.json")
    if not registry.is_file():
        pytest.skip("registry not present")
    tasks = module.pool_tasks(registry)
    assert len(tasks) == 89
    suite, task = module.parse_pool_entry(tasks[0])
    assert suite.startswith("terminal-bench@")
    assert task and "|" not in task
    # An untagged entry still parses, so a single-source --scores file keeps working.
    assert module.parse_pool_entry("some-task") == ("", "some-task")


def test_calibration_reader_never_turns_harbor_exceptions_into_zero_rewards(tmp_path):
    """Harbor's job aggregate lists errored trials under both exception_stats and reward=0.
    The per-trial file is authoritative: reward null + exception_info means unmeasured, not
    baseline zero. This distinction is essential because the selection code would otherwise
    file an infrastructure failure as a task the harness cannot do."""
    import importlib.util
    import json
    import pathlib

    script = pathlib.Path("tools/calibrate.py")
    spec = importlib.util.spec_from_file_location("calibrate_reader", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    logs = tmp_path / "job"
    logs.mkdir()
    # One genuine zero, one environment error, one success.
    for name, reward, exception in (
        ("real-zero", 0.0, None),
        ("docker-error", None, {"exception_type": "EnvironmentStartTimeoutError"}),
        ("solved", 1.0, None),
    ):
        directory = logs / f"{name}__abc"
        directory.mkdir()
        (directory / "result.json").write_text(json.dumps({
            "task_name": name,
            "reward": None,
            "exception_info": exception,
            "verifier_result": {"rewards": {"reward": reward}},
        }))

    # The job aggregate repeats the infrastructure error inside the zero bucket, which is
    # exactly why the reader must ignore aggregates and read per-trial files.
    (logs / "result.json").write_text(json.dumps({
        "stats": {"evals": {"agent": {
            "reward_stats": {"reward": {"0.0": ["docker-error__abc", "real-zero__abc"],
                                           "1.0": ["solved__abc"]}},
            "exception_stats": {"EnvironmentStartTimeoutError": ["docker-error__abc"]},
        }}}
    }))

    outcomes = module.outcomes_by_task(logs)
    assert outcomes["real-zero"]["rewards"] == [0.0]
    assert outcomes["real-zero"]["errors"] == []
    assert outcomes["docker-error"]["rewards"] == []
    assert outcomes["docker-error"]["errors"] == ["EnvironmentStartTimeoutError"]
    assert outcomes["solved"]["rewards"] == [1.0]
    summary = module.summary(outcomes)
    assert summary["n_scored"] == 2
    assert summary["n_errored"] == 1
    assert summary["mean_reward_of_scored"] == 0.5
