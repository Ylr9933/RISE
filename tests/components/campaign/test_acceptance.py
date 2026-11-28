from __future__ import annotations

import math
import statistics

import pytest

from rsimem.campaign.acceptance import (
    FixedThreshold,
    M1NoHeadroom,
    M2CalibratedLCB,
    NoGate,
    SATURATION_CEILING,
    UpdateEvidence,
    reference_rules,
)


def _evidence(*, signature: str = "skill", baseline: float = 0.5, history: tuple[float, ...] = ()):
    return UpdateEvidence(signature=signature, baseline_score=baseline, history=history)


def test_update_evidence_rejects_invalid_input() -> None:
    with pytest.raises(ValueError):
        UpdateEvidence(signature="", baseline_score=0.5)
    with pytest.raises(ValueError):
        UpdateEvidence(signature="skill", baseline_score=float("nan"))
    with pytest.raises(ValueError):
        UpdateEvidence(signature="skill", baseline_score=0.5, history=(float("inf"),))


def test_no_gate_always_accepts() -> None:
    decision = NoGate().decide(_evidence(baseline=1.0))
    assert decision.accepted is True
    assert decision.reason_code == "accepted_without_gate"
    assert NoGate().uses_candidate_outcome is False


def test_fixed_threshold_uses_the_measured_delta_and_is_marked_as_peeking() -> None:
    rule = FixedThreshold(0.003)
    assert rule.uses_candidate_outcome is True
    assert rule.decide_measured(measured_delta=0.01).accepted is True
    assert rule.decide_measured(measured_delta=0.003).accepted is False  # strictly greater
    assert rule.decide_measured(measured_delta=-0.05).accepted is False
    assert rule.decide_measured(measured_delta=-0.05).reason_code == "reverted_below_threshold"
    with pytest.raises(NotImplementedError):
        rule.decide(_evidence())


def test_m1_abstains_exactly_at_the_saturation_ceiling() -> None:
    rule = M1NoHeadroom()
    assert rule.uses_candidate_outcome is False
    below = rule.decide(_evidence(baseline=math.nextafter(SATURATION_CEILING, 0.0)))
    assert below.accepted is True and below.reason_code == "headroom_present"
    at = rule.decide(_evidence(baseline=SATURATION_CEILING))
    assert at.accepted is False and at.reason_code == "no_headroom_abstain"
    above = rule.decide(_evidence(baseline=1.2))
    assert above.accepted is False


def test_m2_falls_back_explicitly_when_history_is_thin() -> None:
    rule = M2CalibratedLCB(min_samples=3)
    thin = rule.decide(_evidence(history=(0.05, 0.05)))
    assert thin.accepted is True  # documented default
    assert thin.reason_code == "insufficient_history"
    assert thin.detail["n"] == 2.0
    strict = M2CalibratedLCB(min_samples=3, fallback_accepted=False)
    assert strict.decide(_evidence(history=(0.05, 0.05))).accepted is False


def test_m2_requires_at_least_two_samples_to_estimate_a_spread() -> None:
    with pytest.raises(ValueError):
        M2CalibratedLCB(min_samples=1)


def test_m2_lcb_arithmetic_matches_the_closed_form() -> None:
    history = (0.10, 0.12, 0.09, 0.11, 0.13)
    rule = M2CalibratedLCB(k=1.96, min_samples=3)
    decision = rule.decide(_evidence(history=history))
    expected_mean = statistics.fmean(history)
    expected_se = statistics.stdev(history) / math.sqrt(len(history))
    expected_lcb = expected_mean - 1.96 * expected_se
    assert decision.detail["mean"] == pytest.approx(expected_mean)
    assert decision.detail["lcb"] == pytest.approx(expected_lcb)
    assert decision.accepted is (expected_lcb > 0.0)


def _sample_with(mean: float, sd: float, n: int) -> tuple[float, ...]:
    """Build an n-point sample with the requested mean and sample stdev."""
    # Two points at mean +/- d, the rest at mean => var = 2 d^2 / (n - 1).
    d = sd * math.sqrt((n - 1) / 2)
    return (mean - d,) + (mean,) * (n - 2) + (mean + d,)


def test_m2_rejects_a_signature_whose_evidence_straddles_zero() -> None:
    """The frozen ``skill`` signature: mean +0.0463, sd 0.1180, n 24 -> LCB < 0."""
    history = _sample_with(mean=0.0463, sd=0.1180, n=24)
    assert statistics.fmean(history) == pytest.approx(0.0463, abs=1e-9)
    assert statistics.stdev(history) == pytest.approx(0.1180, abs=1e-9)
    decision = M2CalibratedLCB().decide(_evidence(signature="skill", history=history))
    assert decision.detail["lcb"] < 0
    assert decision.accepted is False


def test_reference_rules_expose_the_deployability_split() -> None:
    deployable = {rule.name for rule in reference_rules() if not rule.uses_candidate_outcome}
    peeking = {rule.name for rule in reference_rules() if rule.uses_candidate_outcome}
    assert deployable == {"no_gate", "m1_no_headroom", "m2_calibrated_lcb"}
    assert peeking == {"fixed_threshold"}
