"""The structural invariants, and the scope of what they measure.

Measured against the mechanism set, ``presence``, ``order`` and ``verbatim`` come
out perfectly collinear -- but only for mechanisms that drop or replace whole spans,
which is every realistic compression mechanism here. ``reorder_keep_all``, which
keeps every token and permutes the span, separates them.

So the claim these tests pin is deliberately narrow: **these invariants are one axis
for this mechanism family, not in general.** The first version of this file asserted
the stronger claim and a counterexample falsified it, which is why the falsification
mechanism is now part of the standard set and the collinearity test names the
mechanisms it covers instead of saying "always".
"""
from __future__ import annotations

import pytest

from rise.measure.axes import analyse, centre, cosine
from rise.probe.invariants import MEASURES, REQUIRES, signature
from rise.probe.matrix import measure, measure_discriminating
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
    """The invariant that separates the strategies: adjacency, not content.

    Built from RISE's own mechanisms rather than the probe's private helpers -- the
    first version imported three functions that were removed when the probe stopped
    depending on an external platform, which is the kind of breakage a self-contained
    module is supposed to make visible.
    """
    from rise.probe import mechanisms as mech
    task = next(t for t in build_all() if t.family == "selective_recall")
    cfg = {"enabled": ["history_summary"], "summariser": "fact_preserving",
           "context_budget_chars": 2000, "target_free_chars": 400}
    summarised = mech.apply_history_mechanisms(
        task.history, cfg, mech.make_summariser(cfg, tuple(task.facts)))
    assert signature(summarised, task)["contiguity"] > 0
    evicted = mech.apply_history_mechanisms(
        task.history, {**cfg, "enabled": ["oldest_turn_eviction"]})
    assert signature(evicted, task)["contiguity"] > 0
    assert signature(summarised, task)["contiguity"] != signature(
        evicted, task)["contiguity"], (
        "the two strategies must differ on adjacency, or contiguity separates nothing"
    )


def test_presence_and_order_are_collinear_for_dropping_mechanisms():
    """The first version of this test claimed the two are *always* one axis. It was
    wrong, and the counterexample is now in the standard set.

    For every mechanism that drops or replaces whole turns -- eviction of either
    end, summarisation of any quality -- presence and order move together exactly,
    cosine 1.00. That is worth asserting, because it says these mechanisms cannot
    distinguish "the information is gone" from "the information is out of order",
    and reporting the two separately for them would double-count.
    """
    result = measure()
    rows = centre(result.as_rise_matrix())
    index = {m: i for i, m in enumerate(result.mechanisms)}
    collapsing = [m for m in ("base", "oldest_turn_eviction", "history_summary@lossy",
                              "history_summary@prose_only", "proactive_summary@lossy")
                  if f"{m}@presence" in index and f"{m}@order" in index]
    assert collapsing, "the fixture should exercise this"
    for mech in collapsing:
        a = rows[index[f"{mech}@presence"]]
        b = rows[index[f"{mech}@order"]]
        assert abs(cosine(a, b) - 1.0) < 1e-9, f"{mech}: presence and order diverged"


def test_the_collinearity_is_a_property_of_the_mechanism_family_not_the_measures():
    """The falsification, and the reason the claim above is scoped.

    ``reorder_keep_all`` keeps every token and permutes the span, so presence stays
    maximal while order falls. Its presence~order cosine drops well below 1.0. So the
    invariants are **not** one axis in general -- they are one axis for mechanisms
    that drop or replace wholesale, which is every realistic compression mechanism
    measured here.

    The distinction matters for what may be reported. Saying "presence and order are
    the same thing" would be false; saying "no mechanism in this set separates them,
    except one that reorders" is true and checkable.
    """
    rows = centre(measure_discriminating())
    result = measure()
    index = {m: i for i, m in enumerate(measure_discriminating().components)}
    if "reorder_keep_all@presence" not in index:
        pytest.skip("the falsification mechanism is not in the standard set")
    a = rows[index["reorder_keep_all@presence"]]
    b = rows[index["reorder_keep_all@order"]]
    cos = cosine(a, b)
    assert cos < 0.95, (
        f"reorder_keep_all should separate presence from order; cosine was {cos:.3f}"
    )
    # And every dropping mechanism should still collapse them exactly.
    collapsing = [m for m in ("oldest_turn_eviction", "history_summary@lossy")
                  if f"{m}@presence" in index]
    for mech in collapsing:
        c = cosine(rows[index[f"{mech}@presence"]], rows[index[f"{mech}@order"]])
        assert abs(c - 1.0) < 1e-9, f"{mech} should not separate presence from order"


def test_every_invariant_declares_what_it_requires():
    """An invariant with no declared requirement cannot be skipped safely, and
    would silently score unmeasurable tasks as zero."""
    for name in MEASURES:
        assert name in REQUIRES, f"{name} does not declare what it requires"
        assert REQUIRES[name], f"{name} requires nothing, so it can never be skipped"
