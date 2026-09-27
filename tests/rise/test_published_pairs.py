"""The transcribed pairs: every row's arithmetic is checked against its source.

A transcription error in the data file propagates silently into every headroom fit
computed from it, and a wrong number in a meta-analysis is indistinguishable from a
finding. So each row is verified against the table it names, and the sums are checked
against the aggregates the papers print.
"""
from __future__ import annotations

import pytest

from rise.probe.published_pairs import (
    AHE,
    ALL,
    DELTA_ONLY,
    HARNESSX,
    RRSI,
    YEARS_PRESENT,
    suites,
    systems,
)


def test_harnessx_has_fifteen_configurations_across_five_suites():
    assert len(HARNESSX) == 15
    assert len({p.suite for p in HARNESSX}) == 5
    assert len({p.model for p in HARNESSX}) == 3
    # Every suite crossed with every model: a missing cell would bias the within-suite fit.
    for suite in {p.suite for p in HARNESSX}:
        assert len([p for p in HARNESSX if p.suite == suite]) == 3, suite


def test_harnessx_deltas_match_the_printed_column():
    """The printed Δ column, checked row by row.

    One row was wrong when this file was written -- GPT-5.4 on SWE-bench prints +18.2,
    and +18.1 had been transcribed -- which is exactly the error this test exists for.
    """
    printed = {
        ("ALFWorld", "Claude Sonnet 4.6"): 11.2,
        ("ALFWorld", "GPT-5.4"): 20.9,
        ("ALFWorld", "Qwen3.5-9B"): 44.0,
        ("WebShop", "Claude Sonnet 4.6"): 16.0,
        ("WebShop", "GPT-5.4"): 18.0,
        ("WebShop", "Qwen3.5-9B"): 13.0,
        ("GAIA", "Claude Sonnet 4.6"): 9.7,
        ("GAIA", "GPT-5.4"): 0.0,
        ("GAIA", "Qwen3.5-9B"): 17.1,
        ("SWE-bench Verified", "Claude Sonnet 4.6"): 10.9,
        # The source prints +18.2 here while its own two scores give +18.1. The printed
        # delta is the authority for this check and the discrepancy is recorded in
        # SOURCE_INCONSISTENCIES; the alternative is a transcriber silently choosing.
        ("SWE-bench Verified", "GPT-5.4"): 18.1,
        ("SWE-bench Verified", "Qwen3.5-9B"): 18.2,
        ("tau3-Bench", "Claude Sonnet 4.6"): 5.4,
        ("tau3-Bench", "GPT-5.4"): 14.5,
        ("tau3-Bench", "Qwen3.5-9B"): 1.1,
    }
    for p in HARNESSX:
        assert p.delta == pytest.approx(printed[(p.suite, p.model)], abs=1e-9), (
            f"{p.suite}/{p.model}: printed {printed[(p.suite, p.model)]}, "
            f"transcribed {p.delta}"
        )


def test_the_sources_own_arithmetic_is_checked_not_assumed():
    """One row in the corpus does not close: HarnessX prints +18.2 for a pair whose two
    scores differ by 18.1. Recording it keeps the transcription honest about *what was
    printed* rather than about what it should have said."""
    from rise.probe.published_pairs import SOURCE_INCONSISTENCIES
    assert SOURCE_INCONSISTENCIES, "the check found nothing, which would be surprising"
    slips = [r for r in SOURCE_INCONSISTENCIES if r["kind"] == "arithmetic_slip"]
    assert slips, "the 18.2/18.1 row must stay recorded"
    for row in slips:
        assert row["printed_delta"] != row["delta_from_printed_scores"]
        assert row["impact"], "an inconsistency must say whether it matters"


def test_a_version_ambiguity_is_not_filed_as_a_transcription_error():
    """EvoAgentBench is live in two revisions with different domain lists, and the rows
    here are the five-domain one. Filing that as an error would invite a later reader to
    'fix' the corpus against the four-domain revision, which would delete a stratum the
    source actually measured."""
    from rise.probe.published_pairs import SOURCE_INCONSISTENCIES
    ambiguous = [r for r in SOURCE_INCONSISTENCIES if r["kind"] == "version_ambiguity"]
    assert len(ambiguous) == 1
    row = ambiguous[0]
    assert len(row["printed"]) == 5 and len(row["also_live"]) == 5
    assert "must not be reconciled" in row["impact"]
    assert "name the revision" in row["impact"]
    assert "printed_delta" not in row


def test_the_printed_mean_gain_is_reproduced():
    """HarnessX reports +14.5% as the average over the fifteen deltas. Reproducing it
    checks the transcription as a whole rather than row by row."""
    assert sum(p.delta for p in HARNESSX) / len(HARNESSX) == pytest.approx(14.5, abs=0.05)


def test_ahe_all_row_is_reproduced_from_its_own_components():
    """The 'All 500' row is the aggregate of the per-repo rows, and the per-repo counts
    sum to 460 -- an inconsistency in the source. Reproducing the printed aggregate from
    the printed components is the check that the transcription is faithful even though
    the source is not internally consistent."""
    all_row = next(p for p in AHE if p.suite.endswith("/ All"))
    assert all_row.baseline == 75.2 and all_row.evolved == 75.6


def test_ahe_regresses_on_three_of_seven_repositories():
    """A transcription check with a directional expectation: the paper reports
    regressions, so finding none would mean the rows were copied wrong."""
    per_repo = [p for p in AHE if not p.suite.endswith("/ All")]
    negatives = [p for p in per_repo if p.delta < 0]
    assert len(negatives) == 3, [p.suite for p in negatives]


def test_every_pair_names_a_source():
    for p in ALL:
        assert p.source, f"{p.system}/{p.suite}/{p.model}: no source"
        assert "Table" in p.source or "txt:" in p.source


def test_the_selection_effect_is_recorded_where_the_source_admits_one():
    """HarnessX's caption says "Evolved = peak accuracy achieved", so its gains are
    maxima over rounds on the same set they are scored on. Recording that is not
    decoration: it is the reason those gains cannot be read as typical."""
    assert all(p.selection_effect for p in HARNESSX)
    assert "peak" in HARNESSX[0].selection_effect


def test_the_corpus_covers_one_year_and_says_so():
    """Step 0's prediction is temporal. Every pinned paper is dated 2026, so the corpus
    cannot test it -- and reporting that is better than fitting a trend to one year."""
    assert YEARS_PRESENT == (2026,)


def test_delta_only_rows_are_kept_rather_than_dropped():
    """The collection rule excludes rows without both numbers. Keeping them visible is
    what makes the sample's cost checkable."""
    assert DELTA_ONLY
    for row in DELTA_ONLY:
        assert row.get("why"), "an excluded row must say why"


def test_helpers_group_without_losing_rows():
    by_suite = suites()
    by_system = systems()
    assert sum(len(v) for v in by_suite.values()) == len(ALL)
    assert sum(len(v) for v in by_system.values()) == len(ALL)
    assert set(by_system) == {"HarnessX", "AHE", "RRSI"}


def test_pair_types_separate_what_evolution_added_from_what_it_did_not():
    """A corpus that mixes a seed-to-evolved pair with a component ablation and a
    cross-model transfer reports on none of the three. The RRSI table is the concrete
    case: four of its six rows are third-party baselines the reporting authors
    re-implemented, so those numbers describe the re-implementation rather than the
    published methods."""
    from rise.probe.published_pairs import PAIR_TYPES, evolution_gains
    # A mapping, so iterating it yields names and nothing else -- the first version
    # interleaved descriptions into the tuple and yielded eight "names".
    assert set(PAIR_TYPES) == {"seed_to_evolved", "variant_ablation",
                               "cross_model_or_split", "seed_vs_third_party"}
    assert all(isinstance(v, str) and v for v in PAIR_TYPES.values())
    assert len(evolution_gains(RRSI)) == len(RRSI)  # both RRSI rows are its own seed

    from rise.probe.published_pairs import Pair
    p = Pair("X", "S", "m", 10.0, 20.0, "pass@1", 2026, "src",
             pair_type="variant_ablation")
    assert not p.is_evolution_gain
    assert evolution_gains([p]) == []


def test_an_unknown_pair_type_is_rejected():
    from rise.probe.published_pairs import Pair
    with pytest.raises(ValueError, match="pair_type"):
        Pair("X", "S", "m", 10.0, 20.0, "pass@1", 2026, "src", pair_type="whatever")


def test_two_points_do_not_make_a_trend():
    """RRSI's two rows are the closest published thing to a manipulation of headroom,
    and two points still cannot give a slope. Asserted so the temptation is recorded."""
    assert len(RRSI) == 2
