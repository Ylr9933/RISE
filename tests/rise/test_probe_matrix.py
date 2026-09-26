"""The probe matrix, and the negative result it produces.

These tests pin the *measurement*, not a hoped-for finding. The finding is
currently negative and that is asserted deliberately: a future change that makes
the matrix look richer must be a real change in the probe set or in the
mechanisms, not a test that was quietly relaxed.
"""
from __future__ import annotations

import pytest

from rise.measure.axes import analyse
from rise.probe.matrix import HISTORY_BUDGET_CHARS, measure
from rise.probe.tasks import FAMILIES, build_all, facts_retained


def test_the_families_are_the_designed_set():
    """Each family exists to separate something specific; a family that duplicates
    another's role adds a row of the matrix and no information."""
    assert set(FAMILIES) == {
        "selective_recall",          # middle content, gist enough
        "procedural_continuity",     # middle content, state rather than prose
        "volume_tolerance",          # a large irrelevant middle
        "verbatim_precision",        # middle value that must survive exactly
        "order_reconstruction",      # verbatim tail
        "late_binding",              # control: nothing to recover
    }


def test_the_base_harness_destroys_nothing():
    """The reference point. If this moves, every response below is measured
    against a moving baseline."""
    for task in build_all():
        assert facts_retained(task.history, task.facts) == 1.0, task.task_id


def test_every_fact_is_actually_present_before_compression():
    """A fact that was never in the history would register as destroyed by every
    mechanism and flatten the matrix toward a spurious agreement."""
    for task in build_all():
        blob = "\n".join(m.get("content", "") for m in task.history)
        for fact in task.facts:
            assert fact in blob, f"{task.task_id}: planted fact {fact!r} is absent"


def test_compression_actually_fires_on_every_task():
    """An unfired mechanism reports zero destruction and reads as harmless.

    This is the check that makes the budget honest: the probe is only meaningful if
    the mechanisms are actually exercised, so ``measure`` raises rather than
    quietly producing a null row.
    """
    result = measure()
    assert result.mechanisms, "no mechanisms were measured"
    # measure() raises on an unfired mechanism, so reaching here is the assertion.
    assert HISTORY_BUDGET_CHARS > 0


def test_the_control_family_moves_under_no_mechanism():
    """`late_binding` plants everything in the tail, which every mechanism keeps.

    A mechanism that changes this family is perturbing the harness rather than
    preserving information, and that would show up as an axis with no mechanism
    behind it.
    """
    result = measure()
    for name in result.mechanisms:
        assert result.rows[name]["late_binding"] == 0.0, (
            f"{name} moved the control family by {result.rows[name]['late_binding']}"
        )


def test_the_matrix_is_rank_one_and_that_is_the_current_finding():
    """The result, asserted so it cannot drift unnoticed.

    On this probe set the compression mechanisms do not span independent axes. They
    are operating points on a single quantity -- how faithfully the compressed
    middle survives -- and the analysis reports one axis, which is the analysis
    working rather than failing. In particular this is the same collapse the
    dictionary is built to detect in the *published* vocabularies: RRSI's nine
    component labels include four context-ish ones, and on this evidence they are
    one axis, not four.

    Two things would legitimately raise this number, and neither has been done:
    a mechanism that trades fidelity for something *else* (order, latency,
    determinism) rather than for less fidelity, and a task whose outcome depends on
    a property a string-survival measure cannot see.
    """
    report = analyse(measure().as_rise_matrix())
    assert report.n_axes == 1, (
        f"the probe set now spans {report.n_axes} axes; if that is a real change in "
        "the mechanisms or the tasks, update this test and say what separates them"
    )


def test_the_matrix_reports_the_destroyed_fraction_not_a_score():
    """Responses are ``retained - 1``, so the base is exactly 0 and every
    mechanism is <= 0. A positive response would mean a mechanism added
    information, which no compression scheme can do."""
    result = measure()
    for name, row in result.rows.items():
        for task, value in row.items():
            assert -1.0 <= value <= 0.0, f"{name}/{task}: response {value} out of range"
        if name == "base":
            assert all(v == 0.0 for v in row.values())


def test_a_task_with_no_facts_scores_zero_rather_than_dividing_by_zero():
    assert facts_retained([{"role": "user", "content": "x"}], ()) == 0.0
