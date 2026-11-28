"""Published corpus reporting and unit-comparability checks."""
from __future__ import annotations

import json

import pytest
from pathlib import Path

from rise.measure.corpus import load_corpus, run
from rise.report.corpus import main


def test_the_corpus_is_the_size_it_claims():
    rows = load_corpus()
    assert len(rows) > 400, len(rows)
    assert len({r["system"] for r in rows}) > 50


def test_the_audit_can_find_the_bundled_corpus_from_another_directory(
    tmp_path: Path, monkeypatch, capsys,
):
    monkeypatch.chdir(tmp_path)
    assert main([]) == 0
    output = capsys.readouterr().out
    assert "rows 559" in output
    assert "NOT COMPARABLE" in output


def test_mixed_units_leave_claims_unresolved():
    result = run(draws=100)
    assert result.headroom_explains_the_gains is None
    assert result.temporal_prediction_holds is None
    assert result.unit_audit.unresolved > 0
    assert any("exploratory" in caveat for caveat in result.caveats)
    payload = result.as_dict()
    assert payload["headroom_explains_the_gains"] is None
    assert payload["temporal_prediction_holds"] is None
    assert not payload["unit_audit"]["comparable"]


def test_comparable_fraction_and_percentage_rows_are_normalized(tmp_path, monkeypatch):
    from rise.measure.units import DECLARED, Unit

    rows = []
    for year, baseline, evolved, unit in (
        (2023, 0.2, 0.4, Unit.FRACTION),
        (2024, 40, 50, Unit.PERCENT),
        (2025, 0.6, 0.7, Unit.FRACTION),
    ):
        source = str(year)
        monkeypatch.setitem(DECLARED, f"{source}|B|rate", unit)
        for index in range(5):
            rows.append({"system": str(index), "suite": "B", "benchmark": "B",
                         "model": "m", "source": source, "metric": "rate",
                         "year": year, "baseline": baseline, "evolved": evolved,
                         "pair_type": "seed_to_evolved", "evidence_tier": "primary_claim"})
    path = tmp_path / "pairs.json"
    path.write_text(json.dumps({"pairs": rows}))
    result = run(path, draws=100)
    assert result.unit_audit.comparable
    assert [year.mean_gain for year in result.by_year] == pytest.approx([20, 10, 10])
    assert isinstance(result.temporal_prediction_holds, bool)
    assert isinstance(result.headroom_explains_the_gains, bool)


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
    assert result.temporal_prediction_holds is None


def test_the_result_serialises():
    d = run().as_dict()
    assert d["n_pairs"] > 400
    assert len(d["by_year"]) >= 3
    assert "pooled_null" in d
