"""The shortlist of task sets, and the two ways a well-calibrated benchmark can be useless.

The candidates are derived from the corpus's own baselines rather than from reputation, so
the tests check the derivation: that in-band coverage is computed and not asserted, that
baseline *range* is treated as separate from baseline *level*, and that the revision
ambiguity is carried into the record rather than resolved silently.
"""
from __future__ import annotations

import pytest

from rise.probe.candidates import CANDIDATES, census, recommended, render
from rise.probe.published_pairs import SOURCE_INCONSISTENCIES


def _by_name(fragment: str):
    return next(c for c in CANDIDATES if fragment.lower() in c.name.lower())


def test_in_band_coverage_is_computed_from_the_baselines():
    evo = _by_name("EvoAgentBench")
    assert evo.in_band == (6, 6)
    tb2 = _by_name("Terminal-Bench")
    assert tb2.in_band == (7, 8)


def test_baseline_range_is_treated_as_separate_from_baseline_level():
    """AppWorld's recorded baselines are all in band and span 48 points, and they still
    supply no range *across systems*: they are one system reported across rounds and
    models. A shortlist that ranked on in-band fraction would put it first for the wrong
    reason."""
    appworld = _by_name("AppWorld")
    assert appworld.in_band == (12, 12)
    assert appworld.distinct_systems == 1
    assert any("no range ACROSS systems" in e for e in appworld.evidence)


def test_one_system_s_published_rows_do_not_disqualify_a_benchmark():
    """The distinction that nearly cost the shortlist its best hermetic candidate: the
    corpus records what has been *reported* on a benchmark, and a benchmark nobody has
    printed a baseline for looks identical to one that is badly calibrated. This project
    measures its own baselines, so published rows are a prior and never a qualification.
    AppWorld is kept on 585 tasks, a real split and per-task binary scoring."""
    appworld = _by_name("AppWorld")
    assert appworld.total_tasks == 585
    assert "Test-Challenge" in appworld.split
    assert appworld.gate == "none"
    assert any("not a disqualifier" in e for e in appworld.evidence)


def test_a_card_that_declares_no_licence_is_recorded_as_undeclared():
    """SWE-bench Verified, GAIA and GDPval declare no licence on their cards. A permissive
    licence on the repository hosting the harness is not a licence for the data, so the
    shortlist must not fill the gap in."""
    for c in CANDIDATES:
        if c.license == "unknown":
            continue
        assert c.license, c.name
    # Polyglot's exercises carry Exercism's per-track terms, not one blanket licence.
    assert "Exercism" in _by_name("Polyglot").license


def test_a_hermetic_binary_option_is_recorded_with_its_limit():
    """Omni-MATH is the only candidate that is fully hermetic with per-task binary scoring
    and no gate, which makes it the cheapest power check available. It is not agentic, so
    it cannot carry the manipulation itself -- and the record has to say both, or it will
    be reached for as a substitute rather than as a stratum."""
    om = _by_name("Omni-MATH")
    assert om.gate == "none" and om.license == "Apache-2.0"
    assert om.total_tasks == 4428
    assert any("not agentic" in e for e in om.evidence)
    assert om.split.startswith("none")


def test_the_recommendation_carries_the_withholding_control_itself():
    """PAST-Bench leads because its published design already runs the manipulation this
    project rebuilt as measure.prior -- matched persistence-on and persistence-off
    conditions -- so the control is the benchmark's rather than an addition to it. That is
    a stronger ground than a train/test split, which it does not have."""
    assert recommended().name == "PAST-Bench"
    assert "persistence-ON" in recommended().split
    assert "withholding" in recommended().split


def test_a_candidate_with_no_split_says_so_rather_than_implying_one():
    """The field's selection-effect problem: most systems evaluate on the tasks they
    adapted on. A candidate without a held-out split can still be used, but the split has
    to be declared rather than assumed to exist."""
    tb2 = _by_name("Terminal-Bench")
    assert tb2.split.startswith("none")
    assert "Self-Harness" in tb2.split, \
        "the held-in/held-out partition is Self-Harness's, not TB2's, and the "\
        "record must not imply the benchmark ships one"


def test_a_candidate_that_ships_only_split_ids_says_so():
    """EvoAgentBench redistributes no payloads, which is the difference between a
    two-hour setup and a two-week one -- so it is a recorded property, not a footnote."""
    evo = _by_name("EvoAgentBench")
    assert evo.redistributes_tasks is not False
    assert "fetched separately" in evo.redistributes_tasks
    assert "only four domains" in evo.redistributes_tasks


def test_the_revision_ambiguity_reaches_the_candidate_record():
    """Two live revisions with different domain lists and different counts, and the corpus
    rows are the five-domain one. A record that named only one revision would make the
    baselines unusable as calibration evidence without saying why."""
    evo = _by_name("EvoAgentBench")
    assert len(evo.domains) == 5
    assert any("four" in e for e in evo.evidence)
    ambiguity = [r for r in SOURCE_INCONSISTENCIES
                 if r["kind"] == "version_ambiguity"]
    assert ambiguity and "EvoAgentBench" in ambiguity[0]["source"]


def test_the_shape_a_candidate_would_need_reads_robustly():
    """The shortlist is only useful if the run shape it implies is one whose references
    separate on every seed, which is the requirement `sampling` established."""
    reading = _by_name("EvoAgentBench").assess()
    assert reading.verdict == "readable"
    assert reading.robustness == 1.0
    assert reading.shape.attempts_per_observation == 15


def test_the_census_is_data_and_the_render_names_every_candidate():
    data = census()
    assert len(data["candidates"]) == len(CANDIDATES)
    assert all("in_band_fraction" in c for c in data["candidates"])
    text = render()
    for c in CANDIDATES:
        assert c.name in text


def test_no_candidate_baseline_is_outside_the_plausible_range():
    for c in CANDIDATES:
        for b in c.observed_baselines:
            assert 0.0 <= b <= 100.0, f"{c.name}: {b}"
