"""The deficit control, whose whole purpose is to make a null mean something.

The design's expected outcome is a null in `+GENERATOR`, and a null supports the claim
only if the pipeline could have detected the effect it failed to detect. These tests pin
that distinction, because the failure they prevent -- reporting a no-power null as a
negative result -- is invisible in the data and is the same mistake that ended this
project's earlier line.

They also pin the correction that produced the factorial: a proposal mechanism does not
execute tasks, so its quality cannot be priced on a single scored run. The first version
of this module assumed it could be, and the tests that would have caught it are here.
"""
from __future__ import annotations

import pytest

from rise.probe.power import (
    FACTORIAL,
    GATE_PHASE,
    NEGLIGIBLE_DEFICIT,
    RECOVERY_TOLERANCE,
    Deficit,
    MainOutcome,
    PowerReport,
    PowerVerdict,
    RepairDepth,
    gate,
    interpret,
    render,
    render_reading,
)


def _deficit(reachable_back: bool = True) -> Deficit:
    return Deficit(name="ablated_proposal_prompt",
                   what="proposal prompt replaced by a fixed recipe",
                   reachable_back=reachable_back)


def _report(ablated_frozen: float = 30.0, ablated_editable: float | None = 42.0,
            intact_frozen: float = 42.0, touched: bool = True,
            deficit: Deficit | None = None) -> PowerReport:
    """A controlled, repairable 12-point deficit by default."""
    return PowerReport(deficit=deficit or _deficit(),
                       intact_frozen=intact_frozen, ablated_frozen=ablated_frozen,
                       ablated_editable=ablated_editable, touched_generator=touched)


def test_the_factorial_is_a_2x2_and_the_gate_is_the_first_phase():
    """The control is two crossed factors, not two loose conditions: the deficit is priced
    with the generator frozen and recovery is read with it editable, which is the only way
    to separate 'the mechanism matters' from 'the loop can repair it'."""
    assert len(FACTORIAL) == 4
    assert {c.editable for c in FACTORIAL} == {"product only", "+ generator"}
    assert {c.generator for c in FACTORIAL} == {"intact", "ablated"}
    labels = {c.label for c in FACTORIAL}
    assert labels == {"A", "B", "C", "D"}
    phase_two = {c.label for c in FACTORIAL if c.phase > GATE_PHASE}
    assert phase_two == {"C", "D"}


def test_the_deficit_is_priced_with_the_generator_frozen():
    """This is the correction. A proposal mechanism never executes a task, so its worth
    only appears once a loop has run against it -- and only a frozen generator turns that
    difference into a price rather than into a repair."""
    report = _report()
    assert report.cost == pytest.approx(12.0)
    assert report.recovered == pytest.approx(12.0)


def test_an_unpriced_deficit_is_unusable_rather_than_free():
    """The first version of this module let an author supply a cost, which would have put a
    number about the product layer under the generator's name. An unmeasured cost must read
    as unmeasured, and must not default to zero -- zero would close the gate."""
    report = PowerReport(deficit=_deficit(), ablated_frozen=30.0)
    assert report.cost is None
    assert report.verdict is PowerVerdict.UNUSABLE
    assert "unreadable" in interpret(MainOutcome.NULL, report).licence
    assert not gate(report).open


def test_a_deficit_that_costs_nothing_closes_the_gate_as_a_finding():
    """The design refuting itself on phase-one data. Reported as what it is -- the proposal
    mechanism's quality not reaching the score -- and not as a broken control, because the
    response is not to fix the control but to stop."""
    report = _report(intact_frozen=42.0, ablated_frozen=42.0, ablated_editable=42.0)
    assert report.verdict is PowerVerdict.NO_LEVERAGE
    decided = gate(report)
    assert not decided.open
    assert "does not reach the score" in decided.reason


def test_the_no_leverage_reading_states_the_limit_of_an_ablation():
    """An ablation measures a floor and not a ceiling, so it refutes the repair story and
    is silent on whether some better-than-intact generator would help. Saying so is what
    keeps the refutation from being read as broader than it is."""
    reading = interpret(MainOutcome.NULL, _report(ablated_frozen=42.0,
                                                  ablated_editable=42.0))
    assert reading.power.verdict is PowerVerdict.NO_LEVERAGE
    assert "repair story" in reading.licence
    assert "floor and not a ceiling" in reading.licence


def test_a_negligible_deficit_needs_clearing_a_floor_not_beating_zero():
    """Scores on a finite task set move for reasons unrelated to the ablation, so a
    one-tenth-point difference must not open the gate."""
    tiny = _report(intact_frozen=42.0, ablated_frozen=42.0 - NEGLIGIBLE_DEFICIT / 2,
                   ablated_editable=42.0)
    assert tiny.verdict is PowerVerdict.NO_LEVERAGE
    assert not gate(tiny).open


def test_a_usable_deficit_opens_the_gate_and_says_what_it_cost():
    decided = gate(_report())
    assert decided.open
    assert "12.0 points" in decided.reason


def test_a_recovered_deficit_touched_by_the_diff_licenses_a_negative_result():
    report = _report()
    assert report.verdict is PowerVerdict.RECOVERED
    assert report.detects_generator_improvement


def test_the_expected_null_becomes_evidence_of_absence_when_the_control_fires():
    """The row this file exists for. Identical data in the main arms, opposite licence,
    decided entirely by the control."""
    reading = interpret(MainOutcome.NULL, _report())
    assert reading.is_evidence_of_absence
    assert "evidence of absence" in reading.licence


def test_the_same_null_without_recovery_is_unreadable_not_negative():
    """The two runs differ only in the control's outcome, and calling both of them a null
    is the error: one is a finding, the other is an instrument that has not been shown to
    work."""
    reading = interpret(MainOutcome.NULL, _report(ablated_editable=30.0))
    assert reading.power.verdict is PowerVerdict.NOT_RECOVERED
    assert not reading.is_evidence_of_absence
    assert "unreadable" in reading.licence
    assert reading.blocked_on


def test_restoring_the_score_by_another_route_is_not_recovery():
    """A loop can compensate in the product layer. That shows it has leverage and shows the
    generator is not where the leverage is -- a different result, and not a licence to read
    the main null as negative."""
    reading = interpret(MainOutcome.NULL, _report(touched=False))
    assert reading.power.verdict is PowerVerdict.COMPENSATED
    assert not reading.is_evidence_of_absence
    assert "product layer" in reading.licence


def test_an_ablation_the_loop_cannot_undo_is_not_a_test():
    """Recovery has to be expressible as an edit. A deleted component the loop has no way
    to reconstruct makes the control vacuous, and that is a property of how the ablation
    was made, so it is caught before the run."""
    report = _report(deficit=_deficit(reachable_back=False))
    assert report.verdict is PowerVerdict.UNUSABLE
    assert "not reachable by an edit" in report.deficit.why_unusable()


def test_half_recovery_counts_and_just_under_it_does_not():
    """The tolerance is a pre-registered number, so its boundary is part of the design and
    is pinned rather than left to whoever reads the comparison."""
    assert RECOVERY_TOLERANCE == 0.5
    cost = 10.0
    at = _report(intact_frozen=40.0, ablated_frozen=40.0 - cost,
                 ablated_editable=40.0 - cost + cost * RECOVERY_TOLERANCE)
    below = _report(intact_frozen=40.0, ablated_frozen=40.0 - cost,
                    ablated_editable=40.0 - cost + cost * RECOVERY_TOLERANCE - 0.01)
    assert at.verdict is PowerVerdict.RECOVERED
    assert below.verdict is PowerVerdict.NOT_RECOVERED


def test_a_void_run_is_void_whatever_the_control_showed():
    """If the wider arm never touched the proposal mechanism the treatment was never
    delivered, and no control result can license a reading of a contrast that did not
    happen."""
    for report in (_report(), _report(ablated_editable=30.0),
                   PowerReport(deficit=_deficit(), ablated_frozen=30.0)):
        reading = interpret(MainOutcome.VOID, report)
        assert "void rather than null" in reading.licence
        assert not reading.is_evidence_of_absence


def test_an_effect_without_demonstrated_sensitivity_is_flagged_not_celebrated():
    """The most dangerous cell: a positive-looking result from an instrument that failed to
    detect a deficit we installed. It needs another explanation, and headroom and scoring
    drift are named as the candidates rather than left open."""
    reading = interpret(MainOutcome.EFFECT, _report(ablated_editable=30.0))
    assert reading.blocked_on == "the effect has no demonstrated mechanism"
    assert "headroom" in reading.licence


def test_an_effect_still_owes_the_headroom_control():
    """Passing the control does not promote the effect to a finding about editability: the
    pre-registered headroom rule still has to be survived, and the licence says so rather
    than letting the control stand in for it."""
    reading = interpret(MainOutcome.EFFECT, _report())
    assert not reading.blocked_on
    assert "headroom control" in reading.licence


def test_the_report_survives_being_serialised_and_rendered():
    report = _report()
    as_dict = report.as_dict()
    assert as_dict["verdict"] == "recovered"
    assert as_dict["cost"] == pytest.approx(12.0)
    assert as_dict["recovery_fraction"] == pytest.approx(1.0)

    text = render(report)
    assert "recovered" in text and "phase two gate: OPEN" in text
    assert "100% of cost" in text

    reading = interpret(MainOutcome.NULL, report)
    assert reading.as_dict()["is_evidence_of_absence"] is True
    assert "evidence of absence" in render_reading(reading)


def test_rendering_an_unmeasured_score_says_unmeasured_rather_than_zero():
    """A missing measurement printed as 0.0 would read as a deficit that cost nothing,
    which is the opposite conclusion."""
    text = render(PowerReport(deficit=_deficit(), ablated_frozen=30.0))
    assert "unmeasured" in text


def test_a_deep_ablation_is_refused_because_recovery_would_test_capacity():
    """The control's one real weakness: in condition C the loop repairs the generator using
    the generator we just degraded. A deep ablation makes a failure to recover unreadable
    between the instrument having no sensitivity and a degraded proposer being unable to
    propose its own fix -- and the second says nothing about an intact system, which is the
    thing the paper is about."""
    deep = Deficit(name="ablated", what="removed", depth=RepairDepth.DEEP)
    assert not deep.usable
    assert "tests capacity instead of sensitivity" in deep.why_unusable()
    assert PowerReport(deficit=deep, intact_frozen=42.0, ablated_frozen=30.0).verdict \
        is PowerVerdict.UNUSABLE


def test_the_useful_direction_for_a_power_check_is_a_shallow_repair():
    """Deliberately the opposite of a harder test: sensitivity is what is being
    established, and difficulty would only add a confound."""
    assert Deficit(name="a", what="b").depth is RepairDepth.SHALLOW
    assert Deficit(name="a", what="b").usable
    assert Deficit(name="a", what="b", depth=RepairDepth.MODERATE).usable


def test_a_failure_to_recover_says_which_of_the_two_readings_is_live():
    """Both readings refuse to license a negative result, so the verdict is the same --
    but only the sensitivity reading is answered by strengthening the pipeline, and only
    the capacity reading by making the ablation shallower."""
    shallow = interpret(MainOutcome.NULL, _report(ablated_editable=30.0))
    assert "points at propagation rather than at the proposer's capacity" in shallow.licence
    assert "unreadable" in shallow.licence

    deep = interpret(MainOutcome.NULL, _report(
        ablated_editable=30.0,
        deficit=Deficit(name="ablated", what="removed",
                        depth=RepairDepth.MODERATE)))
    assert "ambiguous" in deep.licence
    assert "shallower ablation" in deep.licence
    assert not deep.is_evidence_of_absence


def test_the_depth_is_carried_into_the_record_and_the_readout():
    report = _report(deficit=Deficit(name="ablated", what="removed",
                                     depth=RepairDepth.MODERATE))
    assert report.as_dict()["depth"] == "moderate"
    assert "repair:    moderate" in render(report)
