"""The escalation: one verdict from three discriminators of different cost.

## Why a ladder and not a checklist

Three independent discriminators fail differently, which is what makes them worth
combining -- but combining them as a checklist would throw away the fact that they
cost wildly different amounts. The first needs no experiment, the second needs numbers
another paper may already have published, the third needs a run. So they are ordered,
and the order is the method:

    reachability    free        can REFUTE improvement outright
    headroom        published   can make completion SUFFICIENT
    compounding     two runs    can REFUTE improvement if nothing carries over
    efficacy        a run       can distinguish improving search from fixed recipe

Compounding sits between headroom and efficacy because it is a *necessary* condition
that can be checked more cheaply than efficacy: a method whose second run finds nothing
the first had not cannot be improving, whatever its efficacy trajectory would have
looked like. A null there closes the case without analysing any trajectory.

Each rung is only reached if the one below it did not settle the question, which means
a claim can be killed at the cheapest possible point. Most of the recorded field dies
at rung one, and saying so costs nothing.

## One-sided on purpose

The ladder never returns "self-improvement confirmed", because that is not decidable:
establishing that a mechanism is absent from the literature is not something a
measurement can do. What it returns is either a refutation or a statement of what
remains unexplained, plus the next rung to climb. A verdict of "not refuted" is a
weaker claim than it sounds, and the type is named to say so.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from rise.measure.compounding import CompoundingReport
from rise.measure.discriminators import Surface, reachability
from rise.measure.efficacy import EfficacyTrajectory
from rise.measure.headroom import Signature


class Rung(str, Enum):
    REACHABILITY = "reachability"
    HEADROOM = "headroom"
    COMPOUNDING = "compounding"
    EFFICACY = "efficacy"


class Outcome(str, Enum):
    """What the ladder concluded. Deliberately not a boolean."""

    REFUTED = "refuted"
    """A structural fact rules self-improvement out. Nothing further is needed."""

    COMPLETION_SUFFICIENT = "completion_sufficient"
    """The headroom signature is strong enough that completion explains the gain and
    no mechanism beyond it is required to."""

    UNEXPLAINED = "unexplained"
    """The available evidence does not support the completion reading. This is where
    the interesting cases live, and it is not a claim of self-improvement."""

    UNREADABLE = "unreadable"
    """The evidence needed for a verdict was not supplied. Distinct from
    ``UNEXPLAINED``, which means evidence was supplied and did not fit."""


@dataclass
class Verdict:
    outcome: Outcome
    stopped_at: Rung | None
    reasoning: str
    next_rung: Rung | None = None
    evidence: dict = field(default_factory=dict)

    @property
    def refuted(self) -> bool:
        return self.outcome is Outcome.REFUTED

    def as_dict(self) -> dict:
        return {
            "outcome": self.outcome.value,
            "stopped_at": self.stopped_at.value if self.stopped_at else None,
            "next_rung": self.next_rung.value if self.next_rung else None,
            "reasoning": self.reasoning,
            "evidence": self.evidence,
        }


def evaluate(*, surface: Surface | None = None,
             headroom: Signature | None = None,
             compounding: CompoundingReport | None = None,
             efficacy: EfficacyTrajectory | None = None) -> Verdict:
    """Run the ladder, cheapest rung first, and stop as soon as one settles it.

    Stopping early is the point rather than an optimisation: a rung that settles the
    question makes the ones above it unnecessary, and spending a run to learn what a
    file already said is the failure this ordering exists to prevent.
    """
    # Rung 1 -- structure. Free, and able to refute outright.
    if surface is not None:
        report = reachability(surface)
        if report.excluded_verdicts:
            return Verdict(
                outcome=Outcome.REFUTED,
                stopped_at=Rung.REACHABILITY,
                reasoning=report.reasoning,
                evidence=report.as_dict(),
            )

    # Rung 2 -- the headroom signature. Cheap if the numbers are published.
    if headroom is not None and headroom.n >= 3:
        if headroom.headroom_is_sufficient:
            return Verdict(
                outcome=Outcome.COMPLETION_SUFFICIENT,
                stopped_at=Rung.HEADROOM,
                reasoning=(
                    f"gain scales with remaining headroom: slope {headroom.slope:+.3f}, "
                    f"r-squared {headroom.r_squared:.3f} over n={headroom.n}. Completion "
                    "explains the gain and no further mechanism is required to."
                ),
                next_rung=Rung.EFFICACY,
                evidence=headroom.as_dict(),
            )

    # Rung 3 -- does anything carry over between runs? A null refutes.
    if compounding is not None:
        if compounding.verdict == "source_exhausted":
            return Verdict(
                outcome=Outcome.REFUTED,
                stopped_at=Rung.COMPOUNDING,
                reasoning=(
                    "the second run found nothing the first had not "
                    f"(signal {compounding.signal:+.2f} against a control arm). Whatever "
                    "the gain came from was not replenished, so the method does not "
                    "improve its own reach -- and this needed no dictionary and no claim "
                    "about the literature."
                ),
                evidence=compounding.as_dict(),
            )
        if compounding.verdict == "no_gain_to_explain":
            return Verdict(
                outcome=Outcome.UNREADABLE,
                stopped_at=Rung.COMPOUNDING,
                reasoning=(
                    "the full-budget run gained nothing, so there is no source to "
                    "exhaust and the comparison is void rather than negative"
                ),
                evidence=compounding.as_dict(),
            )
        # `carries_over` is necessary and not sufficient -- a method can carry a longer
        # list of memorised tricks -- so it settles nothing. The ladder records it and
        # continues to efficacy.

    # Rung 4 -- does the search itself improve? Needs a run and its trajectory.
    if efficacy is not None and efficacy.rounds >= 5:
        return Verdict(
            outcome=(Outcome.UNEXPLAINED
                     if efficacy.search_improves else Outcome.COMPLETION_SUFFICIENT),
            stopped_at=Rung.EFFICACY,
            reasoning=(
                f"proposal efficacy drift {efficacy.drift:+.5f} against score drift "
                f"{efficacy.drift_score:+.2f} over {efficacy.rounds} rounds: "
                + ("later proposals land better than earlier ones, which a fixed "
                   "recipe does not produce"
                   if efficacy.search_improves else
                   "the search does not improve while the score may, which is the "
                   "completion reading")
            ),
            evidence={
                **efficacy.as_dict(),
                "compounding": compounding.as_dict() if compounding else None,
            },
        )

    # Nothing settled it. Name the missing rung rather than guessing.
    missing = []
    if surface is None:
        missing.append(Rung.REACHABILITY)
    if headroom is None or headroom.n < 3:
        missing.append(Rung.HEADROOM)
    if compounding is None:
        missing.append(Rung.COMPOUNDING)
    if efficacy is None or efficacy.rounds < 5:
        missing.append(Rung.EFFICACY)
    return Verdict(
        outcome=Outcome.UNREADABLE,
        stopped_at=None,
        reasoning=(
            "no rung produced a verdict; missing evidence for "
            + ", ".join(r.value for r in missing)
            + ". This is not evidence of self-improvement -- it is the absence of "
            "evidence either way, and the two must not be reported alike."
        ),
        next_rung=missing[0] if missing else None,
    )
