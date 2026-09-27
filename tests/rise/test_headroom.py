"""The headroom signature, and the design rule its own numbers force on it.

The finding these tests pin is methodological rather than substantive: the
discriminator works *within* a suite and almost not at all when pooled, so a study
built to use it has to be designed for within-suite variation. That is a concrete
requirement on the experiment, derived from published data, and it is not what any
of the surveyed papers did.
"""
from __future__ import annotations

import pytest

from rise.measure.headroom import (
    HARNESSX_SUITE_MEANS,
    HARNESSX_TABLE4,
    RRSI_TABLE3,
    Observation,
    fit,
)


def _obs(base: float, evolved: float, suite: str = "S", model: str = "m") -> Observation:
    return Observation(system="X", suite=suite, model=model,
                       baseline=base, evolved=evolved, source="fixture")


def test_a_perfect_completion_world_fits_a_slope_of_minus_one():
    """The ideal completion signature: gain equals remaining headroom.

    Every point gains exactly what was missing, so the fit must recover slope -1 and
    explain all of the variance. This is the fixture that says the estimator works
    before any claim is made about real data.
    """
    obs = [_obs(b, 100.0, suite=f"S{i}") for i, b in enumerate((10.0, 30.0, 50.0, 70.0, 90.0))]
    sig = fit(obs)
    assert sig.slope == pytest.approx(-1.0, abs=1e-9)
    assert sig.r_squared == pytest.approx(1.0, abs=1e-9)
    assert sig.headroom_is_sufficient


def test_a_world_with_no_headroom_effect_fits_flat():
    """Gains that do not care how much room there was must not produce a negative
    slope, or the discriminator would read completion into a flat process."""
    obs = [_obs(b, b + 12.0, suite=f"S{i}") for i, b in enumerate((10.0, 30.0, 50.0, 70.0, 90.0))]
    sig = fit(obs)
    assert abs(sig.slope) < 1e-9
    assert not sig.headroom_is_sufficient


def test_a_negative_slope_alone_is_not_enough():
    """The threshold is variance explained, not the sign of the slope.

    A compressed range produces a negative slope from noise alone, so a rule that
    accepted any negative slope would call almost everything completion. Here the
    slope is negative and most of the variance is unexplained, so the honest verdict
    is that the data cannot separate the readings.
    """
    obs = [_obs(b, b + gain, suite=f"S{i}")
           for i, (b, gain) in enumerate(zip((10.0, 30.0, 50.0, 70.0, 90.0),
                                            (20.0, 2.0, 25.0, 1.0, 18.0)))]
    sig = fit(obs)
    assert sig.slope < 0
    assert sig.r_squared < 0.5
    assert not sig.headroom_is_sufficient


def test_pooling_suites_destroys_the_signal():
    """The design rule, measured on the published table rather than asserted.

    Within ALFWorld alone, headroom explains essentially all of the variation in
    HarnessX's gains. Pooled across five suites it explains about a fifth. So the
    same data supports the completion reading strongly inside a suite and hardly at
    all across suites, and a study that pools has thrown the signal away.
    """
    alfworld = [o for o in HARNESSX_TABLE4 if o.suite == "ALFWorld"]
    within = fit(alfworld)
    pooled = fit(list(HARNESSX_TABLE4))

    assert within.r_squared > 0.9, (
        f"within ALFWorld, headroom should explain nearly everything; "
        f"r2={within.r_squared:.3f}"
    )
    assert pooled.r_squared < 0.3, (
        f"pooled across suites the same data should explain little; "
        f"r2={pooled.r_squared:.3f}"
    )
    assert within.r_squared > pooled.r_squared + 0.5, (
        "the gap between within-suite and pooled fit is the design rule; it should "
        "be large"
    )


def test_the_pooled_fit_reports_the_suite_confound():
    """A pooled slope is confounded with which suite each point came from, and the
    report must say so rather than presenting the number as a headroom effect."""
    sig = fit(list(HARNESSX_TABLE4))
    assert sig.n_suites == 5
    assert any("confounded" in c for c in sig.caveats), sig.caveats
    assert sig.slope_ci95[0] < sig.slope < sig.slope_ci95[1]


def test_suite_means_explain_less_than_the_points_they_summarise():
    """Aggregating to one point per suite removes the within-suite variation the
    discriminator needs, so the aggregate is *worse* evidence than the detail."""
    pooled = fit(list(HARNESSX_TABLE4))
    means = fit(list(HARNESSX_SUITE_MEANS))
    assert means.n == 5
    assert means.r_squared < pooled.r_squared


def test_a_single_suite_sample_is_flagged_as_such():
    """The cleanest available test is a within-suite multi-model sweep; a sample
    that already has that property should not carry the confound caveat."""
    obs = [_obs(b, b + (100 - b) * 0.4, suite="only")
           for b in (20.0, 40.0, 60.0, 80.0, 90.0)]
    sig = fit(obs)
    assert sig.n_suites == 1
    assert not any("confounded" in c for c in sig.caveats)
    assert sig.headroom_is_sufficient


def test_two_points_do_not_yield_a_slope():
    """RRSI's Table 3 is the closest published thing to a manipulation of headroom --
    one method, two policies, same suite -- and two points still cannot give a slope.
    Recording it and saying so is better than fitting a line through it.
    """
    sig = fit(list(RRSI_TABLE3))
    assert sig.n == 2
    assert any("too few points" in c for c in sig.caveats)
    assert sig.slope != sig.slope  # NaN


def test_an_empty_sample_is_not_silently_a_zero_slope():
    sig = fit([])
    assert sig.n == 0
    assert not sig.headroom_is_sufficient
    assert sig.caveats
