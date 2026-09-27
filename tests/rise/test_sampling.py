"""What a task set must be in tasks and attempts before the design can be read.

This is the module that decides which benchmark is usable, so its tests pin the arithmetic
and -- more importantly -- pin the difference between a shape that reads and a shape that
happened to read. The cheap end of the frontier separates on some simulation seeds and not
others; choosing it would be selecting the task set because a simulation liked it, which is
the same error as choosing a threshold because it separates the arms.
"""
from __future__ import annotations

import math

import pytest

from rise.probe.sampling import (
    ROBUST_ATTEMPTS_PER_OBSERVATION,
    SEEDS,
    SuiteShape,
    assess,
    cheapest_readable,
    render,
    rollout_budget,
    simulate,
)


def _shape(n: int = 30, g: int = 5, k: int = 3, **kw) -> SuiteShape:
    return SuiteShape(name="t", observations=n, tasks_per_observation=g,
                      attempts_per_task=k, **kw)


def test_the_spread_is_the_two_binomial_terms_over_the_attempts():
    """A gain is a difference of two noisy rates, so both variances are counted. Counting
    one would halve the predicted spread and make an unreadable suite look affordable."""
    shape = _shape(g=5, k=3, baseline=0.40, effect=0.15)
    p, q = 0.40, 0.55
    expected = 100.0 * math.sqrt((p * (1 - p) + q * (1 - q)) / 15)
    assert shape.residual_spread == pytest.approx(expected)
    assert shape.residual_spread == pytest.approx(18.0, abs=0.1)


def test_only_the_product_of_tasks_and_attempts_matters():
    """The lever a platform can trade freely, so it has to be one quantity: 3 attempts on
    5 tasks is the same noise as 5 attempts on 3 tasks, and a design that thought
    otherwise would pay for attempts it did not need."""
    a = _shape(g=5, k=3, baseline=0.4, effect=0.15)
    b = _shape(g=3, k=5, baseline=0.4, effect=0.15)
    c = _shape(g=15, k=1, baseline=0.4, effect=0.15)
    assert a.attempts_per_observation == b.attempts_per_observation == 15
    assert a.residual_spread == pytest.approx(b.residual_spread)
    assert a.residual_spread == pytest.approx(c.residual_spread)


def test_one_task_at_a_time_is_the_expensive_way_to_read_a_binary_benchmark():
    """Reading task-by-task needs about sixteen attempts per task for the spread that
    grouping gives for three, which is why the observation unit is a group."""
    per_task = _shape(n=30, g=1, k=16, baseline=0.4, effect=0.15)
    grouped = _shape(n=30, g=8, k=2, baseline=0.4, effect=0.15)
    assert per_task.residual_spread == pytest.approx(grouped.residual_spread, abs=0.1)
    assert per_task.rollouts_per_evaluation == 480
    assert grouped.rollouts_per_evaluation == 480


def test_a_shape_below_the_arithmetic_floor_is_hopeless_not_unreadable():
    """Below four attempts per observation the spread is at least 35 points, which no n a
    suite can afford will rescue -- so the remedy is attempts and not tasks, and the verdict
    says so rather than returning a number nobody should act on."""
    reading = assess(_shape(n=60, g=1, k=2))
    assert reading.verdict == "hopeless"
    assert "the attempts have to rise" in reading.reasoning


def test_too_few_observations_is_hopeless_before_anything_is_simulated():
    reading = assess(_shape(n=2, g=5, k=3))
    assert reading.verdict == "hopeless"
    assert "no fit to read" in reading.reasoning


def test_a_shape_can_be_cheap_and_seed_dependent_and_is_then_not_readable():
    """The check that mattered. At twelve attempts per observation the predicted spread is
    20 points and the references separate on some seeds and not others, so a suite chosen
    there would have been chosen by the draw. It must not be reported as readable."""
    marginal = _shape(n=30, g=6, k=2)
    reading = assess(marginal)
    assert marginal.attempts_per_observation == 12
    assert reading.verdict == "marginal"
    assert 0 < reading.seeds_separated < reading.seeds_tried
    assert "depends on the draw" in reading.reasoning
    assert reading.verdict != "readable"


def test_the_robust_threshold_reads_on_every_seed():
    assert ROBUST_ATTEMPTS_PER_OBSERVATION == 15
    reading = assess(_shape(n=30, g=5, k=3))
    assert reading.shape.attempts_per_observation == ROBUST_ATTEMPTS_PER_OBSERVATION
    assert reading.verdict == "readable"
    assert reading.seeds_separated == reading.seeds_tried == len(SEEDS)
    assert reading.robustness == 1.0


def test_the_frontier_excludes_marginal_shapes():
    """A frontier that listed a marginal shape would be recommending the one the simulation
    liked, which is the failure mode this module exists to prevent."""
    frontier = cheapest_readable(draws=600)
    assert frontier
    for reading in frontier:
        assert reading.verdict == "readable", reading.shape.name
        assert reading.robustness == 1.0


def test_the_budget_multiplies_conditions_and_rounds_because_one_evaluation_understates():
    """A per-evaluation figure is the number that makes a suite look affordable when the
    experiment is not: the factorial has four conditions and the efficacy reading needs
    rounds."""
    shape = _shape(n=30, g=5, k=3)
    budget = rollout_budget(shape, conditions=4, rounds=5, price_per_rollout=0.10)
    assert budget["rollouts_per_evaluation"] == 450
    assert budget["total_rollouts"] == 450 * 4 * 5 == 9000
    assert budget["total_cost"] == pytest.approx(900.0)
    assert budget["total_cost"] > budget["cost_per_evaluation"]


def test_the_budget_reports_no_cost_when_no_price_is_given():
    """A guessed price would become a quoted cost, so an absent price stays absent."""
    budget = rollout_budget(_shape())
    assert "total_cost" not in budget
    assert budget["total_rollouts"] > 0


def test_the_simulated_observations_carry_the_shape_s_noise():
    shape = _shape(n=40, g=5, k=3)
    obs = simulate(shape, seed=1)
    assert len(obs) == 40
    assert all(10.0 <= o.baseline <= 95.0 for o in obs)
    assert len({round(o.baseline, 6) for o in obs}) > 30, "baselines must vary to fit a slope"


def test_the_reading_survives_being_serialised_and_rendered():
    reading = assess(_shape(n=30, g=5, k=3))
    as_dict = reading.as_dict()
    assert as_dict["verdict"] == "readable"
    assert as_dict["total_tasks"] == 150
    assert as_dict["attempts_per_observation"] == 15
    assert as_dict["robustness"] == 1.0
    text = render(reading)
    assert "readable" in text and "5/5 seeds" in text and "450" in text
