"""Readiness for the two-arm experiment, and the precondition the corpus supplied.

The design was complete and still not runnable: it fixed the arms and the held-fixed
quantities but said nothing about whether the tasks were ones the base harness could do.
The corpus says that is the difference between a +15 gain and a +1 gain.
"""
from __future__ import annotations

from rise.measure.band import CHANCE_BASELINE, WORKABLE_BAND
from rise.probe.power import Deficit
from rise.probe.calibration import (
    MIN_ACCEPTED_FOR_EFFICACY,
    MIN_FOR_HEADROOM_RUNG,
    MIN_ROUNDS_FOR_EFFICACY,
    Calibration,
    readiness,
)


def _deficit() -> Deficit:
    return Deficit(name="ablated_prompt", what="proposal prompt replaced")


def _pool(n_in: int, n_out: int, score_in: float = 40.0,
          score_out: float = 1.0) -> dict[str, float]:
    """Scores are percentages, as `band.WORKABLE_BAND` requires."""
    out = {f"in{i}": score_in for i in range(n_in)}
    out.update({f"out{i}": score_out for i in range(n_out)})
    return out


def test_a_calibrated_pool_of_sufficient_size_is_ready():
    result = readiness(_pool(20, 5), deficit=_deficit())
    assert result.ready, result.as_dict()


def test_a_pool_with_too_few_workable_tasks_is_not_ready():
    """The expected first outcome, and the useful response is to widen the pool. The gap
    says so rather than telling the caller to restart."""
    result = readiness(_pool(4, 60), deficit=_deficit())
    assert not result.ready
    assert any("widen" in g for g in result.calibration_gaps)


def test_a_pool_the_harness_cannot_do_is_a_finding_not_a_selection_problem():
    """If most tasks score at chance, selection cannot rescue the pool, and the report
    must say that rather than implying a bigger sample would help. This is the failure
    mode that ended the project's earlier line: two evaluation episodes on tasks the
    system could not do, read as a weak method."""
    result = readiness({f"t{i}": 0.5 for i in range(40)}, deficit=_deficit())
    assert not result.ready
    assert any("a finding about the harness rather than" in g
               for g in result.calibration_gaps)


def test_unmeasured_tasks_are_reported_as_unmeasured_not_as_failing():
    """No calibration is a different state from a calibration that came out badly, and
    conflating them would report an unrun step as a negative result."""
    result = readiness(None)
    assert any("has not been calibrated" in g for g in result.calibration_gaps)


def test_selection_is_sorted_so_the_task_set_is_reproducible():
    """A set assembled from dict iteration order changes between runs, and an experiment
    whose task set changes cannot be reported."""
    measured = {"z": 40.0, "a": 50.0, "m": 30.0}
    assert Calibration(candidate_pool=3).select(measured) == ["a", "m", "z"]


def test_the_band_boundaries_are_inclusive_at_the_bottom_and_exclusive_at_the_top():
    lo, hi = WORKABLE_BAND
    measured = {"at_lo": lo, "just_below_hi": hi - 0.001, "at_hi": hi,
                "below_lo": lo - 0.001}
    selected = Calibration(candidate_pool=4).select(measured)
    assert selected == ["at_lo", "just_below_hi"]


def test_selection_uses_the_base_harness_and_the_caveat_says_why():
    """A task chosen because a *candidate* improved it would be chosen for the treatment's
    benefit, and the two arms would then face different task sets."""
    result = readiness(_pool(20, 5), deficit=_deficit())
    assert any("base harness's score rather than a candidate's" in c
               for c in result.caveats)


def test_the_efficacy_floor_is_stated_with_the_readiness_check():
    """Below the floor a null is indistinguishable from an unreadable result, and saying
    so up front is what stops the two being reported alike."""
    result = readiness(_pool(20, 5), deficit=_deficit())
    assert MIN_ROUNDS_FOR_EFFICACY == 5
    assert MIN_ACCEPTED_FOR_EFFICACY == 3
    assert any("unreadable" in c for c in result.caveats)


def test_both_kinds_of_gap_are_reported_together():
    """Fixing a design gap does not fix a calibration gap, so a caller should see both
    rather than one at a time."""
    result = readiness(_pool(1, 40), deficit=_deficit())
    assert not result.ready
    assert result.calibration_gaps
    # The design itself has no gaps, which is the point: it was complete and still not
    # runnable.
    assert result.design_gaps == []


def test_a_fraction_scaled_pool_is_diagnosed_as_a_unit_error():
    """A pool of 40%-baseline tasks passed as 0.40 would otherwise be reported as a pool
    the harness cannot do at all -- the module's own protected failure mode, produced by
    the caller's units rather than by the harness."""
    result = readiness(_pool(20, 5, score_in=0.40, score_out=0.01), deficit=_deficit())
    assert not result.ready
    assert any("must be rescaled" in g for g in result.calibration_gaps)


def test_the_unit_diagnosis_never_blocks_an_otherwise_runnable_pool():
    """A task at 0.6% is a legitimate measurement, and the guard must not turn a runnable
    pool into a blocked one."""
    mixed = {f"good{i}": 40.0 for i in range(20)}
    mixed["tiny"] = 0.6
    assert readiness(mixed, deficit=_deficit()).ready


def test_the_chance_floor_is_the_one_the_band_module_uses():
    assert CHANCE_BASELINE == 5.0


def test_the_deficit_control_is_required_before_the_run_not_chosen_after_it():
    """A control picked once the null is known always looks adequate, so the deficit and
    its cost have to be part of readiness. Without one, the expected null arrives with no
    licence to interpret it."""
    gaps = readiness(_pool(20, 5)).calibration_gaps
    assert any("no deficit has been defined" in g for g in gaps)


def test_an_ablation_the_loop_cannot_undo_blocks_the_run_like_a_bad_pool_does():
    gaps = readiness(_pool(20, 5),
                     deficit=Deficit(name="x", what="y", reachable_back=False)) \
        .calibration_gaps
    assert any("not a fair test" in g and "not reachable by an edit" in g for g in gaps)


def test_the_deficit_is_required_but_its_cost_is_not_assumed():
    """The cost cannot be known before phase one, because a proposal mechanism does not
    execute tasks. Readiness therefore demands the ablation and its repairability, and says
    where the cost comes from instead of taking a number."""
    result = readiness(_pool(20, 5), deficit=_deficit())
    assert result.ready, result.as_dict()
    assert any("cannot be priced in advance" in c for c in result.caveats)
    assert any("50%" in c and "unreadable" in c for c in result.caveats)


def test_a_band_clearing_set_can_still_be_too_small_for_the_headroom_rung():
    """The calibration and the headroom fit pull against each other: keeping only tasks in
    the band gives about twelve, and the references separate at about thirty. Cleared
    calibration is therefore not the same as a sample that can answer the question, and
    the difference is recorded where it will be seen rather than in a result."""
    assert MIN_FOR_HEADROOM_RUNG == 30
    # The excluded tasks are above the band, not at chance: a pool the harness
    # cannot do is a different complaint.
    small = readiness(_pool(12, 40, score_out=80.0), deficit=_deficit())
    assert small.ready, "the calibration itself is satisfied"
    assert any("unreadably below about 30" in c for c in small.caveats)

    ample = readiness(_pool(40, 5), deficit=_deficit())
    assert ample.ready
    assert not any("unreadably below about" in c for c in ample.caveats)
