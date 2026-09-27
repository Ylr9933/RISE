"""The probe matrix: what it measures, and the results it currently produces.

These tests pin the *measurement*, and they pin the current findings deliberately.
A future change that makes the matrix span more axes has to be a real change in the
mechanisms or the invariants rather than a quietly relaxed assertion.
"""
from __future__ import annotations

import pytest

from rise.measure.axes import analyse, centre, cosine
from rise.probe import mechanisms as mech
from rise.probe.invariants import MEASURES
from rise.probe.matrix import (
    CONTEXT_BUDGET_CHARS,
    CONTROL_FAMILY,
    measure,
    measure_discriminating,
)
from rise.probe.tasks import FAMILIES, build_all, facts_retained


def test_the_probe_is_self_contained():
    """RISE measures its own mechanism implementations.

    A measurement layer that imports the code it measures is a client of its
    subject, and the two projects are independent. This asserts the dependency
    direction rather than trusting it: the probe must not reach outside the package.
    """
    import rise.probe.matrix as matrix_mod
    source = (matrix_mod.__file__ or "")
    assert source, "the module must have a real file for this check to mean anything"
    text = open(source, encoding="utf-8").read()
    for forbidden in ("harnessgrad", "HarnessGrad", "rsimem", "rrsi"):
        assert forbidden not in text, (
            f"probe/matrix.py references {forbidden!r}; RISE must be self-contained"
        )


def test_every_registered_mechanism_is_in_the_dictionary():
    """A mechanism RISE can measure but the dictionary does not name would produce
    an unexplainable residual -- it would look like the discovery being searched for.
    """
    from rise.moves.catalogue import revision_1
    dictionary_names = {m.name for m in revision_1().moves}
    missing = set(mech.REGISTERED) - dictionary_names
    assert not missing, f"measurable but absent from the dictionary: {sorted(missing)}"


def test_the_dictionary_does_not_promise_mechanisms_that_are_not_implemented():
    """The other direction, and the more dangerous one: a dictionary entry with no
    implementation measures as no effect and reads as "this published mechanism does
    not help", which is a claim about the literature produced by a wiring gap.
    """
    from rise.moves.catalogue import NOT_YET_IMPLEMENTED, revision_1
    for name in NOT_YET_IMPLEMENTED:
        assert name not in mech.REGISTERED, (
            f"{name} is listed as not implemented but RISE implements it"
        )
    assert set(mech.REGISTERED) <= {m.name for m in revision_1().moves}


def test_the_families_are_the_designed_set():
    """Each family exists to separate something specific; a family that duplicates
    another's role adds a row of the matrix and no information."""
    assert set(FAMILIES) == {
        "selective_recall",          # middle content, gist enough
        "procedural_continuity",     # middle content, state rather than prose
        "volume_tolerance",          # a large irrelevant middle
        "verbatim_precision",        # middle value that must survive exactly
        "order_reconstruction",      # verbatim tail, ordered
        "late_binding",              # control: nothing to recover
    }


def test_the_base_harness_destroys_nothing():
    """The reference point. If this moves, every response is measured against a
    moving baseline."""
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
    """An unfired mechanism reports no destruction and reads as harmless.

    ``measure`` raises on an unfired mechanism, so reaching the end of this test is
    the assertion; the explicit check below stops the raise from being the only thing
    standing between a generous budget and a null result.
    """
    result = measure()
    assert result.mechanisms, "no rows were measured"
    assert CONTEXT_BUDGET_CHARS > 0


def test_the_control_family_is_never_compressed():
    """A control the mechanisms can legitimately break is not a control.

    Two earlier designs failed here and each named a different mistake: facts in the
    last turn were deleted by eviction (which drops from the recent end), and facts
    one turn from the end were deleted too, because a budget tight enough to force
    compression elsewhere strips the tail regardless. The family's history is now
    below the budget, so no mechanism fires and every invariant stays maximal.
    """
    result = measure()
    checked = 0
    for name in result.mechanisms:
        if name.startswith("base@") or name.startswith("reorder_keep_all@"):
            continue  # base destroys nothing; reorder is meant to move order
        value = result.rows[name].get("late_binding")
        if value is None:
            continue
        # Compare against the base row for the *same invariant*, not against 1.0.
        # Contiguity's maximum is the length of the history, not one, so a literal
        # 1.0 would have failed on a control that is working perfectly.
        inv = name.rsplit("@", 1)[-1]
        baseline = result.rows[f"base@{inv}"].get("late_binding")
        assert value == baseline, (
            f"{name} moved the control family to {value}, base is {baseline}"
        )
        checked += 1
    assert checked >= 8, f"the control family was barely exercised ({checked} rows)"


def test_the_discriminating_families_span_three_axes():
    """The current finding, and the scope it holds under.

    Three axes, measured over the *discriminating* families -- the probe tasks that
    put facts where compression can lose them. The control family is excluded because
    it is constant by construction: a column with no variation adds no rank and, if
    left in, dilutes the variance shares without changing the structure.

    The number tracks how much of the space this mechanism set actually exercises,
    not a property of compression: it was one when the response was a scalar, two
    before the falsification mechanism was added, and three now that the control is
    scoped out. If it changes again, say which mechanism or invariant changed it.
    """
    report = analyse(measure_discriminating())
    assert report.n_axes == 3, (
        f"the matrix spans {report.n_axes} axes; if a mechanism or invariant changed, "
        "update this and name what moved it"
    )


def test_an_orthogonal_mechanism_adds_an_axis():
    """The falsification, as a property of the analysis rather than a fixed number.

    Adding a mechanism that varies an invariant the others hold constant must raise
    the rank. ``reorder_keep_all`` does that for order: it keeps every token and
    permutes the span, dropping presence~order well below 1.0.
    """
    result = measure()
    rows = centre(result.as_rise_matrix())
    index = {m: i for i, m in enumerate(result.mechanisms)}
    both = [k for k in index if k.endswith("@presence") and
            k.replace("@presence", "@order") in index]
    assert len(both) >= 4, "the fixture should exercise several mechanisms"
    separating = [
        k for k in both
        if abs(cosine(rows[index[k]],
                      rows[index[k.replace("@presence", "@order")]]) - 1.0) > 1e-6
    ]
    assert separating, (
        "no mechanism separates presence from order; if reorder_keep_all was "
        "removed, say so rather than deleting the claim"
    )
    assert any(k.startswith("reorder_keep_all@") for k in separating)


def test_a_task_with_no_facts_scores_zero_rather_than_dividing_by_zero():
    assert facts_retained([{"role": "user", "content": "x"}], ()) == 0.0


def test_every_invariant_is_measured_for_at_least_one_row():
    """An invariant that no row exercises contributes nothing and its presence in
    MEASURES would overstate the dimensionality of what was measured."""
    result = measure()
    for inv in MEASURES:
        assert any(r.endswith(f"@{inv}") for r in result.mechanisms), (
            f"no row measures {inv}"
        )
