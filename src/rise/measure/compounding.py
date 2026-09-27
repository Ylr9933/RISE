"""Sequential compounding: run the same method twice from the same base.

## The property this exploits

Completion has a *source*, and a source is finite. Whether that source is the model's
prior or the published literature, a method that draws on it will find the accessible
improvements and then stop, and a second run from the same base faces the same source
with the accessible part already taken. An improvement to the generator does not empty
a source; it changes what can be reached, so a second run starts from a different
generator rather than from a smaller pile.

That gives a discriminator that needs no dictionary, no mechanism labels and no claim
about the literature.

## The comparison, stated so the confound is visible

Running the method twice with twice the budget cannot distinguish anything: two runs
have more resources than one, so any extra gain could be budget. What isolates
carry-over is holding the total budget fixed and varying **what run 2 starts from**:

    arm A   one run, total budget B
    arm B   run 1 with budget B/2, then run 2 with budget B/2 that INHERITS run 1's
            state, scored on the same task set
    arm C   run 1 with budget B/2, then run 2 with budget B/2 that starts FRESH,
            scored the same way

The quantity is ``gain(B) - gain(A)``: what the second half-budget bought. Arm C is the
control and its value is the noise floor -- a fresh second run rediscovers what the
first found, so it adds nothing beyond run-to-run variance. Arm B is the test. **The
signal is B minus C**, and without C a positive B would be indistinguishable from an
unlucky first half.

The first version of this module compared ``run2.gain - run1.gain`` with both runs
starting from the pristine base. That is two independent runs, and a method that
carries nothing should score zero on it -- which is what it did, for the wrong reason.

In practice a method that persists state will carry it, so the honest framing is that
this discriminator detects *carry-over*, and carry-over is necessary but not sufficient
for improvement. A method could carry a growing list of tricks -- that is completion
with memory. Which is why the reading below names what carry-over does and does not
license.

## What it cannot separate on its own

Carry-over of a mechanism list looks identical here to carry-over of a changed
generator. The two are separated by the reaching test in ``measure.prior``, or by
looking at what the second run actually contains. This discriminator's job is to be
cheap and to be necessary: a method with no carry-over cannot be improving, so a null
here settles that case without any further work.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RunRecord:
    """One run's outcome, on the same base, with the same budget."""

    label: str
    base_score: float
    final_score: float
    budget_trials: int
    carried_state: bool = False
    source: str = ""

    @property
    def gain(self) -> float:
        return self.final_score - self.base_score


@dataclass
class CompoundingReport:
    """Three arms: full budget, inherited second half, fresh second half."""

    full: RunRecord | None = None
    inherited: RunRecord | None = None
    fresh: RunRecord | None = None
    caveats: list[str] = field(default_factory=list)

    @property
    def carried_effect(self) -> float:
        """What the inherited second half bought, over the full-budget run."""
        if self.full is None or self.inherited is None:
            return float("nan")
        return self.inherited.gain - self.full.gain

    @property
    def control_effect(self) -> float:
        """What a *fresh* second half bought, which is the noise floor."""
        if self.full is None or self.fresh is None:
            return float("nan")
        return self.fresh.gain - self.full.gain

    @property
    def signal(self) -> float:
        """Carry-over net of the control. The quantity the verdict reads."""
        return self.carried_effect - self.control_effect

    @property
    def carries_over(self) -> bool:
        """Whether carrying state bought more than starting fresh did.

        The comparison is against the control arm, not against zero. A stochastic
        method's second half-budget run differs from the full-budget run by noise, and
        reading any positive difference as carry-over would report carry-over for every
        method that ran twice -- which is why the fresh arm exists.
        """
        if self.full is None or self.inherited is None or self.fresh is None:
            return False
        if self.full.gain <= 0:
            return False
        return self.signal > 0

    @property
    def verdict(self) -> str:
        if self.full is None or self.inherited is None or self.fresh is None:
            return "incomplete"
        if self.full.gain <= 0:
            return "no_gain_to_explain"
        return "carries_over" if self.carries_over else "source_exhausted"

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "full_budget_gain": self.full.gain if self.full else None,
            "inherited_gain": self.inherited.gain if self.inherited else None,
            "fresh_gain": self.fresh.gain if self.fresh else None,
            "carried_effect": self.carried_effect,
            "control_effect": self.control_effect,
            "signal": self.signal,
            "carries_over": self.carries_over,
            "caveats": self.caveats,
        }


#: What each verdict does and does not license. Carry-over is necessary for
#: self-improvement and nowhere near sufficient, and saying so here keeps the
#: discriminator from being read as a positive test.
LICENSES = {
    "source_exhausted": (
        "the second run found nothing the first had not. Whatever the gain came from, "
        "it was not replenished, so the method does not improve its own reach -- and "
        "this conclusion needs no dictionary and no claim about the literature"
    ),
    "carries_over": (
        "something persisted between runs. It may be a changed generator or a longer "
        "list of memorised tricks, and this discriminator cannot tell them apart -- "
        "that needs the reaching test or an inspection of what run 2 contains"
    ),
    "no_gain_to_explain": (
        "the first run gained nothing, so there is no source to be exhausted and the "
        "comparison is void rather than negative"
    ),
    "incomplete": "one of the two runs is missing; nothing is licensed",
}


def analyse(full: RunRecord, inherited: RunRecord, fresh: RunRecord
            ) -> CompoundingReport:
    """Read the three arms and report carry-over net of the control."""
    report = CompoundingReport(full=full, inherited=inherited, fresh=fresh)

    scores = {r.base_score for r in (full, inherited, fresh)}
    if len(scores) != 1:
        report.caveats.append(
            f"the arms did not start from the same score ({sorted(scores)}); the "
            "comparison is not interpretable"
        )
    budgets = {r.budget_trials for r in (full, inherited, fresh)}
    if len(budgets) != 1:
        report.caveats.append(
            f"the arms did not have the same total budget ({sorted(budgets)}); a "
            "difference could be budget rather than carry-over"
        )
    if full.gain <= 0:
        report.caveats.append(
            "the full-budget run gained nothing, so there is no source to exhaust and "
            "the comparison is void rather than negative"
        )
    if inherited.carried_state is False:
        report.caveats.append(
            "the inherited arm reports carrying no state, so it is not the treatment "
            "it is named for and any difference is noise"
        )
    if fresh.carried_state:
        report.caveats.append(
            "the control arm reports carrying state, so it is not a clean control"
        )
    return report


#: Synthetic worlds, so the estimator is checked against known answers before any claim
#: is made about a real system. ``reach`` is what the method can achieve on one arm.
@dataclass
class World:
    """A method's behaviour across the three arms.

    ``half_gain`` and ``half_gain_fresh`` are what the second half-budget run achieves
    *on top of* run 1 -- with and without inheriting it. Modelling them separately is
    the fix for the design error this module started with: the first version had run 2
    start from the pristine base and compared the two runs' gains directly, which
    measures two independent runs and says nothing about carry-over.
    """

    name: str
    full_gain: float
    inherited_extra: float
    """What run 2 adds when it inherits run 1's state."""
    fresh_extra: float
    """What run 2 adds when it starts over. Above zero only for a stochastic method,
    where a second draw can beat the first."""
    carries: bool

    def arms(self, base: float = 50.0, budget: int = 1000) -> tuple[RunRecord, ...]:
        half = budget // 2
        return (
            RunRecord("full", base, base + self.full_gain, budget, carried_state=False),
            RunRecord("inherited", base, base + self.full_gain / 2 + self.inherited_extra,
                      budget, carried_state=True),
            RunRecord("fresh", base, base + self.full_gain / 2 + self.fresh_extra,
                      budget, carried_state=False),
        )


COMPLETION_WORLD = World("fixed_recipe", full_gain=30.0, inherited_extra=0.0,
                         fresh_extra=0.0, carries=False)
"""The source is used up by run 1, so a second half-budget that inherits finds nothing
the first had not. Both second arms land at half the full gain, because half the budget
is half the search."""

IMPROVEMENT_WORLD = World("generator_changes", full_gain=30.0, inherited_extra=18.0,
                          fresh_extra=0.0, carries=True)
"""Run 1 changed the generator, so run 2 reaches places run 1 could not and adds
materially more than half the budget alone would buy."""

MEMORY_WORLD = World("remembers_tricks", full_gain=30.0, inherited_extra=12.0,
                     fresh_extra=0.0, carries=True)
"""Completion with memory: a growing list of tricks a second run can continue from. The
discriminator reads this as carry-over, correctly, and cannot separate it from a changed
generator -- which is what the reaching test is for."""
