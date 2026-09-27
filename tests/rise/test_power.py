"""The deficit control, whose whole purpose is to make a null mean something.

The design's expected outcome is a null in `+GENERATOR`, and a null supports the claim
only if the pipeline could have detected the effect it failed to detect. These tests pin
that distinction, because the failure they prevent -- reporting a no-power null as a
negative result -- is invisible in the data and is the same mistake that ended this
project's earlier line.
"""
from __future__ import annotations

import pytest

from rise.probe.power import (
    RECOVERY_TOLERANCE,
    Deficit,
    MainOutcome,
    PowerReport,
    PowerVerdict,
    interpret,
    render,
)


def _deficit(cost: float | None = 12.0, reachable_back: bool = True) -> Deficit:
    return Deficit(name="generator_ablated", what="proposal prompt set to a fixed recipe",
                   cost=cost, reachable_back=reachable_back)


def _recovered(cost: float = 12.0, touched: bool = True) -> PowerReport:
    return PowerReport(deficit=_deficit(cost), recovered=cost, touched_generator=touched)


def test_a_recovered_deficit_touched_by_the_diff_licenses_a_negative_result():
    report = _recovered()
    assert report.verdict is PowerVerdict.RECOVERED
    assert report.detects_generator_improvement


def test_the_expected_null_becomes_evidence_of_absence_when_the_control_fires():
    """The row this file exists for. Identical data in the main arms, opposite licence,
    decided entirely by the control."""
    reading = interpret(MainOutcome.NULL, _recovered())
    assert reading.is_evidence_of_absence
    assert "evidence of absence" in reading.licence


def test_the_same_null_without_the_control_is_unreadable_not_negative():
    """The two runs differ only in the control's outcome, and calling both of them a null
    is the error: one is a finding, the other is an instrument that has not been shown to
    work."""
    reading = interpret(MainOutcome.NULL, PowerReport(deficit=_deficit(), recovered=0.0))
    assert not reading.is_evidence_of_absence
    assert "unreadable" in reading.licence
    assert reading.blocked_on


def test_restoring_the_score_by_another_route_is_not_recovery():
    """A loop can compensate in the product layer. That shows it has leverage and shows
    the generator is not where the leverage is -- a different result, and not a license
    to read the main null as negative."""
    reading = interpret(MainOutcome.NULL, _recovered(touched=False))
    assert reading.power.verdict is PowerVerdict.COMPENSATED
    assert not reading.is_evidence_of_absence
    assert "product layer" in reading.licence


def test_an_unmeasured_deficit_makes_the_control_unusable():
    """An assumed cost puts the no-power problem back where the control exists to remove
    it: a failure to recover a deficit that cost nothing looks identical to a failure to
    recover a real one."""
    report = PowerReport(deficit=_deficit(cost=None), recovered=0.0)
    assert report.verdict is PowerVerdict.UNUSABLE
    assert "never measured" in report.deficit.why_unusable()
    assert "unreadable" in interpret(MainOutcome.NULL, report).licence


def test_a_deficit_the_original_cannot_be_reached_from_is_not_a_test():
    report = PowerReport(deficit=_deficit(reachable_back=False), recovered=0.0)
    assert report.verdict is PowerVerdict.UNUSABLE
    assert "not reachable" in report.deficit.why_unusable()


def test_a_deficit_that_costs_nothing_is_not_a_test():
    assert not _deficit(cost=0.0).usable
    assert PowerReport(deficit=_deficit(cost=0.0), recovered=0.0).verdict \
        is PowerVerdict.UNUSABLE


def test_a_shortfall_is_not_allowed_to_be_negative():
    with pytest.raises(ValueError, match="shortfall"):
        _deficit(cost=-3.0)


def test_half_recovery_counts_and_just_under_it_does_not():
    """The tolerance is a pre-registered number, so its boundary is part of the design
    and is pinned rather than left to whoever reads the comparison."""
    assert RECOVERY_TOLERANCE == 0.5
    at = PowerReport(deficit=_deficit(10.0), recovered=10.0 * RECOVERY_TOLERANCE,
                     touched_generator=True)
    below = PowerReport(deficit=_deficit(10.0),
                        recovered=10.0 * RECOVERY_TOLERANCE - 0.01,
                        touched_generator=True)
    assert at.verdict is PowerVerdict.RECOVERED
    assert below.verdict is PowerVerdict.NOT_RECOVERED


def test_a_void_run_is_void_whatever_the_control_showed():
    """If the wider arm never touched the proposal mechanism the treatment was never
    delivered, and no control result can license a reading of a contrast that did not
    happen."""
    for report in (_recovered(), PowerReport(deficit=_deficit(), recovered=0.0),
                   PowerReport(deficit=_deficit(cost=None))):
        reading = interpret(MainOutcome.VOID, report)
        assert "void rather than null" in reading.licence
        assert not reading.is_evidence_of_absence


def test_an_effect_without_demonstrated_sensitivity_is_flagged_not_celebrated():
    """The most dangerous cell: a positive-looking result from an instrument that failed
    to detect a deficit we installed. It needs another explanation, and headroom and
    scoring drift are named as the candidates rather than left open."""
    reading = interpret(MainOutcome.EFFECT, PowerReport(deficit=_deficit(), recovered=0.0))
    assert reading.blocked_on == "the effect has no demonstrated mechanism"
    assert "headroom" in reading.licence


def test_an_effect_still_owes_the_headroom_control():
    """Passing the control does not promote the effect to a finding about editability:
    the pre-registered headroom rule still has to be survived, and the licence says so
    rather than letting the control stand in for it."""
    reading = interpret(MainOutcome.EFFECT, _recovered())
    assert not reading.blocked_on
    assert "headroom control" in reading.licence


def test_the_report_survives_being_serialised_and_rendered():
    reading = interpret(MainOutcome.NULL, _recovered())
    as_dict = reading.as_dict()
    assert as_dict["main"] == "null"
    assert as_dict["power"] == "recovered"
    assert as_dict["is_evidence_of_absence"] is True
    rendered = render(reading)
    assert "recovered" in rendered and "evidence of absence" in rendered
    assert "100% of cost" in rendered
