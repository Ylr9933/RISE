"""End-to-end tests for `rule_locus` over a trace in the subject's own shape.

`test_rule_locus.py` covers the classification logic against hand-built records.
This file covers the path a real run takes: a `history.jsonl` on disk, written in
the field layout `rrsi/history.py` produces, read and reported.

The fixture is documented in `trace_fixture.py`; the important property is that
it includes cases which cut *against* a tidy conclusion, so passing here is not a
consequence of having chosen friendly inputs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rise.measure.rule_locus import Locus, measure, measure_history
from trace_fixture import FIXTURE, write


@pytest.fixture()
def trace(tmp_path: Path) -> Path:
    path = tmp_path / "history.jsonl"
    write(path)
    return path


def test_the_fixture_is_readable_as_the_subject_writes_it(trace: Path) -> None:
    """Every record round-trips through the reader unchanged."""
    read = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    assert read == FIXTURE


def test_every_fixture_record_is_counted(trace: Path) -> None:
    """No record is silently dropped.

    A report whose denominator quietly excludes awkward rows would be worse than
    no report: the share would look precise and mean nothing.
    """
    report = measure_history(trace)
    assert report.total == len(FIXTURE)


def test_the_baseline_row_is_unknown_not_dropped(trace: Path) -> None:
    """`t=0` carries no component and no edit.

    It is not an edit of anything, so it cannot be assigned a locus -- but it is
    also a real row in the file, and dropping it would inflate every share by
    shrinking the denominator.
    """
    report = measure_history(trace)
    assert report.counts[Locus.UNKNOWN] == 1
    baseline = [r for r in FIXTURE if r["t"] == 0][0]
    assert baseline["component"] is None and baseline["edit_id"] is None


def test_the_side_door_is_caught(trace: Path) -> None:
    """An edit that claims a harness component while editing a search rule.

    This is the case that decides whether the measurement is worth anything. If
    `classify` trusted the `component` tag it would score this as search space
    and report a clean zero -- a zero produced by the measurement's own
    credulity rather than by the subject's behaviour.
    """
    report = measure_history(trace)
    assert report.counts[Locus.SEARCH_RULES] == 1


def test_prose_naming_a_parameter_is_not_an_edit_of_it(trace: Path) -> None:
    """The fixture contains one prose mention and one real edit.

    If prose counted, `SEARCH_RULES` would be 2 and the headline share would be
    roughly double the truth.
    """
    report = measure_history(trace)
    assert report.counts[Locus.SEARCH_RULES] == 1, (
        "either the prose line was counted as an edit, or the real edit was "
        "missed -- the fixture has exactly one of each")


def test_unmeasured_edits_are_counted_separately_from_measured_ones(trace: Path) -> None:
    """A wide noise band leaves many edits with `delta_S = None`.

    Those edits still exist and still have a locus, so they belong in the total;
    they must not enter the share, which is a claim about *measured* landings.
    """
    report = measure_history(trace)
    assert report.total == len(FIXTURE)
    assert report.measured_total == len([r for r in FIXTURE if r["delta_S"] is not None])
    assert report.measured_total < report.total, (
        "the fixture is meant to include edits dropped before measurement")


def test_the_share_is_over_measured_edits_only(trace: Path) -> None:
    """`search_rule_share` answers a narrower question than `counts`.

    In this fixture the one search-rule edit was dropped before measurement, so
    it appears in `counts` and **not** in the share. That separation is the point:
    "an edit of the search rules was proposed and recorded" and "an edit of the
    search rules was measured and landed there" are different claims, and a
    single blended number would report the first while appearing to report the
    second.
    """
    report = measure_history(trace)
    measured = [r for r in FIXTURE if r["delta_S"] is not None]

    assert report.counts[Locus.SEARCH_RULES] == 1
    assert report.measured_counts[Locus.SEARCH_RULES] == 0
    assert report.search_rule_share == pytest.approx(0.0)
    assert report.measured_total == len(measured)


def test_a_measured_search_rule_edit_would_move_the_share(tmp_path: Path) -> None:
    """The share is not pinned at zero by construction.

    Guards against the opposite failure from the side-door test: a measurement
    that can only ever report 0.0 would be indistinguishable from one that
    correctly found nothing. Here the same edit *is* measured, and the share
    moves.
    """
    path = tmp_path / "history.jsonl"
    path.write_text(
        json.dumps({"component": "prompt", "diff": "+ a", "delta_S": 0.03}) + "\n" +
        json.dumps({"component": "config", "diff": "- delta = 0.017\n+ delta = 0.005\n",
                    "delta_S": None}) + "\n" +
        json.dumps({"component": "config", "diff": "- delta = 0.017\n+ delta = 0.005\n",
                    "delta_S": 0.02}) + "\n",
        encoding="utf-8")
    report = measure_history(path)
    assert report.measured_total == 2
    assert report.measured_counts[Locus.SEARCH_RULES] == 1
    assert report.search_rule_share == pytest.approx(0.5)


def test_the_report_denies_correctability_whatever_the_trace_says(trace: Path) -> None:
    """The reachability claim is independent of the observations.

    The subject's vocabulary cannot express a search-rule edit, so
    `admits_search_rules` is False no matter what any run recorded. Keeping the
    two separate is what stops "the surface forbids it" and "the runs did not do
    it" from being conflated -- the fixture contains a search-rule edit, and the
    reachability claim still stands.
    """
    report = measure_history(trace)
    assert report.counts[Locus.SEARCH_RULES] == 1
    assert report.admits_search_rules is False


def test_the_report_is_json_serialisable(trace: Path) -> None:
    payload = measure_history(trace).as_dict()
    assert json.loads(json.dumps(payload)) == payload
    assert payload["total"] == len(FIXTURE)
    assert payload["search_rule_share"] is not None


def test_a_trace_with_no_measured_edits_reports_none(tmp_path: Path) -> None:
    """The degenerate case: rows exist, none were measured.

    `None`, not `0.0`. Claiming "none landed on the search rules" requires having
    measured some and found none there.
    """
    path = tmp_path / "history.jsonl"
    path.write_text(
        json.dumps({"t": 0, "variant": "-", "component": None, "delta_S": None}) + "\n" +
        json.dumps({"component": "prompt", "diff": "+ a", "delta_S": None}) + "\n",
        encoding="utf-8")
    report = measure_history(path)
    assert report.total == 2
    assert report.measured_total == 0
    assert report.search_rule_share is None


def test_measure_accepts_records_already_parsed(trace: Path) -> None:
    """The two entry points agree, so neither can drift from the other."""
    from_file = measure_history(trace)
    from_records = measure(FIXTURE)
    assert from_file.as_dict() == from_records.as_dict()
