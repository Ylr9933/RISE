"""Reading a headroom fit against two references instead of one fixed threshold.

The rule this replaces would have manufactured the paper's central claim. Its falsifying
clause reads a *low* r-squared as evidence that editing the machinery does something
headroom cannot explain -- but at the sample size the calibration pass produces, and at
the per-task noise an agent benchmark has, a run where completion is exactly true fails
`r-squared >= 0.5` more often than it passes. So the tests below are mostly about a rule
being able to name its own hypothesis, and about the difference between "not completion"
and "could not ask".
"""
from __future__ import annotations

import random

from rise.measure.headroom import Observation
from rise.measure.reference import (
    CEILING,
    HeadroomVerdict,
    read,
    references,
    render,
)

DRAWS = 2000


def _obs(baselines: list[float], gains: list[float]) -> list[Observation]:
    return [Observation(system="sim", suite="sim", model="sim", baseline=b,
                        evolved=b + g, source="simulated")
            for b, g in zip(baselines, gains)]


def _sim(n: int, *, sigma: float, truth: str, seed: int = 4,
         low: float = 10.0, high: float = 70.0) -> list[Observation]:
    rng = random.Random(seed)
    baselines = [rng.uniform(low, high) for _ in range(n)]
    if truth == "completion":
        gains = [CEILING - b for b in baselines]
    elif truth == "no relation":
        gains = [0.0 for _ in baselines]
    elif truth == "half":
        gains = [0.5 * (CEILING - b) for b in baselines]
    else:
        raise ValueError(truth)
    return _obs(baselines, [g + rng.gauss(0, sigma) for g in gains])


def test_it_names_completion_when_completion_is_true():
    reading = read(_sim(80, sigma=10, truth="completion"), draws=DRAWS)
    assert reading.verdict is HeadroomVerdict.COMPLETION


def test_it_names_no_relationship_when_there_is_none():
    """The direction the paper needs, and the one a naive noise estimate makes
    unreachable: if the completion line's own residual spread is used as the noise, the
    model under test absorbs its failure as noise and can never be rejected."""
    reading = read(_sim(80, sigma=10, truth="no relation"), draws=DRAWS)
    assert reading.verdict is HeadroomVerdict.NOT_COMPLETION
    assert reading.references_are_separated


def test_a_partial_relationship_is_its_own_reading_not_a_null():
    """Headroom present and insufficient is what the ladder calls unexplained: it is not
    the same claim as no relationship, and it is not a sample that failed to ask."""
    reading = read(_sim(80, sigma=10, truth="half"), draws=DRAWS)
    assert reading.verdict is HeadroomVerdict.PARTIAL
    assert "not a sufficient reading" in reading.reasoning


def test_the_fixed_threshold_would_call_true_completion_a_discovery():
    """The whole reason for this module. With a residual spread of 20 points the observed
    fit under *exact* completion lands below 0.5, and the old rule's falsifying clause
    would have reported that as the first evidence that editing the machinery does what
    headroom cannot explain."""
    reading = read(_sim(80, sigma=20, truth="completion"), draws=DRAWS)
    assert reading.observed_r_squared < 0.5
    assert not reading.reaches_the_fixed_threshold
    assert reading.verdict is HeadroomVerdict.COMPLETION
    assert reading.as_dict()["would_pass_fixed_threshold"] is False


def test_a_small_noisy_sample_is_unreadable_rather_than_either_answer():
    """At the sample size the corpus-calibrated band produces, the two models predict the
    same r-squared, so the fit cannot choose between them. Reporting that as a low fit --
    which is what a fixed threshold does -- is the error being fixed here."""
    reading = read(_sim(12, sigma=20, truth="completion"), draws=DRAWS)
    assert reading.verdict is HeadroomVerdict.UNREADABLE
    assert not reading.references_are_separated
    assert "not a null result" in reading.reasoning


def test_unreadable_is_not_the_same_reading_as_no_relationship():
    """A no-power sample and a refuted headroom account are different results, and the
    verdicts must not collapse: one licenses nothing, the other licenses the ladder's
    next rung."""
    small = read(_sim(12, sigma=20, truth="completion"), draws=DRAWS)
    separated = read(_sim(80, sigma=10, truth="no relation"), draws=DRAWS)
    assert small.verdict is HeadroomVerdict.UNREADABLE
    assert separated.verdict is HeadroomVerdict.NOT_COMPLETION
    assert small.verdict is not separated.verdict


def test_separation_recovers_as_the_sample_grows():
    """Pins the design requirement with a number: the headroom rung is unreadable at the
    n the band alone would suggest, so quiet tasks or more of them are needed."""
    noisy_small = read(_sim(12, sigma=20, truth="completion", seed=11), draws=DRAWS)
    noisy_large = read(_sim(60, sigma=20, truth="completion", seed=11), draws=DRAWS)
    assert not noisy_small.references_are_separated
    assert noisy_large.references_are_separated


def test_too_few_points_is_undefined_rather_than_a_verdict():
    reading = read(_obs([20.0, 40.0], [5.0, 3.0]), draws=DRAWS)
    assert reading.verdict is HeadroomVerdict.UNDEFINED
    assert "no fit to read" in reading.reasoning


def test_a_constant_series_is_undefined():
    reading = read(_obs([20.0, 30.0, 40.0], [1.0, 1.0, 1.0]), draws=DRAWS)
    assert reading.verdict is HeadroomVerdict.UNDEFINED


def test_the_noise_estimate_is_model_free():
    """Residuals are taken about the best-fitting line, not the completion line, so both
    hypotheses face the same noise and the slope difference decides. Measuring them about
    the completion line inflates the estimate exactly when completion is false."""
    assert references(_sim(40, sigma=15, truth="no relation"), draws=DRAWS) is not None
    _, _, noise_when_false = references(_sim(40, sigma=15, truth="no relation"),
                                        draws=DRAWS)
    _, _, noise_when_true = references(_sim(40, sigma=15, truth="completion"),
                                       draws=DRAWS)
    # Both are near the true 15-point spread, and neither is inflated by the predictor's
    # own range, which spans 30-90 points across the band.
    assert 8.0 < noise_when_false < 25.0
    assert 8.0 < noise_when_true < 25.0


def test_the_references_are_reproducible_from_their_seed():
    """A p-value that changes between runs is one a reader cannot check, so the seed is
    part of the interface."""
    observations = _sim(40, sigma=12, truth="half")
    first = read(observations, draws=DRAWS, seed=99)
    second = read(observations, draws=DRAWS, seed=99)
    assert first.as_dict() == second.as_dict()


def test_the_reading_survives_being_serialised_and_rendered():
    reading = read(_sim(80, sigma=10, truth="half"), draws=DRAWS)
    as_dict = reading.as_dict()
    assert as_dict["verdict"] == "partial"
    assert set(as_dict["permutation"]) == {"label", "median", "lo", "hi"}
    assert as_dict["references_are_separated"] is True

    text = render(reading)
    assert "headroom fit: partial" in text
    assert "permutation null" in text and "completion form" in text
    assert "r-squared >= 0.5 rule would have said" in text
