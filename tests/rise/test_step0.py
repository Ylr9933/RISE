"""Step 0's result, and the asymmetry in it that must not be flattened.

Two findings, different in kind: pooling destroys a signal that is present within
benchmarks, and "headroom dominates" is not universal. Both are asserted, because a
summary that reported only the first would be overclaiming and one that reported only the
second would miss the design rule.
"""
from __future__ import annotations

import pytest

from rise.measure.step0 import run
from rise.probe.published_pairs import ALL, HARNESSX


def test_the_pooled_fit_decides_nothing():
    """The form a meta-analysis naturally takes, and the only one available to a reader
    comparing papers across publications."""
    s = run()
    assert s.pooled is not None
    assert s.pooled.n == len(ALL)
    assert not s.pooled.headroom_is_sufficient, (
        "the pooled fit is supposed to be undecidable; if it became decidable the design "
        "rule claim below would need restating"
    )


def test_the_within_benchmark_fits_are_much_stronger():
    """The design rule, on real numbers rather than on one paper's table."""
    s = run()
    assert s.n_supporting_headroom == 4, (
        f"expected four of the five benchmark sweeps to support headroom, got "
        f"{s.n_supporting_headroom}/{len(s.within_benchmark)}"
    )
    assert len(s.within_benchmark) == 5, (
        "only genuine sweeps belong in this list; a one-point group has no slope and "
        "listing it would turn 4-of-5 into 4-of-14"
    )
    alfworld = dict(s.within_benchmark)["ALFWorld"]
    assert alfworld.r_squared > 0.95


def test_pooling_is_what_hides_the_signal():
    """Stated as a comparison rather than a threshold: the split fits decide most of the
    variance while the pooled fit decides none, so pooling is the cause."""
    s = run()
    assert s.pooling_hides_the_signal
    assert not s.pooled.headroom_is_sufficient


def test_the_reading_is_not_universal_and_the_exception_is_recorded():
    """WebShop runs the other way. Reporting 'headroom explains the gains' without that
    would be overclaiming from four fits out of five."""
    s = run()
    assert s.n_opposite_sign >= 1
    assert any("positive slope" in c for c in s.caveats)
    assert any("property of a family of results" in c for c in s.caveats)


def test_the_temporal_prediction_is_refused_rather_than_fitted():
    """One year cannot carry a trend, and the module says so instead of drawing a line
    through a single date."""
    s = run()
    assert len(s.years) == 1
    assert any("cannot be tested here at all" in c for c in s.caveats)


def test_a_system_level_fit_is_reported_separately_from_a_benchmark_level_one():
    """AHE's rows vary by repository, not by headroom, so its within-system fit should be
    weak -- and keeping it separate from the benchmark fits is what shows that the
    headroom reading is about benchmark sweeps rather than about the field."""
    s = run()
    by_system = dict(s.within_system)
    assert "AHE" in by_system
    assert by_system["AHE"].r_squared < 0.5
    assert "HarnessX" in by_system


def test_the_result_is_serialisable():
    d = run().as_dict()
    assert d["years"] == [2026]
    assert d["pooled"]["n"] == len(ALL)
    assert d["within_benchmark"]
    assert d["caveats"]
