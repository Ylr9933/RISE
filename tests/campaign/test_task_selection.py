"""Turning measured pass rates into the four kinds of task, checked at the boundaries.

The classification decides which tasks a comparison runs on, so an off-by-one at a threshold
changes what a campaign measures.  Every boundary is pinned here, along with the two
decisions that are easy to get wrong: an unmeasured episode is not a failure, and a case with
no candidate yet is not thereby a wall.
"""

from __future__ import annotations

import pytest

from rsimem.campaign.task_selection import (
    ANCHOR,
    FIXABLE,
    IMPROVABLE,
    UNSORTED,
    WALL_SUSPECT,
    TaskOutcome,
    as_selection,
    classify,
    counts,
    headroom,
    pass_rates,
)


def _row(case_id: str, reward: float | None, **extra) -> dict:
    return {"case_id": case_id, "reward": reward, **extra}


# -- rates -----------------------------------------------------------------------------


def test_replicates_become_a_pass_rate() -> None:
    rates = pass_rates([
        _row("a", 1.0), _row("a", 0.0), _row("a", 1.0),
        _row("b", 0.0), _row("b", 0.0), _row("b", 0.0),
    ])
    assert (rates["a"].runs, rates["a"].passes, rates["a"].rate) == (3, 2, pytest.approx(2 / 3))
    assert rates["b"].rate == 0.0


def test_an_unmeasured_episode_is_not_a_failure() -> None:
    """Counting it would make a broken apparatus look like a hard task -- which is exactly
    what the classification is trying to tell apart."""

    rates = pass_rates([
        _row("a", 1.0),
        _row("a", None, harness_error="provider blew up"),
        _row("a", None, score_error="judge unavailable"),
    ])
    assert rates["a"].runs == 1 and rates["a"].passes == 1
    assert rates["a"].rate == 1.0


def test_a_case_with_no_measured_episode_does_not_appear() -> None:
    assert pass_rates([_row("a", None, harness_error="x")]) == {}


def test_an_impossible_outcome_is_refused() -> None:
    with pytest.raises(ValueError, match="0 <= passes <= runs"):
        TaskOutcome(case_id="a", runs=2, passes=3)
    with pytest.raises(ValueError, match="0 <= passes <= runs"):
        TaskOutcome(case_id="a", runs=-1, passes=0)


# -- the four kinds --------------------------------------------------------------------


def _outcomes(**rates) -> dict[str, TaskOutcome]:
    return {
        case_id: TaskOutcome(case_id=case_id, runs=8, passes=round(rate * 8))
        for case_id, rate in rates.items()
    }


def test_each_kind_is_recognised() -> None:
    # 1/8 is FIXABLE by definition, so the MIXED band starts at 2/8
    baseline = _outcomes(fixable=0.0, improvable=0.25, anchor=1.0, wall=0.0, odd=0.5)
    candidate = _outcomes(fixable=1.0, improvable=1.0, anchor=1.0, wall=0.0, odd=0.5)
    kinds = classify(baseline, candidate)
    assert kinds["fixable"] == FIXABLE
    assert kinds["improvable"] == IMPROVABLE
    assert kinds["anchor"] == ANCHOR
    assert kinds["wall"] == WALL_SUSPECT
    assert kinds["odd"] == UNSORTED


def test_the_fixable_thresholds_are_inclusive_at_the_boundary() -> None:
    """1/8 is "rarely passes"; 3/4 is "usually does"."""

    baseline = {"a": TaskOutcome("a", runs=8, passes=1)}
    candidate = {"a": TaskOutcome("a", runs=4, passes=3)}
    assert classify(baseline, candidate)["a"] == FIXABLE
    just_over = {"a": TaskOutcome("a", runs=8, passes=2)}
    assert classify(just_over, candidate)["a"] != FIXABLE
    just_under = {"a": TaskOutcome("a", runs=4, passes=2)}
    assert classify(baseline, just_under)["a"] != FIXABLE


def test_a_task_with_no_candidate_yet_is_unsorted_not_a_wall() -> None:
    """Calling it a wall would exclude it before anything was measured on it."""

    kinds = classify(_outcomes(hard=0.0, easy=1.0))
    assert kinds["hard"] == UNSORTED
    assert kinds["easy"] == ANCHOR


def test_an_anchor_is_an_anchor_even_when_the_candidate_also_passes() -> None:
    """It carries no information about memory, and it is kept as a regression sentinel."""

    baseline = {"a": TaskOutcome("a", runs=4, passes=4)}
    candidate = {"a": TaskOutcome("a", runs=4, passes=4)}
    assert classify(baseline, candidate)["a"] == ANCHOR


# -- what a campaign does with it ------------------------------------------------------


def test_headroom_is_the_fixable_cases_first() -> None:
    baseline = _outcomes(fixable=0.0, improvable=0.25, anchor=1.0, wall=0.0)
    candidate = _outcomes(fixable=1.0, improvable=1.0, anchor=1.0, wall=0.0)
    kinds = classify(baseline, candidate)
    assert headroom(kinds) == ("fixable", "improvable")
    assert counts(kinds) == {
        FIXABLE: 1, IMPROVABLE: 1, ANCHOR: 1, WALL_SUSPECT: 1, UNSORTED: 0
    }


def test_every_kind_is_counted_even_when_empty() -> None:
    """A class that came out empty is information; a missing key would look like an error."""

    assert set(counts({})) == {FIXABLE, IMPROVABLE, ANCHOR, WALL_SUSPECT, UNSORTED}


def test_a_derived_selection_is_written_in_the_borrowed_shape() -> None:
    payload = as_selection(
        train=["3", "7"], dev=["1", "2"], comment="measured headroom", provenance={"arm": "x"}
    )
    assert payload["train"] == ["3", "7"] and payload["dev"] == ["1", "2"]
    assert payload["test"] == [] and payload["selection_rule"] == "measured headroom"
    assert payload["provenance"] == {"arm": "x"}


def test_a_selection_that_reuses_a_task_for_both_phases_is_refused() -> None:
    """A task measured and trained on in the same run is in-sample, whichever file says so."""

    with pytest.raises(ValueError, match="both training and measured"):
        as_selection(train=["3"], dev=["3"], comment="x")
    with pytest.raises(ValueError, match="at least one training task"):
        as_selection(train=[], dev=["3"], comment="x")
    with pytest.raises(ValueError, match="at least one measured task"):
        as_selection(train=["3"], dev=[], comment="x")
