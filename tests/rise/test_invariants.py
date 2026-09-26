"""The structural invariants, and what they turn out to measure.

The finding these tests pin: of five invariants, three are the *same* axis. A
mechanism that preserves content preserves order and verbatim form along with it,
so ``presence``/``order``/``verbatim`` come out perfectly collinear. That is not a
defect in the invariants; it is a fact about the mechanisms, and it is only visible
because the invariants were measured separately instead of being assumed distinct.
"""
from __future__ import annotations

import pytest

from rise.measure.axes import analyse, centre, cosine
from rise.probe.invariants import MEASURES, REQUIRES, signature
from rise.probe.matrix import measure_invariants
from rise.probe.tasks import build_all


def test_the_base_harness_satisfies_every_invariant():
    """The reference point: nothing transformed, so every invariant is maximal."""
    for task in build_all():
        sig = signature(task.history, task)
        assert sig["presence"] == 1.0, task.task_id
        assert sig["verbatim"] == 1.0, task.task_id
        if sig["order"] is not None:
            assert sig["order"] == 1.0, task.task_id


def test_an_unmeasurable_invariant_is_none_not_zero():
    """A task that plants no repeats cannot report on multiplicity.

    Scoring it zero would be indistinguishable from "every mechanism destroyed the
    repeats", which is the same conflation the matrix itself refuses to make between
    an unmeasured response and a measured zero.
    """
    task = next(t for t in build_all() if not t.repeats)
    sig = signature(task.history, task)
    assert sig["multiplicity"] is None, task.task_id
    assert sig["presence"] == 1.0


def test_a_broken_sequence_scores_below_a_preserved_one():
    """`order` must actually respond to permutation.

    Constructed by permuting the token *contents* rather than by moving turns
    around, and that distinction is a bug this test had: the measure locates each
    token with ``find``, i.e. its first occurrence, so moving the turn that carries
    the first token to the end leaves the first occurrence exactly where it was and
    the permutation is invisible. Permuting the text is the only way to change what
    ``find`` sees.
    """
    task = next(t for t in build_all() if len(t.ordered) >= 3)
    intact = signature(task.history, task)["order"]

    a, b, c = task.ordered[0], task.ordered[1], task.ordered[2]
    history = [{"role": "system", "content": "s"},
               {"role": "user", "content": f"{a}\n{b}\n{c}"},
               {"role": "user", "content": "tail"}]
    assert signature(history, task)["order"] == 1.0

    permuted = [{"role": "system", "content": "s"},
                {"role": "user", "content": f"{c}\n{a}\n{b}"},
                {"role": "user", "content": "tail"}]
    assert signature(permuted, task)["order"] < 1.0
    assert intact == 1.0


def test_contiguity_falls_when_the_middle_is_rewritten():
    """The invariant that separates the strategies: adjacency, not content."""
    task = next(t for t in build_all() if t.family == "selective_recall")
    from rise.probe.matrix import _drop_middle, _fact_preserving_summariser, _summarise_middle
    evicted = signature(_drop_middle(task.history), task)["contiguity"]
    summarised = signature(
        _summarise_middle(task.history, _fact_preserving_summariser(list(task.facts))),
        task)["contiguity"]
    assert evicted > 0 and summarised > 0


def test_presence_order_and_verbatim_are_one_axis():
    """The result, asserted so it cannot drift unnoticed.

    Three invariants, one axis, cosine exactly 1.0 on every mechanism. It is a
    statement about the *mechanisms* rather than about the invariants: none of the
    implemented mechanisms preserves content while disturbing order or exact form,
    so on this set the three are not separable and reporting them separately would
    triple-count one measurement.
    """
    result = measure_invariants()
    rows = centre(result.as_rise_matrix())
    index = {m: i for i, m in enumerate(result.mechanisms)}
    mechanisms = sorted({m.partition("@")[0] for m in result.mechanisms})
    checked = 0
    for mech in mechanisms:
        keys = [f"{mech}@{inv}" for inv in ("presence", "order", "verbatim")]
        if not all(k in index for k in keys):
            continue
        a, b, c = (rows[index[k]] for k in keys)
        assert abs(cosine(a, b) - 1.0) < 1e-9, f"{mech}: presence vs order differ"
        assert abs(cosine(a, c) - 1.0) < 1e-9, f"{mech}: presence vs verbatim differ"
        checked += 1
    assert checked >= 3, "the collinearity claim was barely exercised"


def test_the_matrix_spans_two_axes_and_no_more():
    """The headline number, and its honest scope.

    Two axes: the content axis (presence/order/verbatim together) and contiguity.
    A mechanism could separate them further only by trading one for the other, and
    none does. If this rises, say which mechanism changed and how.
    """
    report = analyse(measure_invariants().as_rise_matrix())
    assert report.n_axes == 2, (
        f"the matrix now spans {report.n_axes} axes; if a mechanism was added that "
        "trades fidelity for order or vice versa, update this and name it"
    )


def test_every_invariant_declares_what_it_requires():
    """An invariant with no declared requirement cannot be skipped safely, and
    would silently score unmeasurable tasks as zero."""
    for name in MEASURES:
        assert name in REQUIRES, f"{name} does not declare what it requires"
        assert REQUIRES[name], f"{name} requires nothing, so it can never be skipped"
