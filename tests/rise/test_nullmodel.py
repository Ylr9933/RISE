"""What a small-n fit is worth, pinned with the case that motivated the module.

A three-point fit at r-squared 0.993 was reported as evidence for two rounds. Its
permutation p-value is 0.165. These tests exist so that cannot happen again silently.
"""
from __future__ import annotations

import pytest

from rise.measure.headroom import Observation
from rise.measure.nullmodel import fit_and_test, small_sample_null


def _obs(pairs, suite="S", system="X") -> list[Observation]:
    return [Observation(system, suite, f"m{i}", b, b + g, "fixture")
            for i, (b, g) in enumerate(pairs)]


def test_the_three_point_fit_that_was_mistaken_for_evidence_fails_its_null():
    """The exact case. ALFWorld's three models, baselines 53/76.9/83.6 and gains
    44/20.9/11.2 -- which give r-squared 0.993 and a slope of -1.04, and which are not
    distinguishable from a random pairing of the same values."""
    obs = _obs([(53.0, 44.0), (76.9, 20.9), (83.6, 11.2)], suite="ALFWorld")
    null = small_sample_null(obs)
    assert null.observed_r_squared == pytest.approx(0.993, abs=0.005)
    assert null.p_value > 0.05, (
        f"this fit was reported as evidence; its p-value is {null.p_value:.3f} and it "
        "must not pass"
    )
    assert not null.r_squared_is_meaningful
    assert "not evidence" in null.caveat


def test_the_null_is_wide_at_three_points():
    """Not a property of that particular fixture: at n=3 most of the r-squared range is
    reachable by shuffling, which is why a threshold tuned at n=20 is wrong here."""
    obs = _obs([(20.0, 30.0), (50.0, 5.0), (80.0, 25.0)])
    null = small_sample_null(obs)
    assert null.median > 0.15, f"median null r-squared was {null.median:.3f}"


def test_the_null_narrows_as_n_grows():
    """So the test cannot be a fixed threshold: what is impressive at n=3 is ordinary at
    n=30."""
    small = small_sample_null(_obs([(20.0, 30.0), (50.0, 5.0), (80.0, 25.0)]))
    import random
    rng = random.Random(0)
    big = small_sample_null(_obs([(20.0 + 3 * i, rng.uniform(0, 30))
                                  for i in range(30)]))
    assert big.median < small.median


def test_a_genuinely_linear_relationship_passes():
    """The test must not be so conservative that it rejects a real fit: thirty points
    lying exactly on gain = headroom should pass."""
    obs = _obs([(float(b), 100.0 - b) for b in range(0, 60, 2)])
    t = fit_and_test("perfect", obs)
    assert t.null.p_value < 0.05
    assert t.null.r_squared_is_meaningful
    assert t.qualifies


def test_the_single_entry_point_makes_the_null_unavoidable():
    """`fit_and_test` is the only way to obtain a signature, so a caller cannot take the
    r-squared without the null it must be read against."""
    t = fit_and_test("x", _obs([(20.0, 30.0), (50.0, 5.0), (80.0, 25.0)]))
    d = t.as_dict()
    assert "null" in d and "signature" in d
    assert d["null"]["observed_r_squared"] == pytest.approx(
        d["signature"]["r_squared"], abs=1e-9)


def test_fewer_than_three_points_yields_no_test_rather_than_a_pass():
    null = small_sample_null(_obs([(20.0, 30.0), (50.0, 5.0)]))
    assert not null.r_squared_is_meaningful
    assert "no fit to test" in null.caveat


def test_a_constant_series_is_reported_rather_than_fitted():
    """Every baseline identical means there is no regressor, and a fit would be
    undefined rather than zero."""
    null = small_sample_null(_obs([(50.0, 10.0), (50.0, 20.0), (50.0, 30.0)]))
    assert not null.r_squared_is_meaningful
    assert "constant" in null.caveat


def test_the_p_value_is_reproducible():
    """An unseeded permutation test is a number that changes between runs, which is
    exactly the kind of thing a reader cannot check."""
    obs = _obs([(20.0, 30.0), (50.0, 5.0), (80.0, 25.0), (90.0, 2.0)])
    assert small_sample_null(obs).p_value == small_sample_null(obs).p_value
