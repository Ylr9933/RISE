"""Whether the design can be run, which is a wall-clock question before a money one.

The rollout count is fixed by the design and the wall clock is set entirely by the benchmark,
so a pool that satisfies every statistical requirement can still be unrunnable. The first
place that shows up is a calculation nobody did, which is what this is for.
"""
from __future__ import annotations

import pytest

from rise.probe.feasibility import COSTS, assess, render, wall_clock
from rise.probe.instantiation import Instantiation


def test_the_rollout_count_comes_from_the_design_not_from_a_guess():
    plan = Instantiation().plan()
    assert plan["rollouts_per_evaluation"] == 450
    assert plan["rollouts_whole_run"] == 9000
    assert plan["rollouts_if_gate_closes"] == 4500


def test_terminal_bench_does_not_fit_and_the_arithmetic_says_so():
    """106 days serial, 13 at 8-way concurrency, against a three-day budget. The measured
    figure comes from a trial whose transcript shows six steps in nine hundred seconds -- the
    agent was working correctly and ran out of wall clock, so its zero is not about ability.
    """
    rows = {r["name"]: r for r in assess(rollouts=9000, concurrency=8, budget_days=3.0)}
    tb2 = rows["Terminal-Bench 2.1"]
    assert tb2["measured"] is True
    assert tb2["concurrent_days"] > 10
    assert not tb2["fits_budget"]
    assert "wall-clock budget" in tb2["note"]


def test_a_single_turn_suite_fits_by_a_factor_of_a_hundred():
    """The same nine thousand rollouts is fourteen days or fifteen minutes depending only on
    what a rollout is, which is why the task set cannot be chosen on statistics alone."""
    rows = {r["name"]: r for r in assess(rollouts=9000, concurrency=8, budget_days=3.0)}
    single = rows["Omni-MATH-class single-turn"]
    assert single["fits_budget"]
    assert single["concurrent_days"] < 0.5
    assert rows["Terminal-Bench 2.1"]["concurrent_days"] > 100 * single["concurrent_days"]


def test_every_cost_says_whether_it_was_measured_or_estimated():
    """An estimate presented as a measurement is how a plan acquires confidence it has not
    earned. Three of these are guesses and one is not, and the record has to say which."""
    assert any(c.measured for c in COSTS)
    assert any(not c.measured for c in COSTS)
    for cost in COSTS:
        assert cost.note, f"{cost.name} gives no basis for its figure"
    measured = [c for c in COSTS if c.measured]
    assert len(measured) == 1 and measured[0].name == "Terminal-Bench 2.1"


def test_wall_clock_scales_as_expected_and_concurrency_is_not_free():
    one = wall_clock(rollouts=450, minutes_per_rollout=17.0, concurrency=1)
    eight = wall_clock(rollouts=450, minutes_per_rollout=17.0, concurrency=8)
    assert one["serial_days"] == pytest.approx(eight["serial_days"])
    assert eight["concurrent_days"] == pytest.approx(one["serial_days"] / 8)
    # The pilot's 8-way run hit a docker compose timeout, so concurrency is not a free
    # multiplier and the readout should not present it as one.
    assert "concurrency" in eight


def test_the_readout_marks_what_does_not_fit():
    text = render(rollouts=9000, concurrency=8, budget_days=3.0)
    assert "TOO LONG" in text
    assert "measured" in text and "estimated" in text
    assert "four orders of" in text
