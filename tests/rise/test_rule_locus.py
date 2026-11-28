"""Tests for `rise.measure.rule_locus`.

Two things have to hold, and they are independent:

1. **The embedded constants are faithful.** ``COMPONENTS`` and ``OVERRIDES`` are
   copied quotes from RRSI. If either drifts from the subject, the measurement
   silently reports on a subject that does not exist. So when a checkout is
   available the values are re-read from the source; when it is not, those
   specific tests skip rather than pass by default.
2. **The classification behaves.** That part is tested against synthetic records
   built here, and runs whether or not RRSI is present -- otherwise the
   measurement would be untestable in exactly the environment where it is
   written.
"""

from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path

import pytest

from rise.measure.rule_locus import (
    COMPONENTS,
    OVERRIDES,
    PROVENANCE,
    Edit,
    Locus,
    classify,
    measure,
    measure_history,
    read_history,
)


def _repository_root() -> Path:
    """The RISE checkout, by looking for pyproject.toml rather than counting '..'."""
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "pyproject.toml").is_file():
            return candidate
    raise RuntimeError("no pyproject.toml above this test file")


def _rrsi_source() -> Path | None:
    """A pinned RRSI checkout, or None.

    Located from ``RISE_RRSI_SOURCE`` or as a sibling of this repository. RRSI is
    deliberately not vendored (docs/rise/rise_architecture.md), so absence is normal
    and skips the provenance tests rather than failing.
    """
    candidates = [
        os.environ.get("RISE_RRSI_SOURCE"),
        _repository_root().parent / "RRSI",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        root = Path(candidate)
        if (root / "rrsi" / "components.py").is_file():
            return root
    return None


SOURCE = _rrsi_source()
requires_source = pytest.mark.skipif(
    SOURCE is None,
    reason="no RRSI checkout found; set RISE_RRSI_SOURCE to verify the "
           "embedded constants against the subject's source",
)


# --------------------------------------------------------------- provenance --
@requires_source
def test_components_match_the_subject_vocabulary() -> None:
    """``K`` is copied from `rrsi/components.py`, not remembered."""
    tree = ast.parse((SOURCE / "rrsi" / "components.py").read_text(encoding="utf-8"))
    found = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                getattr(target, "id", None) == "K" for target in node.targets):
            found = ast.literal_eval(node.value)
    assert found is not None, "no `K = [...]` assignment in rrsi/components.py"
    assert tuple(found) == COMPONENTS


@requires_source
def test_overrides_match_the_subject_parameter_table() -> None:
    """``OVERRIDES`` is copied from `rrsi/rrsi.py`."""
    text = (SOURCE / "rrsi.py").read_text(encoding="utf-8")
    match = re.search(r"^OVERRIDES\s*=\s*(\[[^\]]*\])", text, re.M)
    assert match is not None, "no `OVERRIDES = [...]` assignment in rrsi.py"
    assert tuple(ast.literal_eval(match.group(1))) == OVERRIDES


@requires_source
def test_the_two_sets_are_disjoint() -> None:
    """The whole measurement rests on this, so it is asserted, not assumed.

    If a name ever appeared in both, "editing the search rules" would be
    expressible in the subject's own vocabulary and the report would change from
    *not admitted* to *admitted*.
    """
    assert set(COMPONENTS) & set(OVERRIDES) == set()


@requires_source
def test_the_subject_normalises_components_back_into_its_own_vocabulary() -> None:
    """Why an edit cannot escape `K` even in principle.

    `normalize()` returns a name from `K` on every path: a declared component is
    kept only when `has_evidence` confirms it (guarded by `d in K`), and
    otherwise `classify_diff` supplies one -- whose own fallback is the literal
    `"prompt"`. So no path yields a search-rule name.

    Asserted against the AST rather than against `ast.unparse` output: unparsing
    normalises quoting, so a string comparison here would be testing the
    unparser's style rather than the subject's behaviour. It failed exactly that
    way once.
    """
    tree = ast.parse((SOURCE / "rrsi" / "components.py").read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body
                 if isinstance(node, ast.FunctionDef)}

    normalize = functions.get("normalize")
    assert normalize is not None, "rrsi/components.py has no normalize()"

    # the declared tag survives only behind a membership test against K
    membership = [
        node for node in ast.walk(normalize)
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name)
        and node.left.id == "d"
        and any(isinstance(op, ast.In) for op in node.ops)
    ]
    assert membership, "normalize() no longer guards the declared tag with `d in K`"

    # and every literal it can return is drawn from K
    classify_diff = functions.get("classify_diff")
    assert classify_diff is not None, "rrsi/components.py has no classify_diff()"
    literals = {
        node.value.value for node in ast.walk(classify_diff)
        if isinstance(node, ast.Return)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }
    assert literals, "classify_diff() has no literal fallback return"
    assert literals <= set(COMPONENTS), (
        f"classify_diff() can return non-component values: {literals - set(COMPONENTS)}")


def test_provenance_names_the_pinned_commit() -> None:
    """Without a commit, the copied constants have no referent."""
    assert PROVENANCE["commit"] == "e4d1a7a"
    assert PROVENANCE["repository"].endswith("google-research/rrsi")


# ----------------------------------------------------------- classification --
def _edit(component: str | None, diff: str = "", **kwargs) -> Edit:
    record = {"component": component, "diff": diff, "delta_S": 0.01, "t": 1,
              "variant": "C1", "edit_id": "E1", "outcome": "ACCEPTED"}
    record.update(kwargs)
    return Edit.from_record(record)


@pytest.mark.parametrize("component", COMPONENTS)
def test_every_subject_component_is_search_space(component: str) -> None:
    """All nine of the subject's own component values are harness edits.

    `config` included: in this vocabulary it is the harness's configuration, and
    the subject's normalisation files every diff under `K`, so treating it as a
    search-rule edit would erase the gap the measurement exists to report.
    """
    assert classify(_edit(component, "+ x = 1")) is Locus.SEARCH_SPACE


def test_an_unmeasured_untagged_edit_is_unknown() -> None:
    assert classify(Edit.from_record({"t": 0})) is Locus.UNKNOWN


def test_a_diff_naming_a_search_rule_parameter_is_not_search_space() -> None:
    """The side door: a harness component claimed, a search rule touched.

    Whether the subject's evaluation would accept such an edit is a separate
    question; the measurement's job is to make it visible if one appears.
    """
    edit = _edit("config", "- delta = 0.017\n+ delta = 0.005\n")
    assert classify(edit) is Locus.SEARCH_RULES


@pytest.mark.parametrize("needle", [
    "delta = 0.005", "beta1=44.5", '"n_prune"', "'w_s'",
    '["b_max"]', "self.eval_parallel",
])
def test_override_reference_shapes_are_recognised(needle: str) -> None:
    assert classify(_edit("prompt", f"+ {needle}\n")) is Locus.SEARCH_RULES


def test_prose_about_a_parameter_is_not_an_edit_of_it() -> None:
    """The check must not fire on the hypothesis text that fills these traces.

    A proposer writing "the delta band is too tight" is describing a harness
    change, not editing the search rule, and counting it would inflate the one
    number the report is about.
    """
    edit = _edit("prompt", "+ # tighten the response to budget pressure\n")
    assert classify(edit) is Locus.SEARCH_SPACE
    prose = _edit("prompt", "+ note = 'delta band too tight'\n")
    assert classify(prose) is Locus.SEARCH_SPACE


# ------------------------------------------------------------------ report --
def test_the_report_denies_correctability_when_the_sets_are_disjoint() -> None:
    report = measure([])
    assert report.admits_search_rules is False
    assert report.as_dict()["editable_surface_size"] == len(COMPONENTS)
    assert report.as_dict()["search_rule_parameter_count"] == len(OVERRIDES)


def test_an_empty_trace_reports_none_rather_than_zero() -> None:
    """`None` and `0.0` are different claims and must not be conflated.

    `None` says the trace does not support a claim about where edits landed.
    `0.0` would say it does, and that none touched the search rules.
    """
    assert measure([]).search_rule_share is None


def test_measured_and_unmeasured_edits_are_counted_separately() -> None:
    records = [
        {"component": "prompt", "diff": "+ a", "delta_S": 0.02},
        {"component": "skill", "diff": "+ b", "delta_S": None},
        {"component": None, "diff": "", "delta_S": None},
    ]
    report = measure(records)
    assert report.total == 3
    assert report.measured_total == 1
    assert report.counts[Locus.SEARCH_SPACE] == 2
    assert report.counts[Locus.UNKNOWN] == 1
    assert report.search_rule_share == 0.0


def test_the_share_counts_only_measured_edits() -> None:
    records = [
        {"component": "prompt", "diff": "+ a", "delta_S": 0.02},
        {"component": "config", "diff": "+ delta = 1", "delta_S": 0.01},
        {"component": "skill", "diff": "+ b", "delta_S": None},
    ]
    report = measure(records)
    assert report.measured_total == 2
    assert report.search_rule_share == pytest.approx(0.5)


def test_the_report_serialises_to_plain_json_types() -> None:
    import json as _json

    payload = measure([{"component": "prompt", "diff": "+ a", "delta_S": 0.02}]).as_dict()
    assert _json.loads(_json.dumps(payload)) == payload


# ------------------------------------------------------------------ reading --
def test_read_history_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "history.jsonl"
    path.write_text('{"t": 0}\n\n{"t": 1}\n', encoding="utf-8")
    assert read_history(path) == [{"t": 0}, {"t": 1}]


def test_a_torn_final_line_is_dropped(tmp_path: Path) -> None:
    """RRSI appends incrementally, so a killed run leaves a partial last line.

    Dropping it reports on the edits that were recorded instead of refusing to
    run at all.
    """
    path = tmp_path / "history.jsonl"
    path.write_text('{"t": 0, "component": "prompt"}\n{"t": 1, "comp', encoding="utf-8")
    assert read_history(path) == [{"t": 0, "component": "prompt"}]


def test_a_malformed_non_final_line_raises(tmp_path: Path) -> None:
    """Only the tail is tolerated; anything earlier means the wrong file."""
    path = tmp_path / "history.jsonl"
    path.write_text('{"t": 0}\nnot json\n{"t": 2}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        read_history(path)


def test_a_missing_history_is_empty_not_an_error(tmp_path: Path) -> None:
    """A run that never started is a legitimate input for a read-only report."""
    assert read_history(tmp_path / "absent.jsonl") == []
    assert measure_history(tmp_path / "absent.jsonl").total == 0


def test_measure_history_reads_a_whole_file(tmp_path: Path) -> None:
    path = tmp_path / "history.jsonl"
    path.write_text(
        json.dumps({"component": "prompt", "diff": "+ a", "delta_S": 0.02}) + "\n" +
        json.dumps({"component": "memory", "diff": "+ b", "delta_S": 0.01}) + "\n",
        encoding="utf-8",
    )
    report = measure_history(path)
    assert report.total == 2
    assert report.search_rule_share == 0.0
