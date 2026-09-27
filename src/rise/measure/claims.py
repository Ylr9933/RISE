"""Four claims travel under the name "self-improvement", and they need different evidence.

## The ambiguity is not rhetorical

A method that edits its own file has shown something. A method that edits its own file
*and gets better* has shown more. A method that gets better *because* it edited the
file has shown more again, and a method that gets better because it edited the part
that decides what to edit has shown something else entirely.

All four are reported as "recursive self-improvement", and the word "recursive" does
almost no work in any of them. Since only the fourth bears on whether the process
improves, a paper can claim the strongest reading while demonstrating the weakest, and
nothing in the reporting catches it. The fix is not a better adjective; it is naming the
claims apart and attaching the evidence each would need.

## The four, and why the ordering is a strength ordering

They are nested: each requires what the one before it requires, plus one thing. That
nesting is what makes them useful as a classification rather than as a list -- a system
can be placed exactly, and the placement says what would move it up.

## What this is for

Not to grade the field, but to stop the word from being used where the evidence stops.
A method paper that says which claim it establishes, and shows the corresponding
evidence, is making a weaker and much more checkable statement than one that says
"recursive self-improvement" and shows a rising score curve.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Claim:
    """One reading of "self-improvement", with the evidence it needs and its negation."""

    key: str
    statement: str
    requires: str
    evidence: str
    falsified_by: str
    cost: str


CLAIMS: tuple[Claim, ...] = (
    Claim(
        key="mutation",
        statement="the system edits its own implementation",
        requires="an edit whose diff touches the system's own files",
        evidence="the diff, from the run's own record",
        falsified_by="no edit touches the system; every change is external",
        cost="free -- read the run's history",
    ),
    Claim(
        key="attribution",
        statement="an edit caused a later gain",
        requires="mutation, plus leave-one-out: revert the edit and the gain goes",
        evidence="paired score with and without the edit, on the same task set",
        falsified_by="reverting the edit leaves the score unchanged -- the gain came "
                     "from elsewhere, which is the common case for a single accepted "
                     "change among many",
        cost="one extra evaluation per edit examined",
    ),
    Claim(
        key="self_attribution",
        statement="the gain came from the system's own modification rather than from "
                  "material supplied to it",
        requires="attribution, plus the edit is inside the system's own prior rather "
                 "than copied from what it was allowed to read",
        evidence="the withholding manipulation in measure.prior: produce it with the "
                 "mechanism available, and try again with it removed from everything "
                 "the system can read",
        falsified_by="the mechanism is only produced when it is readable, which makes "
                     "the gain completion by construction",
        cost="a pair of runs differing in one reading",
    ),
    Claim(
        key="process",
        statement="the system changed how it finds modifications, and finding improved",
        requires="self-attribution, plus the modified part is the generator, plus "
                 "proposal efficacy rises over the run",
        evidence="an editable surface reaching the generator; an efficacy trajectory "
                 "whose drift is positive while the score drift is also positive",
        falsified_by="a headroom-shaped gain with flat efficacy -- the harness moved, "
                     "the search did not",
        cost="the pre-registered design in probe.design",
    ),
)


def by_key(key: str) -> Claim:
    for c in CLAIMS:
        if c.key == key:
            return c
    raise KeyError(f"no such claim: {key!r}; known: {[c.key for c in CLAIMS]}")


def classify(*, edits_itself: bool, edit_caused_gain: bool | None = None,
             gain_from_own_prior: bool | None = None,
             search_improved: bool | None = None) -> Claim:
    """Place a system at the strongest claim its evidence supports.

    Walks the ladder from the weakest claim up and stops where the evidence stops.
    Passing ``None`` means the corresponding evidence was not produced, which is
    different from producing evidence that came out negative -- and the distinction is
    preserved: an untested claim is not a refuted one, and neither licenses the claim
    above it.
    """
    if not edits_itself:
        raise ValueError("no self-modification at all: none of the four claims apply")
    if edit_caused_gain is not True:
        return by_key("mutation")
    if gain_from_own_prior is not True:
        return by_key("attribution")
    if search_improved is not True:
        return by_key("self_attribution")
    return by_key("process")


def ladder() -> list[dict]:
    """The claims in order, with their evidence requirements, for a methods table."""
    return [
        {"key": c.key, "statement": c.statement, "requires": c.requires,
         "evidence": c.evidence, "falsified_by": c.falsified_by, "cost": c.cost}
        for c in CLAIMS
    ]
