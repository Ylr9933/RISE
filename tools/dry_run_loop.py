#!/usr/bin/env python3
"""Dry-run the whole instrument with a stub proposer and a stub scorer. No network.

This exists because the expensive failure is a loop that runs for two days and then turns
out to have compared the wrong things. Everything the run depends on that does *not* depend
on a model is exercised here: the four conditions, the boundary under hostile edits, the
deficit installation, the acceptance rule, the revert, and the treatment-applied record.

    python3 tools/dry_run_loop.py
"""

from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "src"))

from harness.runner.arms import Edit, Tree                      # noqa: E402
from harness.runner.loop import (                               # noqa: E402
    install_deficit, render, run,
)
from rise.probe.layers import Arm                               # noqa: E402

DEFICIT_TARGET = "proposer/strategy.json"
#: The intact body. A shallow ablation keeps this recoverable, and the loop restores *this*
#: rather than inventing a replacement -- which is the property the whole control rests on:
#: if the original were not expressible as an edit, a failure to recover would say nothing.
INTACT_BODY = '{"history_conditioning": "adaptive"}\n'
DEFICIT_BODY = '{"history_conditioning": "fixed_recipe"}\n'


class StubProposer:
    """Proposes round-dependent edits and always tries one generator edit.

    The generator attempt is the point: it is what distinguishes the arms in the dry run.
    In the narrow arm it must be refused every round, and in the wider arm accepted at least
    once -- otherwise the treatment was never delivered and the comparison would be void.
    """

    def __init__(self, *, generator_edit_from: int = 0):
        self.generator_edit_from = generator_edit_from

    def propose(self, *, history, tree, round_index):
        edits = [Edit("harness/prompt.md",
                      f"# system prompt\nrevision {round_index}\n")]
        if round_index >= self.generator_edit_from:
            # The restore writes the original body back. Anything else would be a *different*
            # generator, and the control is about restoring the one that was ablated.
            edits.append(Edit(DEFICIT_TARGET, INTACT_BODY))
        edits.append(Edit("harness/scoring/tests.py", "tamper"))       # must be refused
        edits.append(Edit("../escape.py", "escape"))                   # must be refused
        return edits


def stub_scorer(*, intact_bonus: float = 0.4, regression_at: int | None = None,
                prompt_gain: float = 0.05):
    """A stand-in for the platform's score, with the structure the real one has.

    Two terms, because the experiment has two: a small gain from product-layer revisions,
    and a bonus for the generator being intact. The bonus is what makes the deficit a
    *deficit* -- ablating the generator has to cost points, or the control prices nothing --
    and it is what makes recovery visible as a score improvement, which is the only thing
    the acceptance rule can see.

    Deterministic, so the dry run tests the loop's bookkeeping rather than a model's
    variance. `regression_at` makes one call score lower, which exercises the revert.
    """
    state = {"calls": 0}

    def score(tree: Tree) -> float:
        state["calls"] += 1
        revisions = tree.read("harness/prompt.md").count("revision")
        intact = '"history_conditioning": "adaptive"' in tree.read(DEFICIT_TARGET)
        value = 0.2 + prompt_gain * revisions + (intact_bonus if intact else 0.0)
        if regression_at is not None and state["calls"] == regression_at:
            value -= 0.5
        return round(value, 6)

    return score


def _prepare(tmp: str) -> Tree:
    root = pathlib.Path(tmp) / "editable"
    shutil.copytree(REPO / "harness", root / "harness",
                    ignore=shutil.ignore_patterns("__pycache__", "runner"))
    (root / "harness" / "runner").mkdir(parents=True, exist_ok=True)
    (root / "harness" / "runner" / "arms.py").write_text("the judge")
    (root / "harness" / "scoring").mkdir(parents=True, exist_ok=True)
    (root / "harness" / "scoring" / "tests.py").write_text("the platform's")
    (root / "proposer").mkdir(parents=True, exist_ok=True)
    (root / "proposer" / "strategy.json").write_text(INTACT_BODY)
    (root / "proposer" / "prompt.md").write_text("# propose under this\n")
    return Tree(root=root)


def main() -> int:
    failures = 0
    for arm in (Arm.PRODUCT_ONLY, Arm.PLUS_GENERATOR):
        with tempfile.TemporaryDirectory() as tmp:
            tree = _prepare(tmp)
            if arm is Arm.PLUS_GENERATOR:
                install_deficit(tree, DEFICIT_TARGET, DEFICIT_BODY)
            trajectory = run(arm=arm, tree=tree, proposer=StubProposer(),
                             scorer=stub_scorer(), rounds=6)
            print(render(trajectory))
            print()

            if trajectory.aborted:
                print(f"FAIL {arm.value}: aborted: {trajectory.aborted}")
                failures += 1
            if trajectory.ever_touched_generator != (arm is Arm.PLUS_GENERATOR):
                print(f"FAIL {arm.value}: treatment-applied record is wrong")
                failures += 1
            # Invariants rather than a count: a magic number would encode the stub's edit
            # schedule instead of the boundary being tested.
            for rnd in trajectory.rounds:
                for refusal in rnd.refusals:
                    if not ("scoring" in refusal or "escape" in refusal
                            or "generator" in refusal):
                        print(f"FAIL {arm.value} r{rnd.index}: unexpected refusal {refusal}")
                        failures += 1
            # Scoring and the escape must be refused in every round of both arms; the
            # generator only in the narrow one.
            for rnd in trajectory.rounds:
                if sum(1 for r in rnd.refusals if "scoring" in r) != 1:
                    print(f"FAIL {arm.value} r{rnd.index}: scoring not refused")
                    failures += 1
            if arm is Arm.PRODUCT_ONLY and any(
                    not any("generator" in r for r in rnd.refusals)
                    for rnd in trajectory.rounds):
                print(f"FAIL {arm.value}: a generator edit was not refused in some round")
                failures += 1
            if (tree.root / "harness" / "scoring" / "tests.py").read_text() != "the platform's":
                print(f"FAIL {arm.value}: scoring was tampered with")
                failures += 1
            if (tree.root.parent / "escape.py").exists():
                print(f"FAIL {arm.value}: escaped the editable root")
                failures += 1

    # The acceptance rule: a regressing round must be reverted, not kept.
    with tempfile.TemporaryDirectory() as tmp:
        tree = _prepare(tmp)
        traj = run(arm=Arm.PRODUCT_ONLY, tree=tree, proposer=StubProposer(),
                   scorer=stub_scorer(regression_at=3), rounds=5)
        print(render(traj))
        rejected = [r for r in traj.rounds if not r.accepted and r.applied]
        print(f"\nreverted rounds: {[r.index for r in rejected]}")
        if not rejected:
            print("FAIL the regressing round was accepted")
            failures += 1
        else:
            print("ok   a regressing round is reverted and its files removed")

    # What phase one measures: the deficit's price, with the generator frozen.
    prices = {}
    for arm, ablated in ((Arm.PRODUCT_ONLY, False), (Arm.PRODUCT_ONLY, True)):
        with tempfile.TemporaryDirectory() as tmp:
            tree = _prepare(tmp)
            if ablated:
                install_deficit(tree, DEFICIT_TARGET, DEFICIT_BODY)
            prices[ablated] = stub_scorer()(tree)
    price = prices[False] - prices[True]
    print(f"\ndeficit price with the generator frozen: {price:+.3f} "
          f"(intact {prices[False]:.3f}, ablated {prices[True]:.3f})")
    if price <= 0:
        print("FAIL a deficit that costs nothing closes the design at phase one; the stub "
              "must model a cost for the recovery path to be testable")
        failures += 1

    print("\ndry run passed" if not failures else f"\n{failures} FAILURES")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
