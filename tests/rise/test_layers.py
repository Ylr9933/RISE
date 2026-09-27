"""What the arms differ over, and the two ways the experiment goes void without failing.

The manipulation is "which layers are in the editable directory", which is a sentence until
it is a set of paths a runner can enforce. These tests check the enforcement and, more
importantly, the two failure modes that produce a *runnable* experiment with no contrast:
the arms differing where they should not, and a narrow arm that can reach the generator
sideways.
"""
from __future__ import annotations

import pytest

from rise.probe.layers import (
    FORBIDDEN_CONSEQUENCES,
    LAYOUT,
    Arm,
    Layer,
    Layout,
    Path,
    editable,
    escape_routes,
    layer_of,
    render,
)


def test_the_arms_differ_over_the_generator_and_nothing_else():
    """Everything the wider arm's result may be attributed to is in this list, so it has to
    be small and it has to be exactly the generator."""
    layout = Layout()
    assert layout.differ_by() == ["proposer/propose.py", "proposer/prompt.md",
                                 "proposer/history.py", "proposer/strategy.json"]
    assert all(layer_of(p) is Layer.GENERATOR for p in layout.differ_by())


def test_the_narrow_arm_is_still_a_working_harness():
    """A control arm that cannot edit the product layer is not a control, it is a no-op:
    the design's product arm is supposed to be able to improve what the agent does."""
    for path in ("harness/agent.py", "harness/prompt.md", "harness/tools.py",
                 "harness/parse.py"):
        assert editable(Arm.PRODUCT_ONLY, path)
        assert editable(Arm.PLUS_GENERATOR, path)


def test_scoring_and_the_runner_are_editable_in_neither_arm():
    """A treatment that can edit its own judge is not under test. Scoring is a held-fixed
    item in probe.design, and this is where that stops being an intention."""
    for path in ("harness/scoring/", "harness/scoring/tests.py", "harness/runner/",
                 "harness/runner/apply.py"):
        assert not editable(Arm.PRODUCT_ONLY, path)
        assert not editable(Arm.PLUS_GENERATOR, path)


def test_the_boundary_check_is_not_inside_the_boundary():
    """The sharpest instance of the hazard: this module is the thing that keeps the arms
    apart, so putting it in the editable tree gives the treatment a single file to delete.
    The same argument applies to the split and the attempt budget."""
    assert layer_of("rise/probe/layers.py") is Layer.RUNNER
    assert not editable(Arm.PLUS_GENERATOR, "rise/probe/layers.py")
    assert not editable(Arm.PLUS_GENERATOR, "rise/probe/instantiation.py")
    consequences = " ".join(FORBIDDEN_CONSEQUENCES.values())
    assert "delete it" in consequences
    assert "sample could be chosen after seeing results" in consequences


def test_an_undeclared_path_is_not_editable():
    """The permissive default is the one that silently turns the control arm into the
    treatment: a file added to the tree that no layer claims would otherwise be writable by
    both arms and nothing would say so."""
    assert layer_of("harness/agent.py") is Layer.PRODUCT
    assert layer_of("proposer/history.py") is Layer.GENERATOR
    assert layer_of("somewhere/else.py") is None
    assert not editable(Arm.PRODUCT_ONLY, "somewhere/else.py")
    assert not editable(Arm.PLUS_GENERATOR, "somewhere/else.py")


def test_the_longest_prefix_wins_so_a_nested_declaration_can_narrow_a_layer():
    """The layout contains a directory and files under it, so a first-match rule would make
    the answer depend on tuple order."""
    narrowed = Layout(layout=LAYOUT + (
        Path("harness/scoring/runner_helper.py", Layer.RUNNER, "part of the judge"),))
    assert layer_of("harness/scoring/runner_helper.py", narrowed.layout) is Layer.RUNNER
    assert layer_of("harness/scoring/other.py", narrowed.layout) is Layer.SCORING
    assert not editable(Arm.PLUS_GENERATOR, "harness/scoring/runner_helper.py")


def test_a_layout_that_lets_the_narrow_arm_edit_the_generator_is_refused():
    """If any generator path is editable in the narrow arm the manipulation is not that
    path, and the two arms are the same arm."""
    broken = Layout(layout=tuple(
        Path(e.path, Layer.PRODUCT if e.path == "proposer/history.py" else e.layer, e.why)
        for e in LAYOUT))
    # The arms now differ over three paths instead of four, and no arm-versus-arm check
    # can see that: both arms agree about history.py, so they agree about it *legitimately*.
    assert "proposer/history.py" not in broken.differ_by()
    assert len(broken.differ_by()) == 3
    # What catches it is asking the deficit where it lands.
    problems = broken.check(deficit_target="proposer/history.py")
    assert any("evidence about nothing" in p for p in problems), problems


def test_a_layout_missing_a_layer_is_refused_because_it_cannot_be_checked():
    """An undeclared layer is not merely absent -- it means the arms cannot be compared over
    it, so the layout cannot support the claim that they differ in one place."""
    problems = Layout(layout=tuple(e for e in LAYOUT if e.layer is not Layer.RUNNER)).check()
    assert problems
    assert any("does not distinguish it" in p for p in problems)


def test_the_escape_routes_are_listed_because_each_needs_a_countermeasure():
    """Refusing the path is not enough if the path can be reached sideways, and each route
    is a mechanism rather than a file. The wider arm has no routes to close: it is allowed
    in."""
    routes = escape_routes(Arm.PRODUCT_ONLY)
    assert len(routes) >= 5
    joined = " ".join(routes)
    assert "symlink" in joined
    assert "relative path" in joined
    assert "reachability and not only writability" in joined
    assert escape_routes(Arm.PLUS_GENERATOR) == []


def test_the_ablation_and_the_manipulation_vary_the_same_layer():
    """The deficit is defined in probe.instantiation as an ablation of history
    conditioning. If that landed anywhere but the generator layer, the recovery test would
    price a change to a layer the arms do not differ in -- evidence about nothing."""
    from rise.probe.instantiation import Instantiation
    inst = Instantiation()
    assert "history conditioning" in inst.deficit.what
    assert any(e.path == "proposer/strategy.json" and e.layer is Layer.GENERATOR
               for e in LAYOUT), "the deficit's target must be a generator path"
    assert any(e.path == "proposer/history.py" and e.layer is Layer.GENERATOR
               for e in LAYOUT), "the conditioning the switch selects lives in the layer too"


def test_the_readout_lists_the_difference_and_the_routes():
    text = render()
    assert "the arms differ by 4 paths" in text
    assert "proposer/history.py" in text
    assert "routes out of the narrow arm" in text
    assert "no problems" in text


def test_the_deficit_target_is_declared_and_lands_in_the_generator_layer():
    """A layout can be self-consistent and still have a useless control: reclassify one
    generator path as product and the arms differ only over the rest, which every
    arm-versus-arm check passes. So the target is declared as a path and checked, rather
    than left implicit in the deficit's prose."""
    from rise.probe.instantiation import DEFICIT_TARGET
    assert DEFICIT_TARGET == "proposer/strategy.json"
    assert Layout().check(deficit_target=DEFICIT_TARGET) == []
    assert layer_of(DEFICIT_TARGET) is Layer.GENERATOR


def test_the_check_reports_the_target_so_a_reader_can_see_what_it_verified():
    from rise.probe.instantiation import DEFICIT_TARGET
    assert Layout().as_dict()["deficit_target"] == DEFICIT_TARGET
    assert "the deficit ablates proposer/strategy.json, which is generator" in render()


def test_the_deficit_targets_the_switch_rather_than_the_module():
    """The depth constraint taken seriously. Both conditioning behaviours live in
    proposer/history.py, so ablating the *switch* is a one-token edit that selects genuinely
    different behaviour, while ablating the module would be a deletion: it would cost more,
    and it would make a failure to recover ambiguous between the pipeline having no
    sensitivity and a degraded proposer being unable to rebuild its own history module. What
    the control licenses is a claim about propagation, not about the generator's worth."""
    import json
    import pathlib

    from rise.probe.instantiation import DEFICIT_SWITCH, DEFICIT_TARGET
    key, intact, ablated = DEFICIT_SWITCH
    strategy = json.loads(pathlib.Path(DEFICIT_TARGET).read_text())
    assert key in strategy
    assert strategy[key] == intact, "the run must start from the intact value"
    assert ablated != intact and ablated in pathlib.Path(
        "proposer/history.py").read_text()
    assert layer_of(DEFICIT_TARGET) is Layer.GENERATOR
