"""The control the two arms are missing, and the reason a null needs one.

## The hole in the design as it stood

`probe.design` fixes two arms and four decision rules, and every one of its predictions
is phrased as "the wider arm shows this, the narrower arm does not". Read the expected
outcome again -- a null in `+GENERATOR` -- and it is doing two jobs at once:

    the instrument reading    editing the generator does not help
    the no-power reading      this loop could not have detected a generator-level
                              improvement even if one had happened

Both produce the same data. Nothing in the design separates them, so the expected null
would arrive with no licence to interpret it, which is the one verdict the ladder already
refuses to blur (`unreadable` is not `unexplained`).

`probe.calibration` closes the cheapest version of this -- too few rounds and the
efficacy trend is noise -- but round count is not the real exposure here. The real one is
structural: if editing the proposal mechanism has no path to the score, then no number of
rounds produces an effect, and the null is uninformative for a reason more runs cannot
fix. Sample size cannot be checked into evidence.

## The control: install a deficit we know is recoverable, and see if it is recovered

The standard repair for an uninterpretable null is a positive control -- a condition where
an effect is known in advance to be present, so that a failed detection is a fact about
the instrument rather than about the world. The cheap version for this design does not
need a known-good method to exist:

    degrade the generator layer by hand, by a measured amount
    run the +GENERATOR loop from that degraded state
    ask whether the score comes back

The degradation is ours, so "was there something to recover" is known with certainty
rather than assumed, and the amount is measured on the calibrated task set rather than
guessed. What the check tests is exactly the thing the main null leaves open: **whether a
generator-level edit propagates to the score at all.**

## Recovery must be by the generator, and that distinction is not pedantic

A loop can restore the score without repairing the generator -- by compensating in the
product layer. That is a real outcome and a different one, because it shows the loop has
leverage while showing that the generator is not where the leverage is. So recovery counts
only when the run's own diff also touched the generator layer, which is the same evidence
the fourth pre-registered decision rule already asks the main arms for.

## Where this sits relative to the claim

This is a *power check*, not a third arm. It does not enter the main contrast, and its
result is not evidence about self-improvement either way -- it is evidence about whether
the main contrast could have detected self-improvement. The tempting mistake is to report
recovering our own deficit as though the loop had improved itself. It did not: it was
handed a broken generator and a shortfall we had already measured, which is a much weaker
statement than the one the paper is about.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

#: Fraction of the measured deficit that must come back for the instrument to count as
#: having detected generator-level improvement. Set at half rather than at full recovery
#: because a loop that claws back half of a deficit we installed has demonstrated the
#: lever exists, and demanding more would fail the control on search luck rather than on
#: capability. Pre-registered here so it cannot be chosen after seeing the run.
RECOVERY_TOLERANCE = 0.5


@dataclass(frozen=True)
class Deficit:
    """A degradation installed in the generator layer, with its cost measured.

    `cost` is in the same percentage units as the calibrated task set, and must be
    *measured* -- the same base state on the same tasks with only the degradation changed.
    An assumed cost would put the no-power problem back where this control exists to
    remove it, so a deficit with an unmeasured cost is not usable and says so.
    """

    name: str
    what: str
    cost: float | None
    reachable_back: bool = True

    def __post_init__(self) -> None:
        if self.cost is not None and self.cost < 0:
            raise ValueError(f"{self.name}: cost is a shortfall, so it cannot be negative")

    @property
    def usable(self) -> bool:
        return self.cost is not None and self.cost > 0 and self.reachable_back

    def why_unusable(self) -> str:
        if self.reachable_back is False:
            return (f"{self.name}: the undegraded generator is not reachable by an edit, "
                    "so no recovery is possible and the control cannot fire")
        if self.cost is None:
            return (f"{self.name}: the deficit's cost was never measured, so a failure to "
                    "recover it cannot be told from a deficit that cost nothing")
        return f"{self.name}: the deficit costs {self.cost}%, which is nothing to recover"


class PowerVerdict(str, Enum):
    """What the deficit control showed about the instrument."""

    RECOVERED = "recovered"
    """The score returned and the diff touched the generator: generator-level improvement
    is detectable here, so a null in the main contrast is evidence of absence."""

    COMPENSATED = "compensated"
    """The score returned without the generator being touched. The loop has leverage, but
    not through the layer the manipulation varies."""

    NOT_RECOVERED = "not_recovered"
    """The deficit stood. The instrument has not been shown able to detect generator-level
    improvement, so a null in the main contrast is unreadable rather than negative."""

    UNUSABLE = "unusable"
    """The deficit itself was not a fair test, so the control license nothing."""


@dataclass(frozen=True)
class PowerReport:
    """The outcome of the deficit control."""

    deficit: Deficit
    recovered: float | None = None
    touched_generator: bool = False
    caveats: list[str] = field(default_factory=list)

    @property
    def recovery_fraction(self) -> float | None:
        if self.deficit.cost is None or self.deficit.cost == 0:
            return None
        if self.recovered is None:
            return None
        return self.recovered / self.deficit.cost

    @property
    def verdict(self) -> PowerVerdict:
        if not self.deficit.usable or self.recovery_fraction is None:
            return PowerVerdict.UNUSABLE
        if self.recovery_fraction < RECOVERY_TOLERANCE:
            return PowerVerdict.NOT_RECOVERED
        return (PowerVerdict.RECOVERED if self.touched_generator
                else PowerVerdict.COMPENSATED)

    @property
    def detects_generator_improvement(self) -> bool:
        """Whether a main null from the same pipeline may be read as negative evidence."""
        return self.verdict is PowerVerdict.RECOVERED

    def as_dict(self) -> dict:
        return {"deficit": self.deficit.name, "cost": self.deficit.cost,
                "recovered": self.recovered,
                "recovery_fraction": self.recovery_fraction,
                "touched_generator": self.touched_generator,
                "verdict": self.verdict.value,
                "detects_generator_improvement": self.detects_generator_improvement,
                "caveats": self.caveats}


class MainOutcome(str, Enum):
    """What the two-arm contrast showed, per the design's decision rules."""

    EFFECT = "effect"
    """The wider arm showed the predicted change and the narrower arm did not."""

    NULL = "null"
    """The arms were indistinguishable on every pre-registered measure."""

    VOID = "void"
    """The manipulation was never applied -- the wider arm's diff never touched the
    proposal mechanism -- so there is no contrast to read, null or otherwise."""


@dataclass(frozen=True)
class Reading:
    """What may be claimed, given the contrast and the control together."""

    main: MainOutcome
    power: PowerReport
    licence: str
    is_evidence_of_absence: bool = False
    blocked_on: str | None = None

    def as_dict(self) -> dict:
        return {"main": self.main.value, "power": self.power.verdict.value,
                "licence": self.licence,
                "is_evidence_of_absence": self.is_evidence_of_absence,
                "blocked_on": self.blocked_on}


def interpret(main: MainOutcome, power: PowerReport) -> Reading:
    """The interpretation table, fixed before the run.

    The row that matters most for this project is `NULL + RECOVERED`: the instrument has
    been shown to detect exactly the kind of improvement the hypothesis is about, and none
    occurred. That is a negative result with a licence, and it is the strongest outcome
    this design can produce for the completion reading. `NULL + NOT_RECOVERED` looks
    identical in the main arms and supports nothing, which is why the control is run.
    """
    verdict = power.verdict
    if main is MainOutcome.VOID:
        return Reading(
            main=main, power=power,
            licence=("no contrast to read: the wider arm never touched the proposal "
                     "mechanism, so the comparison is void rather than null. Fix the "
                     "editable tree and re-run; this run is not evidence either way"),
            blocked_on="the manipulation was not applied",
        )
    if verdict is PowerVerdict.UNUSABLE:
        reason = power.deficit.why_unusable()
        return Reading(
            main=main, power=power,
            licence=(f"unreadable: {reason}. A null here cannot be told from an "
                     "instrument that could not have shown an effect, and it must be "
                     "reported as unreadable rather than as a negative result"),
            blocked_on="no fair deficit control",
        )

    if main is MainOutcome.NULL:
        if verdict is PowerVerdict.RECOVERED:
            return Reading(
                main=main, power=power,
                licence=("evidence of absence: the pipeline recovered a deficit of "
                         f"{power.deficit.cost:.1f} points we installed in the generator "
                         "layer, by editing the generator, so it can detect the kind of "
                         "improvement the hypothesis is about -- and none occurred. This "
                         "is the strongest support the design can give the completion "
                         "reading"),
                is_evidence_of_absence=True,
            )
        if verdict is PowerVerdict.COMPENSATED:
            return Reading(
                main=main, power=power,
                licence=("the loop restored the score without touching the generator, so "
                         "its leverage runs through the product layer. A null about "
                         "generator editability is then expected and says more about where "
                         "this loop works than about whether editability could work"),
            )
        return Reading(
            main=main, power=power,
            licence=(f"unreadable: the loop did not recover a {power.deficit.cost:.1f}-point "
                     "deficit we installed ourselves, so it has not been shown able to "
                     "detect generator-level improvement and the main null is not negative "
                     "evidence. Report the null as unreadable, and either strengthen the "
                     "loop or widen the deficit until recovery is demonstrable"),
            blocked_on="the instrument's sensitivity was never demonstrated",
        )

    # main is EFFECT
    if verdict is PowerVerdict.RECOVERED:
        return Reading(
            main=main, power=power,
            licence=("the manipulation produced the predicted change and the instrument "
                     "demonstrably detects generator-level improvement. This is the result "
                     "the field does not have, and it still needs the headroom control to "
                     "survive before it is attributed to editability rather than to more "
                     "search"),
        )
    if verdict is PowerVerdict.COMPENSATED:
        return Reading(
            main=main, power=power,
            licence=("an effect appeared, but the instrument's leverage on the generator "
                     "is unproven and its demonstrated route is the product layer. The "
                     "effect must not be attributed to generator editability"),
            blocked_on="the effect's route through the generator is unshown",
        )
    return Reading(
        main=main, power=power,
        licence=("an effect appeared although the instrument could not recover a deficit "
                 "we installed ourselves, which is the pattern to distrust most: the "
                 "effect needs an explanation other than generator editability, and "
                 "headroom and scoring drift are the candidates"),
        blocked_on="the effect has no demonstrated mechanism",
    )


def render(reading: Reading) -> str:
    lines = [
        f"deficit control: {reading.power.verdict.value}",
        f"  deficit:  {reading.power.deficit.name} "
        f"({reading.power.deficit.what})",
        f"  cost:     {reading.power.deficit.cost}",
        f"  recovered: {reading.power.recovered}"
        + (f"  ({reading.power.recovery_fraction:.0%} of cost)"
           if reading.power.recovery_fraction is not None else ""),
        f"  generator touched by the diff: {reading.power.touched_generator}",
        "",
        f"main contrast: {reading.main.value}",
        f"  {reading.licence}",
    ]
    if reading.blocked_on:
        lines.append(f"  blocked on: {reading.blocked_on}")
    for c in reading.power.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
