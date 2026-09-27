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
from rise.measure import units as rise_units


def _row(baseline: float, gain: float, suite: str = "S") -> dict:
    """A row on a declared percentage scale.

    The unit has to be declared because `measure` refuses mixed rows, and that refusal is
    the point of `measure.units`: these tests check the band *mechanism*, which is sound on
    rows whose unit is known, and they must not silently re-assert the corpus finding that
    depended on rows whose unit was not.
    """
    row = {"baseline": baseline, "evolved": baseline + gain, "suite": suite,
           "system": "X", "model": "m", "source": "synthetic", "benchmark": suite,
           "metric": "pass rate (%)"}
    rise_units.DECLARED[_key(row)] = rise_units.Unit.PERCENT
    return row


def _key(row: dict) -> str:
    return f"{row['source']}|{row['benchmark']}|{row['metric']}"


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
def test_the_corpus_is_refused_because_its_baselines_have_no_recorded_unit():
    """This test used to assert the band finding on the real corpus. It now asserts the
    opposite, and the change is the finding.

    164 of 995 rows sit on a 0-1 scale, 95 declare nothing, and 7 are not rates at all --
    and the band comparison is in per cent. So the old result measured the corpus's
    recording convention. Re-running it with a text-derived rescaling gives an out-of-band
    mean of +44.44 points, which is not credible, so neither version can be quoted."""
    r = measure(load_corpus())
    assert r.n_inside == 0 and r.n_outside == 0, "the comparison must not run"
    assert r.caveats, "and it must say why"
    assert "do not declare a unit" in r.caveats[0]
    assert not r.band_beats_a_line


def test_the_corpus_audit_counts_the_rows_that_cannot_enter_the_comparison():
    """The counts behind the withdrawal, so they cannot drift either."""
    audit = rise_units.audit(load_corpus())
    assert audit.total == 559
    assert not audit.comparable
    assert audit.unresolved > 300
    assert audit.other >= 5, ("rows measured in runtime, tokens or an unbounded reward must "
                              "be declared non-rates and excluded, not rescaled")


def test_a_text_derived_unit_would_be_wrong_in_both_directions():
    """Why the audit is a person reading each source rather than a parser. `(0-100)`
    contains `0-1`, and `F1` is a fraction on one row and a percentage on the next, so a
    substring rule misreads rows both ways -- and a rescaling that is wrong in both
    directions cannot be repaired by being careful."""
    assert rise_units.unit_of({"source": "s", "benchmark": "b",
                               "metric": "nine-benchmark average score (0-100)"
                               }) is rise_units.Unit.UNDECLARED
    assert rise_units.unit_of({"source": "s", "benchmark": "b", "metric": "answer F1"
                               }) is rise_units.Unit.UNDECLARED


def test_an_empty_sample_is_not_a_band_result():
    r = measure([])
    assert r.n_inside == 0
    assert not r.band_beats_a_line
    assert r.caveats
