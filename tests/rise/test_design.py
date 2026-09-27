"""The pre-registered experiment: it must be complete, and its gaps must be visible.

The value of writing the design as data is that it can be checked before it is run.
These tests check the properties a design needs to produce an interpretable result,
and they check that an incomplete design reports its own gaps rather than looking
runnable.
"""
from __future__ import annotations

import pytest

from rise.probe.design import (
    ARMS,
    DECISIONS,
    HELD_FIXED,
    LAYER_ORDER,
    Arm,
    Design,
    Fixed,
)


def test_the_registered_design_is_runnable_as_stated():
    """An empty gap list is the precondition for running it."""
    assert Design().check() == []


def test_the_arms_differ_only_in_reach():
    """The manipulation is editability and nothing else.

    If the arms differed in budget, rounds or model, a difference in efficacy would
    have at least three explanations and the experiment would settle nothing.
    """
    assert len(ARMS) == 2
    narrow, wide = ARMS
    assert narrow.reach == 1, "the control must be the narrowest surface"
    assert wide.admits("generator")
    assert not narrow.admits("generator")
    # And nothing else distinguishes them: the only field is the layer.
    assert {a.name for a in ARMS} == {"PRODUCT-only", "+GENERATOR"}


def test_a_null_result_is_registered_as_informative():
    """The expected outcome is no difference, and the design must say so in advance.

    Five of the seven recorded systems are structurally PRODUCT-only, so a null
    replicates what is already known. Registering that reading up front is what stops
    a null from being reported as a failed experiment.
    """
    assert all("null" in a.prediction or "indistinguishable" in a.prediction
               for a in ARMS), (
        "each arm must state what a null would mean for it"
    )


def test_the_design_holds_the_obvious_confounds_fixed():
    items = {f.item for f in HELD_FIXED}
    for needed in ("scoring", "task set", "rounds", "acceptance rule"):
        assert needed in items, f"{needed!r} is not held fixed"


def test_budget_is_measured_in_evaluation_trials_not_rounds():
    """A round means different things in different methods -- RRSI's is 178 trials,
    another's may be two orders of magnitude more -- so matching on rounds matches
    nothing."""
    assert any("evaluation trials" in f.item for f in HELD_FIXED)
    assert any("proposal budget" in d.quantity or "efficacy" in d.quantity
               for d in DECISIONS)


def test_the_design_has_a_manipulation_check():
    """Without evidence that the wider arm actually touched the generator, a null is
    uninterpretable: it could mean the treatment was never applied."""
    assert any("editable-surface touches" in d.quantity for d in DECISIONS)
    rule = next(d for d in DECISIONS if "editable-surface touches" in d.quantity)
    assert "void" in rule.falsifies


def test_an_arm_with_an_unknown_layer_is_rejected():
    with pytest.raises(ValueError, match="not one of"):
        Arm(name="x", editable_through="everything", prediction="p")


def test_a_design_with_no_control_reports_that_gap():
    broken = Design(arms=(ARMS[1],))
    gaps = broken.check()
    assert any("no control" in g or "fewer than two arms" in g for g in gaps)


def test_a_design_that_never_reaches_the_generator_reports_that_gap():
    broken = Design(arms=(Arm(name="a", editable_through="product", prediction="p"),
                          Arm(name="b", editable_through="policy", prediction="p")))
    gaps = broken.check()
    assert any("nothing is manipulated" in g for g in gaps)


def test_a_design_missing_a_decision_rule_reports_which_one():
    broken = Design(decisions=tuple(d for d in DECISIONS
                                    if "efficacy" not in d.quantity))
    gaps = broken.check()
    assert any("proposal-efficacy drift" in g for g in gaps)


def test_gaps_are_reported_rather_than_raised():
    """An incomplete design should be inspectable and improvable, not unusable. The
    gap list is the first thing a reader should look at, not an exception."""
    broken = Design(arms=(), held_fixed=(), decisions=())
    gaps = broken.check()
    assert len(gaps) >= 3
    assert broken.as_dict()["gaps"] == gaps


def test_the_layer_order_is_the_one_the_discriminators_use():
    """The design's layer vocabulary and the reachability discriminator's must not
    drift apart, or an arm could claim to reach a layer the census does not know."""
    from rise.measure.discriminators import Layer
    assert set(LAYER_ORDER) == {l.value for l in Layer}
