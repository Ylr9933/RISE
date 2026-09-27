"""Sequential compounding: three arms, and the control that makes the signal readable.

The design went through a wrong version and the fix is the point of the module. Two
runs from the pristine base are two independent runs, and a method that carries nothing
scores zero on their difference -- which looks like the right answer for the wrong
reason. Holding the total budget fixed and varying what run 2 *inherits* is what
isolates carry-over, and the fresh arm is what turns a positive number into a signal.
"""
from __future__ import annotations

import pytest

from rise.measure.compounding import (
    COMPLETION_WORLD,
    IMPROVEMENT_WORLD,
    LICENSES,
    MEMORY_WORLD,
    RunRecord,
    analyse,
)


def test_completion_exhausts_its_source():
    """Run 1 uses the source up, so a second half-budget that inherits finds nothing
    beyond what half a budget alone buys."""
    r = analyse(*COMPLETION_WORLD.arms())
    assert r.verdict == "source_exhausted"
    assert r.signal == pytest.approx(0.0)


def test_a_changed_generator_keeps_giving():
    r = analyse(*IMPROVEMENT_WORLD.arms())
    assert r.verdict == "carries_over"
    assert r.signal > 0


def test_memory_looks_like_carry_over_and_is_documented_as_such():
    """The honest limit: a method that remembers tricks carries over and is not
    improving its reach. The discriminator cannot separate them, and says so rather
    than being quiet about it -- the separation needs the reaching test."""
    r = analyse(*MEMORY_WORLD.arms())
    assert r.verdict == "carries_over"
    assert "cannot tell them apart" in LICENSES["carries_over"]


def test_the_signal_is_measured_against_the_control_not_against_zero():
    """A stochastic method's second half-budget run differs from the full-budget run by
    noise, so a verdict against zero would report carry-over for everything."""
    full = RunRecord("full", 50.0, 80.0, 1000)
    inherited = RunRecord("inherited", 50.0, 90.0, 1000, carried_state=True)
    # Same inherited gain, but a control that also overshoots: the difference is what
    # is left.
    noisy = RunRecord("fresh", 50.0, 88.0, 1000)
    r = analyse(full, inherited, noisy)
    assert r.carried_effect == pytest.approx(10.0)
    assert r.control_effect == pytest.approx(8.0)
    assert r.signal == pytest.approx(2.0)


def test_a_noisy_control_can_erase_the_signal():
    """And that is the correct behaviour: if a fresh second run does as well, the
    inherited one showed nothing attributable to carrying."""
    full = RunRecord("full", 50.0, 80.0, 1000)
    inherited = RunRecord("inherited", 50.0, 90.0, 1000, carried_state=True)
    lucky = RunRecord("fresh", 50.0, 95.0, 1000)
    assert not analyse(full, inherited, lucky).carries_over


def test_unequal_budgets_are_reported_rather_than_ignored():
    full = RunRecord("full", 50.0, 80.0, 1000)
    inherited = RunRecord("inherited", 50.0, 90.0, 2000, carried_state=True)
    fresh = RunRecord("fresh", 50.0, 55.0, 1000)
    r = analyse(full, inherited, fresh)
    assert any("same total budget" in c for c in r.caveats)


def test_different_starting_scores_void_the_comparison():
    r = analyse(RunRecord("full", 50.0, 80.0, 1000),
                RunRecord("inherited", 60.0, 90.0, 1000, carried_state=True),
                RunRecord("fresh", 50.0, 55.0, 1000))
    assert any("same score" in c for c in r.caveats)


def test_a_run_that_reports_no_carried_state_is_flagged():
    """If the treatment arm did not receive the treatment, any difference is noise,
    and the report must say so before the verdict is used."""
    full = RunRecord("full", 50.0, 80.0, 1000)
    inherited = RunRecord("inherited", 50.0, 90.0, 1000, carried_state=False)
    fresh = RunRecord("fresh", 50.0, 55.0, 1000)
    r = analyse(full, inherited, fresh)
    assert any("carrying no state" in c for c in r.caveats)


def test_a_tainted_control_is_flagged():
    full = RunRecord("full", 50.0, 80.0, 1000)
    inherited = RunRecord("inherited", 50.0, 90.0, 1000, carried_state=True)
    tainted = RunRecord("fresh", 50.0, 55.0, 1000, carried_state=True)
    r = analyse(full, inherited, tainted)
    assert any("not a clean control" in c for c in r.caveats)


def test_no_gain_in_the_full_budget_run_makes_the_comparison_void():
    """Nothing to exhaust means the comparison is void, not negative -- and the
    difference matters, because 'no carry-over' would read as a finding."""
    r = analyse(RunRecord("full", 50.0, 50.0, 1000),
                RunRecord("inherited", 50.0, 50.0, 1000, carried_state=True),
                RunRecord("fresh", 50.0, 50.0, 1000))
    assert r.verdict == "no_gain_to_explain"
    assert any("void rather than negative" in c for c in r.caveats)


def test_every_verdict_states_what_it_licenses():
    for key in ("source_exhausted", "carries_over", "no_gain_to_explain", "incomplete"):
        assert key in LICENSES and LICENSES[key]


def test_the_strongest_reading_is_not_available_from_this_discriminator():
    """A carry-over verdict must not be readable as evidence of self-improvement: the
    module says explicitly that it cannot tell a changed generator from a longer list
    of memorised tricks."""
    assert "cannot tell them apart" in LICENSES["carries_over"]
    assert "not sufficient" in LICENSES["carries_over"] or \
           "cannot tell" in LICENSES["carries_over"]
