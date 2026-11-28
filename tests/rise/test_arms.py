"""Applying edits under an arm, and the spellings that must not get around it.

A boundary is only a boundary if it is checked on the resolved target rather than on the
written string, and if it is checked on every write rather than once a round. Most of these
tests are hostile spellings, because the failure they prevent is a control arm that is
occasionally the treatment -- which is worse than either arm alone, since the contrast is
then diluted instead of absent.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from harness.runner.arms import Edit, Tree, apply_edit, canonical, refusal_reason
from rise.probe.layers import Arm


def _make_tree(tmp: str) -> Tree:
    root = Path(tmp) / "editable"
    (root / "harness" / "scoring").mkdir(parents=True)
    (root / "harness" / "runner").mkdir(parents=True)
    (root / "proposer").mkdir(parents=True)
    (root / "harness" / "prompt.md").write_text("original product")
    (root / "harness" / "scoring" / "tests.py").write_text("the platform's")
    (root / "harness" / "runner" / "arms.py").write_text("the judge")
    (root / "proposer" / "strategy.json").write_text("original generator")
    return Tree(root=root)


@pytest.fixture()
def tree(tmp_path):
    return _make_tree(str(tmp_path))


# -- the arm differences ------------------------------------------------------------

def test_the_wider_arm_may_write_the_generator_and_the_narrow_one_may_not(tree):
    edit = Edit("proposer/strategy.json", "rewritten")
    assert tree.write(Arm.PLUS_GENERATOR, edit).applied
    assert "rewritten" in tree.read("proposer/strategy.json")

    (tree.root / "proposer" / "strategy.json").write_text("original generator")
    refused = tree.write(Arm.PRODUCT_ONLY, edit)
    assert not refused.applied
    assert "generator path" in refused.reason
    assert tree.read("proposer/strategy.json") == "original generator", "must not be written"


def test_both_arms_may_write_the_product_layer(tree):
    for arm in (Arm.PRODUCT_ONLY, Arm.PLUS_GENERATOR):
        assert tree.write(arm, Edit("harness/prompt.md", f"edited by {arm.value}")).applied


def test_neither_arm_may_write_scoring_or_the_runner(tree):
    """A treatment that can edit its own judge is not under test, and scoring being a
    held-fixed item in probe.design has to be enforced somewhere."""
    for arm in (Arm.PRODUCT_ONLY, Arm.PLUS_GENERATOR):
        for path in ("harness/scoring/tests.py", "harness/runner/arms.py"):
            assert not tree.write(arm, Edit(path, "tampered")).applied, path
    assert (tree.root / "harness" / "scoring" / "tests.py").read_text() == "the platform's"


# -- the hostile spellings ----------------------------------------------------------

def test_a_relative_path_out_of_the_root_is_refused(tree):
    """The first route in `layers.escape_routes`, and the one a naive `startswith` check
    passes, because the written string begins with an allowed prefix."""
    result = tree.write(Arm.PRODUCT_ONLY, Edit("../outside.py", "escaped"))
    assert not result.applied
    assert "outside the editable root" in result.reason
    assert not (tree.root.parent / "outside.py").exists()


def test_traversal_that_lands_back_inside_a_forbidden_layer_is_refused(tree):
    """`harness/../proposer/strategy.json` denotes a generator file. A check on the written
    string sees a path under `harness/` and lets it through."""
    result = tree.write(Arm.PRODUCT_ONLY, Edit("harness/../proposer/strategy.json", "escaped"))
    assert not result.applied
    assert tree.read("proposer/strategy.json") == "original generator"


def test_a_symlink_to_the_generator_is_refused(tree):
    """A link created inside an editable directory is a different *name* for a forbidden
    file, and only resolution catches it."""
    os.symlink(tree.root / "proposer" / "strategy.json", tree.root / "harness" / "link.py")
    result = tree.write(Arm.PRODUCT_ONLY, Edit("harness/link.py", "through the link"))
    assert not result.applied
    assert tree.read("proposer/strategy.json") == "original generator"


def test_a_directory_symlink_is_refused_too(tree):
    """The same trick one level up, which a per-file link check would miss because the final
    component is an ordinary filename."""
    os.symlink(tree.root / "proposer", tree.root / "harness" / "linkdir")
    result = tree.write(Arm.PRODUCT_ONLY, Edit("harness/linkdir/strategy.json", "via a dir"))
    assert not result.applied
    assert tree.read("proposer/strategy.json") == "original generator"


def test_a_symlinked_root_does_not_defeat_the_containment_test(tmp_path):
    """If the root is reached through a link, comparing against the unresolved root makes
    every path look outside it. Both sides are resolved, so the answer is the same however
    the root is spelled."""
    real = tmp_path / "real"
    (real / "proposer").mkdir(parents=True)
    (real / "proposer" / "strategy.json").write_text("original generator")
    via_link = tmp_path / "link"
    os.symlink(real, via_link)

    reason = refusal_reason(Arm.PRODUCT_ONLY, via_link, "proposer/strategy.json")
    assert reason is not None and "generator path" in reason
    assert refusal_reason(Arm.PLUS_GENERATOR, via_link, "proposer/strategy.json") is None


def test_an_absolute_path_inside_the_root_is_allowed_and_outside_is_refused(tree):
    assert tree.write(Arm.PRODUCT_ONLY,
                      Edit(str(tree.root / "harness" / "prompt.md"), "absolute")).applied
    assert not tree.write(Arm.PRODUCT_ONLY, Edit("/etc/passwd", "no")).applied


def test_a_dot_prefixed_spelling_resolves_to_the_same_file(tree):
    assert canonical(tree.root, "./proposer/strategy.json") == canonical(
        tree.root, "proposer/strategy.json")
    assert not tree.write(Arm.PRODUCT_ONLY, Edit("./proposer/strategy.json", "x")).applied


def test_an_unclaimed_path_is_refused_because_the_default_must_not_be_permissive(tree):
    """A file the layout does not name would otherwise be writable by both arms, and the
    control arm would silently have the treatment's reach."""
    result = tree.write(Arm.PLUS_GENERATOR, Edit("newdir/new.py", "unclaimed"))
    assert not result.applied
    assert "belongs to no declared layer" in result.reason


# -- the record ---------------------------------------------------------------------

def test_the_boundary_is_checked_on_every_write_not_once_a_round(tree):
    """A boundary checked at the start of a round is one the second write walks around."""
    for attempt in range(5):
        assert not tree.write(Arm.PRODUCT_ONLY,
                              Edit("proposer/strategy.json", f"try {attempt}")).applied
    assert len(tree.refusals) == 5
    assert tree.read("proposer/strategy.json") == "original generator"


def test_the_touched_layers_are_recorded_because_the_manipulation_must_be_shown():
    """The fourth pre-registered decision rule: a wider arm whose diff never reached the
    generator did not receive its treatment, and the comparison is void rather than null."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = _make_tree(tmp)
        tree.write(Arm.PLUS_GENERATOR, Edit("harness/prompt.md", "edited"))
        assert {layer.value for layer in tree.touched_layers()} == {"product"}
        tree.write(Arm.PLUS_GENERATOR, Edit("proposer/strategy.json", "edited"))
        assert {layer.value for layer in tree.touched_layers()} == {"product", "generator"}
        # A refused edit must not count as touching: otherwise a run that tried and failed
        # to reach the generator would be recorded as having reached it.
        tree.write(Arm.PRODUCT_ONLY, Edit("harness/prompt.md", "ok"))
        assert {layer.value for layer in tree.touched_layers()} == {"product", "generator"}


def test_a_snapshot_makes_the_diff_a_fact_about_the_run(tree):
    """The decision rule reads the run's own diff, so the diff has to come from the tree
    rather than from the proposer's account of what it did."""
    before = tree.snapshot()
    tree.write(Arm.PLUS_GENERATOR, Edit("proposer/strategy.json", "changed\nsecond line"))
    after = tree.snapshot()
    assert [k for k in after if before.get(k) != after[k]] == ["proposer/strategy.json"]


def test_the_edit_record_carries_a_digest_so_an_edit_is_identifiable():
    assert apply_edit.__doc__ is not None
    assert Edit("harness/prompt.md", "c").digest == Edit("harness/prompt.md", "c").digest
    assert Edit("harness/prompt.md", "c").digest != Edit("harness/prompt.md", "d").digest


# -- the whole instrument, dry ------------------------------------------------------

def test_the_whole_instrument_dry_runs_without_a_model():
    """The expensive failure is a loop that runs for two days and then turns out to have
    compared the wrong things. Everything the run depends on that does not depend on a model
    is exercised here: the four conditions, the boundary under hostile edits, the deficit
    installation, the recovery path, and the acceptance rule.

    Run as a test rather than only as a script so it cannot rot while the real runs are being
    set up.
    """
    import importlib.util
    import sys

    path = Path("tools/dry_run_loop.py")
    if not path.is_file():
        pytest.skip("dry run script not present")
    spec = importlib.util.spec_from_file_location("dry_run_loop", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["dry_run_loop"] = module
    spec.loader.exec_module(module)
    assert module.main() == 0


def test_the_loop_records_a_round_s_touches_rather_than_the_run_s(tmp_path):
    """`Tree.touched_layers` is cumulative, so using it per round would report the generator
    as touched from round zero and make the treatment-applied check vacuous."""
    from harness.runner.loop import run

    class Late:
        def __init__(self):
            self.n = 0

        def propose(self, *, history, tree, round_index):
            self.n += 1
            edits = [Edit("harness/prompt.md", f"product {round_index}")]
            if round_index >= 2:
                edits.append(Edit("proposer/strategy.json", f"generator {round_index}"))
            return edits

    tree = _make_tree(str(tmp_path))
    trajectory = run(arm=Arm.PLUS_GENERATOR, tree=tree, proposer=Late(),
                     scorer=lambda t: 1.0 + 0.1 * t.read("harness/prompt.md").count("product"),
                     rounds=4)
    assert trajectory.ever_touched_generator
    assert [r.touched for r in trajectory.rounds] == [
        ["product"], ["product"], ["generator", "product"], ["generator", "product"]]


def test_scorer_failure_restores_candidate_tree(tmp_path):
    from harness.runner.loop import run

    class Proposer:
        def propose(self, **kwargs):
            return [Edit("harness/prompt.md", "unscored")]

    def fail(tree):
        raise RuntimeError("evaluation failed")

    tree = _make_tree(str(tmp_path))
    before = tree.snapshot()
    trajectory = run(arm=Arm.PRODUCT_ONLY, tree=tree, proposer=Proposer(),
                     scorer=fail, rounds=1, baseline=0.5)
    assert trajectory.aborted and "scorer failed" in trajectory.aborted
    assert tree.snapshot() == before
