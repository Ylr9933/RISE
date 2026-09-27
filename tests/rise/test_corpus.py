"""The corpus-wide result, including the two claims it refutes.

Both of the framework's empirical predictions were made from a 25-pair sample and both
fail here. The tests assert the failures rather than the hopes, so a later change that
makes them look better has to be a change in the data or the method and not a relaxed
assertion.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rise.measure.corpus import CORPUS, load_corpus, run

pytestmark = pytest.mark.skipif(
    not Path(CORPUS).is_file(),
    reason="the published-pairs corpus is not present",
)


def test_the_corpus_is_the_size_it_claims():
    rows = load_corpus()
    assert len(rows) > 400, len(rows)
    assert len({r["system"] for r in rows}) > 50


def test_headroom_does_not_explain_the_gains_at_corpus_scale():
    """The first refuted claim.

    From 25 pairs the within-benchmark fit looked like 0.993. On 559 it is 0.000, and the
    small-sample work that produced the earlier figure has its own permutation p-value of
    0.165 -- three points can reach 0.99 by shuffling, which is what happened.
    """
    result = run()
    assert result.pooled_r_squared < 0.1, result.pooled_r_squared
    assert not result.headroom_explains_the_gains


def test_the_temporal_prediction_does_not_hold():
    """The second refuted claim, and the more consequential one.

    If completion draws on a finite source, later years should gain less and their gains
    should approach being nothing but headroom. Neither happens: the slope alternates sign
    and the mean gain is flat across three years to within a point.
    """
    result = run()
    assert not result.temporal_prediction_holds
    means = [y.mean_gain for y in result.by_year]
    assert max(means) - min(means) < 1.5, (
        f"the mean gain is supposed to be falling; it spans {means}"
    )


def test_a_real_effect_is_detectable_and_still_too_small_to_carry_the_reading():
    """The distinction the whole module turns on.

    For 2025 the slope is negative at p below 0.001 -- the permutation test is calibrated,
    checked separately -- while explaining 12.6% of the variance. Detectable is not the
    same as sufficient, and the headroom criterion asks for most of the variance.
    """
    result = run()
    y2025 = next(y for y in result.by_year if y.year == 2025)
    assert y2025.slope < 0
    assert y2025.p_value < 0.01
    assert y2025.r_squared < 0.3, (
        "if this ever exceeds the sufficiency threshold the first refuted claim needs "
        "restating"
    )


def test_the_negative_re_evaluation_tier_is_excluded_by_default():
    """Pooling a re-evaluation with the claim it re-evaluates would average a result with
    its own refutation."""
    default = load_corpus()
    everything = load_corpus(primary_only=False)
    assert len(everything) > len(default)
    assert all(r["evidence_tier"] == "primary_claim" for r in default)


def test_pair_types_other_than_evolution_gains_are_excluded():
    """Variant ablations and third-party baselines answer different questions, and RRSI's
    Table 1 rows for prior methods describe the reporting authors' re-implementations."""
    rows = load_corpus()
    assert all(r["pair_type"] == "seed_to_evolved" for r in rows)


def test_the_composition_caveat_is_emitted():
    """Ten pairs from two systems in 2023 against 316 from eighty in 2026: a per-year
    number is a different population rather than a point on a series, and the report must
    say so before anyone reads the year column as a trend."""
    result = run()
    assert any("order of magnitude" in c for c in result.caveats)
    assert any("dominated by whichever system" in c for c in result.caveats)


def test_a_missing_corpus_is_an_empty_result_not_a_crash(tmp_path: Path):
    empty = tmp_path / "none.json"
    empty.write_text(json.dumps({"pairs": []}))
    result = run(empty)
    assert result.n_pairs == 0
    assert result.caveats
    assert not result.temporal_prediction_holds


def test_the_result_serialises():
    d = run().as_dict()
    assert d["n_pairs"] > 400
    assert len(d["by_year"]) >= 3
    assert "pooled_null" in d
