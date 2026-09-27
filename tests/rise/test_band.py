"""The two-regime description: better than a line, and not a mechanism.

Headroom fits at r-squared 0.000 yet the binned means are plainly structured. These
tests pin the replacement and, more importantly, pin the confounds that stop it being
read as a law.
"""
from __future__ import annotations

import pytest

from rise.measure.band import (
    CHANCE_BASELINE,
    WORKABLE_BAND,
    measure,
)
from rise.measure.corpus import load_corpus


def _row(baseline: float, gain: float, suite: str = "S") -> dict:
    return {"baseline": baseline, "evolved": baseline + gain, "suite": suite,
            "system": "X", "model": "m"}


def test_the_band_beats_a_line():
    """The claim the module exists for. A binary indicator for 'is the baseline workable'
    must out-explain a linear fit on the same rows."""
    rows = ([_row(b, 15.0) for b in range(15, 65, 5)]
            + [_row(1.0, 0.2), _row(0.5, 0.1), _row(95.0, 1.0), _row(98.0, 0.5)])
    r = measure(rows)
    assert r.r_squared_binary > r.r_squared_linear
    assert r.band_beats_a_line


def test_the_floor_is_visible_and_is_the_sharpest_evidence():
    rows = ([_row(b, 15.0) for b in range(20, 60, 5)]
            + [_row(b, 0.2) for b in (0.5, 1.0, 2.0, 3.0, 4.0)])
    r = measure(rows)
    assert r.mean_inside > r.mean_outside * 2
    assert r.fraction_moving_inside > r.fraction_moving_outside


def test_a_counterexample_to_the_floor_is_reported():
    """AIME 2025 starts near zero and gains anyway, so 'a low baseline means no gain' is
    false as stated, and the report must say so rather than let the floor read as a law."""
    rows = ([_row(b, 15.0) for b in range(20, 60, 5)]
            + [_row(0.0, 12.2, suite="AIME 2025"), _row(0.5, 0.2, suite="PAST-Bench")])
    r = measure(rows)
    assert any("falsifies" in c for c in r.caveats)
    assert any("AIME 2025" in c for c in r.caveats)


def test_the_benchmark_confound_is_reported_with_the_floor():
    """The low-baseline rows are dominated by a few benchmarks where the systems score at
    chance, so the floor is partly a property of which benchmarks those are."""
    rows = ([_row(b, 15.0) for b in range(20, 60, 5)]
            + [_row(0.5, 0.1, suite="PAST-Bench") for _ in range(6)]
            + [_row(0.6, 0.1, suite="PAST-Bench") for _ in range(6)])
    r = measure(rows)
    assert any("distinct benchmark" in c for c in r.caveats)
    assert any("partly a property" in c for c in r.caveats)


def test_the_boundaries_are_declared_descriptive_not_fitted():
    """Read off the binned means rather than estimated, and the report says so -- a
    threshold fitted to these rows would be a different claim."""
    r = measure([_row(b, 10.0) for b in (5.0, 30.0, 60.0, 90.0)])
    assert any("not an estimate of a threshold" in c for c in r.caveats)


def test_the_chance_floor_is_named():
    """A binary metric scores 0.5 by guessing, and a row there measures whether the task is
    reachable rather than how much a harness helped."""
    assert CHANCE_BASELINE == 5.0
    assert WORKABLE_BAND == (10.0, 70.0)


@pytest.mark.skipif(not __import__("pathlib").Path(
    "data/published/pairs_raw.json").is_file(),
    reason="corpus not present")
def test_the_corpus_reproduces_the_published_numbers():
    """The result as measured on the real corpus, asserted so it cannot drift."""
    r = measure(load_corpus())
    assert r.n_inside + r.n_outside == 559
    assert r.mean_inside > 2 * r.mean_outside
    assert r.fraction_moving_inside > 2 * r.fraction_moving_outside
    assert r.r_squared_linear < 0.01
    assert 0.05 < r.r_squared_binary < 0.3, r.r_squared_binary
    assert r.band_beats_a_line


def test_an_empty_sample_is_not_a_band_result():
    r = measure([])
    assert r.n_inside == 0
    assert not r.band_beats_a_line
    assert r.caveats
