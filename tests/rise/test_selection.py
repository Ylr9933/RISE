"""Which tasks are usable and which half each goes to.

Two choices here decide whether the result means anything, and both are easy to get subtly
wrong. Selecting tasks by a point estimate rather than an interval selects for having
measured high, which biases the set along the study's own predictor. And allocating the
split at random regularly produces halves whose baselines differ, which makes the held-out
half -- the one the slope is read on -- incomparable to the other.
"""
from __future__ import annotations

import pytest

from rise.measure.band import WORKABLE_BAND
from rise.probe.selection import Measured, allocate, render, select, wilson


# -- the interval -------------------------------------------------------------------

def test_wilson_never_leaves_the_unit_interval():
    """The cases that matter are the ones where the normal approximation is worst:
    proportions near zero, which is where a benchmark's unworkable tasks live."""
    for successes, trials in ((0, 8), (1, 8), (0, 1), (8, 8), (2, 8)):
        lo, hi = wilson(successes, trials)
        assert 0.0 <= lo <= hi <= 100.0, (successes, trials, lo, hi)


def test_zero_successes_still_has_a_nonzero_upper_bound():
    """A task that failed every attempt is not a task known to be at zero -- and the
    difference decides whether it is excluded for being too hard or held as undecided."""
    lo, hi = wilson(0, 8)
    assert lo == 0.0, "exactly zero, not 2.8e-15"
    assert hi > 5.0
    assert wilson(8, 8) == (pytest.approx(100.0 * 8 / (8 + 1.959963985 ** 2)), 100.0)


def test_nothing_is_decidable_too_hard_at_the_attempt_count_one_would_naively_use():
    """A task needs about thirty-five attempts at zero successes before the top of its
    interval falls below the band floor. At twenty, every failure is honestly undecided --
    which is the interval doing its job, and is why the calibration pass cannot use a small
    attempt count and then report exclusions."""
    from rise.probe.selection import ATTEMPTS_TO_DECIDE_A_FAILURE
    assert ATTEMPTS_TO_DECIDE_A_FAILURE == 35
    assert wilson(0, 20)[1] > WORKABLE_BAND[0]
    assert wilson(0, 34)[1] > WORKABLE_BAND[0]
    assert wilson(0, 35)[1] < WORKABLE_BAND[0]


def test_the_interval_narrows_as_attempts_rise():
    wide = wilson(4, 8)
    narrow = wilson(40, 80)
    assert (narrow[1] - narrow[0]) < (wide[1] - wide[0])


# -- selecting on the interval ------------------------------------------------------

def test_a_task_measured_just_inside_the_band_is_undecided_not_kept():
    """The bias this prevents: a task measured at 9.4 per cent from eight attempts might be
    at 4 or at 15, and keeping it because the estimate landed inside selects for having
    measured high -- along the study's own predictor."""
    measured = [Measured("edge", successes=1, trials=11)]   # 9.1%, interval spans 10
    result = select(measured)
    assert result.kept == []
    assert result.uncertain == ["edge"]


def test_a_task_decided_inside_the_band_is_kept():
    """Enough attempts to place it clearly inside."""
    result = select([Measured("solid", successes=20, trials=50)])   # 40%, tight
    assert result.kept == ["solid"]


def test_the_three_exclusion_reasons_are_kept_apart():
    """They call for different responses: too_hard and too_easy mean a different pool, while
    uncertain means more attempts on that task rather than a different task."""
    measured = [
        Measured("hard", successes=0, trials=100),     # interval wholly below 10
        Measured("easy", successes=19, trials=20),     # wholly at or above 70
        Measured("edge", successes=1, trials=11),      # straddles the bottom edge
        Measured("good", successes=20, trials=50),
    ]
    result = select(measured)
    assert result.kept == ["good"]
    assert result.too_hard == ["hard"]
    assert result.too_easy == ["easy"]
    assert result.uncertain == ["edge"]
    assert not result.unmeasured


def test_an_unscored_task_is_unmeasured_rather_than_hard():
    """A task that never ran is not evidence about difficulty, and filing it as too hard
    would let a broken task silently shrink the pool."""
    result = select([Measured("broken", successes=0, trials=0, error="timeout")])
    assert result.unmeasured == ["broken"]
    assert result.too_hard == []


def test_too_few_kept_is_a_caveat_with_the_response_named():
    result = select([Measured(f"t{i}", successes=20, trials=50) for i in range(4)])
    assert result.n_kept == 4
    assert any("pool must be widened" in c for c in result.caveats)


def test_a_mostly_undecided_pool_says_the_attempt_count_is_the_problem():
    """Undecided is not the same as badly calibrated, and the fix is different: more
    attempts on those tasks, not a different task set."""
    measured = [Measured(f"e{i}", successes=1, trials=11) for i in range(10)]
    result = select(measured)
    assert any("attempt count is too low" in c for c in result.caveats)


# -- the split ----------------------------------------------------------------------

def _kept(n: int, *, low: float = 12.0, high: float = 68.0) -> list[Measured]:
    """n tasks whose baselines span the band, all decided."""
    out = []
    for i in range(n):
        baseline = low + (high - low) * i / max(1, n - 1)
        out.append(Measured(f"task{i:03d}", successes=round(baseline), trials=100))
    return out


def test_the_split_spreads_the_baseline_over_both_halves():
    """The held-out half is what the slope is read on, so a half that happens to be
    uniformly hard is not comparable to one that is not."""
    split = allocate(_kept(80), held_out=30)
    assert len(split.held_out) == 30
    assert len(split.held_in) == 50
    # Both halves must span most of the band rather than dividing it.
    assert split.baseline_spread("held_out") > 0.6 * (68.0 - 12.0)
    assert split.baseline_spread("held_in") > 0.6 * (68.0 - 12.0)


def test_the_split_is_reproducible():
    """Two runs of the same measurements must produce the same split, or the experiment's
    task set changes between runs and the result is not reportable."""
    measured = _kept(80)
    assert allocate(measured, held_out=30).as_dict() == allocate(measured, held_out=30).as_dict()
    assert allocate(measured, held_out=30).held_out == allocate(measured, held_out=30).held_out


def test_a_tie_in_baseline_is_broken_deterministically():
    same = [Measured(f"t{i}", successes=40, trials=100) for i in range(10)]
    first = allocate(same, held_out=4, minimum_held_in=1)
    second = allocate(list(reversed(same)), held_out=4, minimum_held_in=1)
    assert first.held_out == second.held_out


def test_a_split_that_starves_the_loop_is_a_caveat():
    """The held-in half is what evolution sees, and a set small enough to overfit inside the
    run makes the wider arm's gain unattributable."""
    split = allocate(_kept(40), held_out=30, minimum_held_in=20)
    assert len(split.held_in) == 10
    assert any("overfit inside the run" in c for c in split.caveats)


def test_the_requested_held_out_count_is_met_exactly():
    for held_out in (12, 25, 30, 39):
        split = allocate(_kept(80), held_out=held_out, minimum_held_in=1)
        assert len(split.held_out) == held_out, held_out
        assert split.n_total == 80


def test_the_baselines_are_carried_so_a_reader_can_check_the_spread():
    split = allocate(_kept(40), held_out=12)
    assert len(split.held_out_baselines) == 12
    assert len(split.held_in_baselines) == 28
    assert all(WORKABLE_BAND[0] <= b < WORKABLE_BAND[1]
               for b in split.held_out_baselines)


def test_the_readout_says_the_spread_and_the_caveats():
    text = render(allocate(_kept(40), held_out=30, minimum_held_in=20))
    assert "held-out baseline spread" in text
    assert "overfit inside the run" in text
    assert "task selection" in render(select(_kept(20)))


# -- the effective band -------------------------------------------------------------

def test_the_nominal_band_is_not_the_effective_one():
    """The finding that would otherwise have surfaced after two days of compute: a task near
    an edge cannot be shown to be inside the band at any affordable attempt count, because
    its interval has to fit. So the band is 10-70 but the part a calibration pass can
    populate is roughly 20-60."""
    from rise.probe.selection import attempts_to_place
    assert attempts_to_place(0.40) == 8
    assert attempts_to_place(0.25) == 14
    assert attempts_to_place(0.20) == 28
    assert attempts_to_place(0.60) == 74
    assert attempts_to_place(0.15) == 124
    assert attempts_to_place(0.12) == 821
    # Exactly at an edge nothing places it: an interval centred on 10 can never have its
    # lower bound at 10. Just inside an edge it is placeable and unaffordable, which is a
    # different statement and the caller decides which one it is looking at.
    assert attempts_to_place(0.10) is None
    assert attempts_to_place(0.70) is None
    assert 5000 < attempts_to_place(0.69) < 15000
    # The affordable middle.
    placeable_at_30 = [p / 100 for p in range(5, 96, 5)
                       if (attempts_to_place(p / 100) or 10 ** 9) <= 30]
    assert min(placeable_at_30) == 0.20 and max(placeable_at_30) == 0.55


def test_a_pool_confined_to_the_middle_says_the_band_is_narrower_than_nominal():
    """A pool with nothing near the edges has a narrower effective band, and the readout
    must say so: otherwise the pool looks like it simply has fewer usable tasks."""
    measured = [Measured(f"t{i}", successes=round(p * 40), trials=40)
                for i, p in enumerate((0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55))]
    result = select(measured)
    effective = result.effective_band()
    assert effective is not None
    assert effective[0] >= 20.0 and effective[1] <= 60.0
    assert any("narrower than the band" in c for c in result.caveats)


def test_an_empty_pool_has_no_effective_band_rather_than_a_default():
    assert select([]).effective_band() is None


def test_a_pool_smaller_than_the_held_out_request_says_the_pool_failed():
    """A negative held-in count is nonsense in a readout, and the situation it stands for is
    not a split that needs adjusting -- it is a pool that failed the calibration."""
    split = allocate(_kept(7), held_out=30, minimum_held_in=20)
    assert len(split.held_in) == 0
    assert any("no held-in half at all" in c for c in split.caveats)
    assert not any("leaves -" in c or "leaves -" in c for c in split.caveats), \
        "a negative held-in count must not appear in a readout"
