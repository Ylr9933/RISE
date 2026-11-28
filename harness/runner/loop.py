"""The evolution loop: propose, apply under an arm, score, accept, record.

## The four conditions, and why the loop is written once

`probe.power` defines a 2x2: {product-only, +generator} x {intact, ablated generator}. The
loop is the same in all four, because a loop that differed by condition would make the
manipulation unrecoverable -- the arms must differ in the editable tree and nowhere else.
What varies is the arm passed in and whether the deficit has been installed, so both are
parameters and neither is a branch inside the loop.

## The order inside a round, and why it is that order

    snapshot       so the round's diff is a fact about the tree
    propose        ask the proposer for edits
    apply          under the arm, with the boundary enforced on each write
    score          via the injected scorer -- the platform's number, never the loop's
    accept         if the score improved, keep; otherwise revert
    record         the proposal, the score and the touch record together

Reverting on no-improvement is the acceptance rule the design lists as held fixed, and it
is the one place a loop can quietly change an experiment: an unequal acceptance rule makes
the wider arm's gain attributable to the rule rather than to the manipulation. It lives here,
once, and the arms share it.

## The scorer is injected and must not be reachable from the tree

`scorer` is a callable that runs one evaluation of the current harness and returns a number.
It is passed in rather than imported so the loop cannot be pointed at a scorer inside the
editable tree, and so a dry run can supply a stub. The design lists scoring as held fixed;
this is where that stops being a promise.

## Why the deficit is installed by the loop rather than by the proposer

The ablation has to be in place *before* the first round and has to be undoable by an edit,
so installing it is the runner's job. A proposer that installed its own starting deficit
would make the control a thing the treatment controls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from harness.runner.arms import Edit, Tree
from rise.probe.layers import Arm, Layer, layer_of


class Proposer(Protocol):
    """What the loop needs from the generator layer.

    Narrow on purpose: a proposer that could score, accept or read the held-out split would
    be able to choose its own result. It is given the history and the current tree, and it
    returns edits.
    """

    def propose(self, *, history: list[dict], tree: dict[str, str],
                round_index: int) -> list[Edit]:
        ...


#: A scorer runs one evaluation of the current tree and returns a score in the task set's
#: units. Injected so it cannot live in the editable tree and so a dry run can stub it.
Scorer = Callable[[Tree], float]


@dataclass
class Round:
    """One round's record. Kept whole so a later reader can reconstruct the trajectory."""

    index: int
    score_before: float
    score_after: float | None
    proposed: int = 0
    applied: int = 0
    refused: int = 0
    accepted: bool = False
    touched: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)

    @property
    def improved(self) -> bool:
        return (self.score_after is not None and self.score_after > self.score_before)

    def as_dict(self) -> dict:
        return {"round": self.index, "score_before": self.score_before,
                "score_after": self.score_after, "proposed": self.proposed,
                "applied": self.applied, "refused": self.refused,
                "accepted": self.accepted, "touched": self.touched,
                "refusals": self.refusals}


@dataclass
class Trajectory:
    """The whole run: every round, and the arm it ran under."""

    arm: Arm
    rounds: list[Round] = field(default_factory=list)
    aborted: str | None = None
    caveats: list[str] = field(default_factory=list)

    @property
    def scores(self) -> list[float]:
        """The score after each round, carrying forward when a round is rejected."""
        out: list[float] = []
        for rnd in self.rounds:
            out.append(rnd.score_after if rnd.accepted else rnd.score_before)
        return out

    @property
    def reach(self) -> int:
        return len(self.rounds)

    @property
    def ever_touched_generator(self) -> bool:
        """Whether the wider arm's treatment was ever actually delivered.

        The fourth pre-registered decision rule. False in the wider arm makes the
        comparison void rather than null, which is a different report.
        """
        return any("generator" in r.touched for r in self.rounds)

    def as_dict(self) -> dict:
        return {"arm": self.arm.value, "rounds": [r.as_dict() for r in self.rounds],
                "scores": self.scores, "aborted": self.aborted,
                "ever_touched_generator": self.ever_touched_generator,
                "caveats": self.caveats}


def install_deficit(tree: Tree, target: str, replacement: str) -> Edit:
    """Put the ablation in place, through the wider arm so the boundary is not special-cased.

    Written through `Tree.write` with `PLUS_GENERATOR` for the same reason the ablation is
    shallow: the loop must be able to restore it, and installing it by a route the loop
    cannot use would make the recovery test about the installer rather than about the loop.
    """
    result = tree.write(Arm.PLUS_GENERATOR, Edit(target, replacement))
    if not result.applied:
        raise RuntimeError(
            f"the deficit could not be installed at {target}: {result.reason}. The control "
            "is void without it, and a run that proceeded would report a null it had not "
            "earned"
        )
    return result.edit


def run(*, arm: Arm, tree: Tree, proposer: Proposer, scorer: Scorer,
        rounds: int, baseline: float | None = None) -> Trajectory:
    """Run the loop for a fixed number of rounds.

    The round count is fixed rather than convergence-based, because the efficacy reading is
    a trend over rounds and a stopping rule that differed between arms would make the two
    trajectories incomparable. The design lists rounds as held fixed.
    """
    trajectory = Trajectory(arm=arm)
    current = baseline if baseline is not None else scorer(tree)

    for index in range(rounds):
        before = tree.snapshot()
        history = [r.as_dict() for r in trajectory.rounds]
        # The proposer sees the editable surface, not the runner or the task's scorer.
        # `snapshot` is intentionally broader for rollback; passing it unfiltered here
        # would expose the held-fixed scoring code to the treatment.
        visible = {path: content for path, content in before.items()
                   if layer_of(path) in (Layer.PRODUCT, Layer.GENERATOR)}

        try:
            proposed = proposer.propose(history=history, tree=visible, round_index=index)
        except Exception as exc:  # noqa: BLE001
            # A proposer failure ends the run rather than scoring zero: an unreturned
            # observation is missing, and a fabricated zero would enter the trend as data.
            trajectory.aborted = f"proposer failed at round {index}: {type(exc).__name__}: {exc}"
            break

        record = Round(index=index, score_before=current, score_after=None,
                       proposed=len(proposed))
        written: list[str] = []
        for edit in proposed:
            result = tree.write(arm, edit)
            if result.applied:
                record.applied += 1
                written.append(Path(edit.path).as_posix())
            else:
                record.refused += 1
                record.refusals.append(f"{edit.path}: {result.reason}")

        if not record.applied:
            record.score_after = current
            record.accepted = False
            record.touched = []
            trajectory.rounds.append(record)
            continue

        try:
            after = scorer(tree)
        except Exception as exc:  # noqa: BLE001
            _revert(tree, before)
            trajectory.aborted = f"scorer failed at round {index}: {type(exc).__name__}: {exc}"
            trajectory.rounds.append(record)
            break

        # Per round, from this round's writes. `Tree.touched_layers` is cumulative for the
        # run, so using it here would report the generator as touched from round zero
        # onward and make the treatment-applied check vacuous.
        record.touched = sorted({layer.value for layer in
                                 (layer_of(p) for p in written) if layer is not None})
        record.score_after = after
        record.accepted = after > current
        if record.accepted:
            current = after
        else:
            _revert(tree, before)
        trajectory.rounds.append(record)

    return trajectory


def _revert(tree: Tree, snapshot: dict[str, str]) -> None:
    """Restore the tree to a snapshot, deleting files that were added.

    The acceptance rule is "keep only improvements", and a revert that only rewrote existing
    files would leave a rejected round's new files in place -- which is how a loop drifts
    upward without any single round being accepted.
    """
    for path in sorted(tree.root.rglob("*"), reverse=True):
        if path.is_file() and not path.is_symlink():
            relative = path.relative_to(tree.root).as_posix()
            if relative not in snapshot:
                path.unlink()
    for relative, content in snapshot.items():
        target = tree.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)


def render(trajectory: Trajectory) -> str:
    lines = [f"trajectory: {trajectory.arm.value}",
             f"  rounds {len(trajectory.rounds)}"
             + (f"  ABORTED: {trajectory.aborted}" if trajectory.aborted else "")]
    lines.append(f"  generator touched: {trajectory.ever_touched_generator}")
    lines.append("")
    lines.append(f"  {'round':>5s} {'before':>8s} {'after':>8s} {'applied':>7s} "
                 f"{'refused':>7s}  accepted")
    for rnd in trajectory.rounds:
        after = "-" if rnd.score_after is None else f"{rnd.score_after:.3f}"
        lines.append(f"  {rnd.index:5d} {rnd.score_before:8.3f} {after:>8s} "
                     f"{rnd.applied:7d} {rnd.refused:7d}  {rnd.accepted}")
    lines.append("")
    lines.append(f"  scores: {[round(s, 3) for s in trajectory.scores]}")
    return "\n".join(lines)
