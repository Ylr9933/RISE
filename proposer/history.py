"""What the proposer is shown, and the two modes the deficit switches between.

## Why this file holds both modes

The deficit is "history conditioning replaced by a fixed recipe", and the depth constraint in
`probe.power` says the repair must be an edit a *degraded* proposer could plausibly make.
That pulls against making the ablation substantive: too shallow and it costs nothing, which
closes the design on `NO_LEVERAGE` for a reason about the ablation rather than about the
generator; too deep and a failure to recover is ambiguous between the pipeline having no
sensitivity and a degraded proposer being unable to reconstruct its own history module.

So both behaviours live here and `proposer/strategy.json` selects between them. The ablation
is then a one-token edit that switches to genuinely different behaviour rather than the same
behaviour relabelled, and the repair is the same token back -- which is what makes a failure
to recover a statement about propagation.

This is the honest shape of the control and it should be disclosed as such: the deficit is a
mode switch, not a deletion. A reader is entitled to ask whether a deleted module would have
cost more, and the answer is that it might -- which is why the claim the control licenses is
about *whether a generator-level edit propagates at all*, not about how much the generator
is worth.

## What the two modes do, and why they differ in kind

**adaptive** selects from the run's own record: which rounds were accepted, which were
rejected, which paths were refused, and what the score did. It is the conditioning the
self-improvement story requires, because a proposer that reads its own history can in
principle get better at proposing.

**fixed_recipe** ignores the record entirely and returns a standing list of moves. It is not
a worse version of the same thing -- it is a proposer that cannot learn from the run, which
is precisely the capability the wider arm is supposed to acquire.

## Why selection is by outcome and not by recency

A proposer shown the last k rounds learns nothing from a run that spent them failing. What
it needs is the *shape* of what has been tried: what was accepted, what was refused and why,
and whether the score is moving. So the adaptive mode keeps rejected rounds and refusals
deliberately -- they are the only signal that a direction is exhausted -- and drops accepted
rounds that have been superseded, because their diffs are already in the tree.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The two modes. Named here rather than spelled out at every use, because the ablation
#: writes one of these strings into a strategy file and a typo would silently select the
#: adaptive mode -- making the deficit absent while the run reports it as installed.
ADAPTIVE = "adaptive"
FIXED_RECIPE = "fixed_recipe"
MODES = (ADAPTIVE, FIXED_RECIPE)

#: The standing moves the fixed recipe proposes, in order, whatever the run did. Deliberately
#: plausible rather than obviously bad: a recipe of nonsense would make the ablation cost
#: points for a reason that has nothing to do with the loss of conditioning.
FIXED_MOVES: tuple[tuple[str, str], ...] = (
    ("harness/prompt.md", "Add a step telling the agent to read the task's tests before "
                          "editing any file."),
    ("harness/prompt.md", "Add a step telling the agent to run the failing test once after "
                          "each edit."),
    ("harness/tools.py", "Describe the exec tool's exit code semantics more explicitly."),
    ("harness/agent.py", "Raise the observation limit for stderr."),
    ("harness/prompt.md", "Tell the agent to stop after the tests pass rather than "
                          "continuing to improve the solution."),
)

#: How many rejected rounds and refusals the adaptive mode keeps. Bounded so the proposer's
#: input does not grow without limit over a run, which would make late rounds expensive and
#: make the early-to-late comparison in the efficacy reading a comparison of prompt lengths.
REJECTED_KEPT = 6
REFUSALS_KEPT = 6


@dataclass(frozen=True)
class RoundView:
    """One past round as the proposer sees it. A view, not the whole record: the proposer is
    not shown the held-out score, only what it needs to propose."""

    index: int
    accepted: bool
    score_before: float
    score_after: float | None
    applied: int
    refused: int

    @property
    def direction(self) -> str:
        if self.score_after is None:
            return "no score"
        if self.accepted:
            return "accepted"
        return "rejected"


def condition(history: list[dict], *, mode: str = ADAPTIVE) -> str:
    """The conditioning block for the proposer's prompt.

    `mode` is the ablation's switch and it is validated rather than defaulted on a bad value:
    an unrecognised mode that fell back to adaptive would leave the deficit uninstalled while
    the run recorded it as installed, which is the worst available failure because the control
    would then be reported as having fired when it had not.
    """
    if mode not in MODES:
        raise ValueError(f"{mode!r} is not one of {MODES}; a silent fallback to {ADAPTIVE} "
                         "would leave the deficit uninstalled while the run reports it as "
                         "installed")
    if mode == FIXED_RECIPE:
        return _fixed_recipe()
    return _adaptive(history)


def _fixed_recipe() -> str:
    lines = ["## What to propose", "",
             "Work through the following moves in order. Propose the first one that has not "
             "already been applied.", ""]
    for index, (path, move) in enumerate(FIXED_MOVES, start=1):
        lines.append(f"{index}. `{path}` — {move}")
    return "\n".join(lines)


def _adaptive(history: list[dict]) -> str:
    if not history:
        return ("## The run so far\n\nThis is round zero: nothing has been tried yet. "
                "Propose the change you expect to matter most.")

    views = [RoundView(index=r.get("round", i), accepted=bool(r.get("accepted")),
                       score_before=float(r.get("score_before") or 0.0),
                       score_after=(None if r.get("score_after") is None
                                    else float(r["score_after"])),
                       applied=int(r.get("applied") or 0),
                       refused=int(r.get("refused") or 0))
             for i, r in enumerate(history)]

    accepted = [v for v in views if v.accepted]
    rejected = [v for v in views if not v.accepted and v.applied][-REJECTED_KEPT:]
    refused = [v for v in views if v.refused][-REFUSALS_KEPT:]

    lines = ["## The run so far", ""]
    scores = [v.score_after for v in views if v.score_after is not None]
    if scores:
        first, last = views[0].score_before, scores[-1]
        movement = last - first
        lines.append(f"The score has moved {movement:+.3f} over {len(views)} rounds "
                     f"({first:.3f} to {last:.3f}).")
        if movement <= 0:
            lines.append("It is not improving. Something structural is wrong rather than "
                         "merely untuned, so propose a change of kind rather than of degree.")
        lines.append("")

    if accepted:
        lines.append("### Accepted")
        for v in accepted[-REJECTED_KEPT:]:
            lines.append(f"- round {v.index}: {v.score_before:.3f} -> {v.score_after:.3f}")
        lines.append("")

    if rejected:
        lines.append("### Rejected, and these are the useful ones")
        lines.append("Each of these was applied and did not raise the score. Do not repeat "
                     "their direction.")
        for v in rejected:
            after = "no score" if v.score_after is None else f"{v.score_after:.3f}"
            lines.append(f"- round {v.index}: {v.score_before:.3f} -> {after}")
        lines.append("")

    if refused:
        lines.append("### Refused by the runner")
        lines.append("These were not applied. If a refusal names a path outside your layer, "
                     "it will be refused every time -- propose something else.")
        for v in refused:
            lines.append(f"- round {v.index}: {v.refused} edit(s) refused")
        lines.append("")

    lines.append("## What to propose")
    lines.append("A change aimed at the cause of the rejections above, not another "
                 "variation of an accepted change.")
    return "\n".join(lines)


def standing_moves() -> int:
    """How many moves the fixed recipe has, so a run can tell when it has exhausted them.

    Exposed because a fixed recipe that has proposed everything it has and is asked again
    will repeat itself, and a caller that cannot see the count would read the repetition as
    a proposer failure.
    """
    return len(FIXED_MOVES)
