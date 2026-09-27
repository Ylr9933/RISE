"""The control the two arms are missing, and the reason a null needs one.

## The hole in the design as it stood

`probe.design` fixes two arms and four decision rules, and every prediction is phrased as
"the wider arm shows this, the narrower arm does not". Read the expected outcome -- a null
in `+GENERATOR` -- and it is doing two jobs at once:

    the instrument reading    editing the generator does not help
    the no-power reading      this loop could not have detected a generator-level
                              improvement even if one had happened

Both produce the same data. Nothing in the design separates them, so the expected null
would arrive with no licence to interpret it, which is the one distinction the ladder
already refuses to blur (`unreadable` is not `unexplained`).

`probe.calibration` closes the cheapest version of this -- too few rounds and the efficacy
trend is noise -- but round count is not the real exposure. The real one is structural: if
editing the proposal mechanism has no path to the score, no number of rounds produces an
effect, and the null is uninformative for a reason more runs cannot fix. Sample size
cannot be checked into evidence.

## The repair, and one thing it cannot be

The repair is a positive control: a condition where an effect is known in advance to be
present, so a failed detection is a fact about the instrument rather than about the world.
The cheap version needs no known-good method to exist -- **degrade the generator layer by
hand and ask whether the loop puts it back.**

The obvious version of this does not work, and it is worth stating because it is the
mistake to make here:

    degrade the generator, score the harness, call the drop the deficit's cost

**The generator never executes a task.** It proposes edits. Degrading it changes nothing
about a single scored run, so there is no cost to read off a base state; whatever the
generator is worth only exists once a loop has run against it. A cost measured that way
would be a number about the product layer wearing the generator's name.

## What does work: a 2x2, with the generator frozen to price the deficit

    condition   editable         generator   role
    A           product only     intact      the narrower arm of the main contrast
    D           + generator      intact      the wider arm of the main contrast
    B           product only     ablated     prices the deficit; frozen, so no repair
    C           + generator      ablated     does the loop put the generator back

The deficit is priced by **B against A**: both keep the generator frozen, so no repair is
possible and the difference is what the proposal mechanism's quality is worth to the
search. Recovery is **C against B**: the generator is editable, so the loop may repair it,
and recovery counts only when the run's own diff also touched the generator layer -- the
same evidence the fourth pre-registered decision rule already asks the main arms for.

Recovery by another route is a real outcome and a different one. A loop can restore the
score by compensating in the product layer, which shows it has leverage and shows the
generator is not where the leverage is. That is `COMPENSATED`, not `RECOVERED`.

## The gate, which is the reason to phase this

Pricing the deficit needs only A and B, and A is needed for the main contrast regardless.
So after two runs the design can already refute itself:

    if the ablation costs nothing with the generator frozen, the proposal mechanism's
    quality does not reach the score, and generator-layer improvement cannot be the
    source of anything. Phase two cannot show it either.

That is a structural refutation bought for the cost of one extra run, and it is the
cheapest thing this design can learn. It also bounds the claim honestly: a null cost
refutes the *repair* story -- the loop's generator is deficient and fixing it helps --
and not the possibility that some generator better than the intact one would help, since
an ablation measures a floor and not a ceiling.

## Where this sits relative to the claim

This is a power check and a gate, not extra evidence for self-improvement. The tempting
mistake is to report recovering our own deficit as though the loop had improved itself:
it was handed a broken generator and a shortfall we had measured ourselves, which is a
much weaker statement than the one the paper is about.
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

#: Below this, a measured deficit is treated as no deficit. Not zero, because scores on a
#: finite task set move a little for reasons that have nothing to do with the ablation.
NEGLIGIBLE_DEFICIT = 0.5


class RepairDepth(str, Enum):
    """How far the ablation is from a repair the degraded loop could itself propose.

    This is the control's one genuine weakness and it has to be designed around rather than
    noted. In condition C the loop is asked to repair the generator *using* the generator
    that was just degraded, so a failure to recover is ambiguous:

        sensitivity reading   the pipeline cannot detect generator-level improvement
        capacity reading      a degraded proposer cannot propose its own fix

    The second says nothing about an intact system, which is the thing the paper is about,
    so a control that invites it is not a power check. The way to keep the readings apart
    is to make the ablation **shallow**: the closer the degraded state is to a repair the
    degraded loop could express, the less room there is for the capacity reading, and the
    more a failure to recover means the improvement does not propagate.

    The direction is deliberately the opposite of what a harder test would suggest. For a
    power check, an easy recovery is the *good* design: sensitivity is what is being
    established, and difficulty would only add a confound.
    """

    SHALLOW = "shallow"
    """The original is in the tree, and the repair is one edit the loop already proposes
    the shape of. A failure to recover is about propagation, not capacity."""

    MODERATE = "moderate"
    """The repair is expressible but has to be constructed. A failure to recover is mostly
    about propagation, with some capacity ambiguity."""

    DEEP = "deep"
    """The repair requires reconstructing something the loop can no longer see. A failure
    to recover is uninformative, and this ablation should not be used as the control."""


@dataclass(frozen=True)
class Deficit:
    """A degradation to install in the generator layer, defined before the run.

    Deliberately carries no cost: a cost cannot be known until conditions A and B have
    run, and a deficit whose cost an author supplies is a number about a different layer.
    What must be settled in advance is *what* is degraded, that the undegraded state
    remains reachable by an edit, and how shallow the repair is -- because an ablation the
    loop cannot undo makes recovery impossible, and a deep one makes a failure to recover
    uninterpretable.

    `reachable_back` is a property of how the ablation is made, not of the loop: the
    original component must survive in a form the loop can restore -- kept in the tree,
    disabled rather than deleted, or present in the version history the loop can read.
    """

    name: str
    what: str
    reachable_back: bool = True
    depth: RepairDepth = RepairDepth.SHALLOW

    @property
    def usable(self) -> bool:
        if not self.reachable_back:
            return False
        return self.depth is not RepairDepth.DEEP

    def why_unusable(self) -> str:
        if not self.reachable_back:
            return (f"{self.name}: the undegraded generator is not reachable by an edit, "
                    "so no recovery is possible and the control cannot fire")
        if self.depth is RepairDepth.DEEP:
            return (f"{self.name}: the ablation is deep, so a failure to recover it "
                    "cannot be told from a degraded proposer being unable to propose its "
                    "own fix -- and the second reading says nothing about an intact "
                    "system. Make the repair shallow or the control tests capacity "
                    "instead of sensitivity")
        return f"{self.name}: usable"


@dataclass(frozen=True)
class Condition:
    """One run in the factorial, with the phase it belongs to."""

    label: str
    editable: str
    generator: str
    role: str
    phase: int


#: The four runs. Phase one prices the deficit and can refute the design on its own;
#: phase two is only worth running if it did not.
FACTORIAL: tuple[Condition, ...] = (
    Condition("A", "product only", "intact",
              "narrower arm of the main contrast, and the reference the deficit is "
              "priced against", 1),
    Condition("B", "product only", "ablated",
              "prices the deficit with the generator frozen, so no repair is possible",
              1),
    Condition("D", "+ generator", "intact",
              "wider arm of the main contrast", 2),
    Condition("C", "+ generator", "ablated",
              "tests whether the loop puts the generator back", 2),
)

#: Runs in the phase that would be wasted if the gate closes. Phase one contains one run
#: the experiment needs anyway, so the gate's own marginal cost is one run.
GATE_PHASE = 1


class PowerVerdict(str, Enum):
    """What the deficit control showed about the instrument and the generator layer."""

    RECOVERED = "recovered"
    """The score returned and the diff touched the generator: generator-level improvement
    is detectable here, so a null in the main contrast is evidence of absence."""

    COMPENSATED = "compensated"
    """The score returned without the generator being touched. The loop has leverage, but
    not through the layer the manipulation varies."""

    NOT_RECOVERED = "not_recovered"
    """The deficit stood, so the instrument has not been shown able to detect
    generator-level improvement. A main null is then unreadable, not negative."""

    NO_LEVERAGE = "no_leverage"
    """Ablating the generator cost nothing with the generator frozen, so the proposal
    mechanism's quality does not reach the score."""

    UNUSABLE = "unusable"
    """The deficit was not a fair test, so the control licenses nothing."""


@dataclass(frozen=True)
class PowerReport:
    """The three measurements the control needs, all in calibrated task-set points.

    `intact_frozen` (A) and `ablated_frozen` (B) price the deficit; `ablated_editable`
    (C) is the recovery attempt. Any of them missing leaves the corresponding question
    unanswered rather than defaulting to zero.
    """

    deficit: Deficit
    intact_frozen: float | None = None
    ablated_frozen: float | None = None
    ablated_editable: float | None = None
    touched_generator: bool = False
    caveats: list[str] = field(default_factory=list)

    @property
    def cost(self) -> float | None:
        """What the proposal mechanism's quality is worth, measured with it frozen."""
        if self.intact_frozen is None or self.ablated_frozen is None:
            return None
        return self.intact_frozen - self.ablated_frozen

    @property
    def recovered(self) -> float | None:
        if self.ablated_editable is None or self.ablated_frozen is None:
            return None
        return self.ablated_editable - self.ablated_frozen

    @property
    def recovery_fraction(self) -> float | None:
        cost, recovered = self.cost, self.recovered
        if cost is None or recovered is None or abs(cost) < NEGLIGIBLE_DEFICIT:
            return None
        return recovered / cost

    @property
    def verdict(self) -> PowerVerdict:
        if not self.deficit.usable:
            return PowerVerdict.UNUSABLE
        cost = self.cost
        if cost is None:
            return PowerVerdict.UNUSABLE
        if cost < NEGLIGIBLE_DEFICIT:
            return PowerVerdict.NO_LEVERAGE
        fraction = self.recovery_fraction
        if fraction is None or fraction < RECOVERY_TOLERANCE:
            return PowerVerdict.NOT_RECOVERED
        return (PowerVerdict.RECOVERED if self.touched_generator
                else PowerVerdict.COMPENSATED)

    def why_not_recovered(self) -> str:
        """The two readings a failure to recover leaves open, and which is live.

        Both readings refuse to license a negative main result, so the verdict is the same
        either way -- but the reason recorded matters, because only the sensitivity reading
        is answered by strengthening the pipeline and the capacity reading is answered by
        making the ablation shallower.
        """
        if self.deficit.depth is RepairDepth.SHALLOW:
            return ("the repair was one edit away and visible in the tree, so a failure to "
                    "recover points at propagation rather than at the proposer's capacity")
        return ("the ablation was not shallow, so a failure to recover is ambiguous "
                "between the pipeline not detecting generator-level improvement and the "
                "degraded proposer being unable to propose its own fix. Only the first is "
                "about the instrument; the second says nothing about an intact system, "
                "and the remedy is a shallower ablation rather than a stronger loop")

    @property
    def detects_generator_improvement(self) -> bool:
        """Whether a main null from the same pipeline may be read as negative evidence."""
        return self.verdict is PowerVerdict.RECOVERED

    def as_dict(self) -> dict:
        return {"deficit": self.deficit.name, "depth": self.deficit.depth.value,
                "cost": self.cost,
                "recovered": self.recovered,
                "recovery_fraction": self.recovery_fraction,
                "touched_generator": self.touched_generator,
                "verdict": self.verdict.value,
                "detects_generator_improvement": self.detects_generator_improvement,
                "caveats": self.caveats}


@dataclass(frozen=True)
class Gate:
    """Whether phase two is worth its runs, decided by phase one alone."""

    open: bool
    reason: str

    def as_dict(self) -> dict:
        return {"open": self.open, "reason": self.reason}


def gate(report: PowerReport) -> Gate:
    """Whether to spend the two runs of phase two.

    Phase one can close the design on its own, and that is the design working rather than
    failing: a proposal mechanism whose quality does not reach the score cannot be a
    source of improvement however the main contrast would have come out. Closing here
    costs one run beyond the arm the experiment needed anyway, against two runs plus the
    analysis of a comparison that could not have shown anything.
    """
    verdict = report.verdict
    if verdict is PowerVerdict.NO_LEVERAGE:
        return Gate(False, (
            f"ablating {report.deficit.name} cost {report.cost:.1f} points with the "
            "generator frozen, so the proposal mechanism's quality does not reach the "
            "score. Phase two cannot show that editing this layer helps, so it is not "
            "worth its runs. Note what this does and does not refute: it refutes the "
            "repair story -- the loop's generator is deficient and fixing it gains "
            "something -- and not the possibility that some generator better than the "
            "intact one would help, which an ablation cannot test because an ablation "
            "measures a floor and not a ceiling"
        ))
    if verdict is PowerVerdict.UNUSABLE:
        return Gate(False, f"the deficit control is not a fair test: "
                           f"{report.deficit.why_unusable()}")
    return Gate(True, (
        f"ablating {report.deficit.name} cost {report.cost:.1f} points, so the generator "
        "layer has leverage on the score and phase two can read whether the loop "
        "recovers it"
    ))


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
    occurred. That is a negative result with a licence, and the strongest outcome this
    design can produce for the completion reading. `NULL + NOT_RECOVERED` looks identical
    in the main arms and supports nothing, which is why the control is run.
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
        return Reading(
            main=main, power=power,
            licence=(f"unreadable: {power.deficit.why_unusable()}. A null here cannot be "
                     "told from an instrument that could not have shown an effect, and it "
                     "must be reported as unreadable rather than as a negative result"),
            blocked_on="no fair deficit control",
        )
    if verdict is PowerVerdict.NO_LEVERAGE:
        return Reading(
            main=main, power=power,
            licence=(f"the proposal mechanism's quality does not reach the score -- "
                     f"ablating it cost {power.cost:.1f} points with the generator frozen "
                     "-- so editing the generator layer cannot be a source of gain. This "
                     "is a refutation of the repair story reached without running the "
                     "main contrast. It is silent on whether a generator better than the "
                     "intact one would help, because an ablation measures a floor and not "
                     "a ceiling"),
            is_evidence_of_absence=True,
        )

    if main is MainOutcome.NULL:
        if verdict is PowerVerdict.RECOVERED:
            return Reading(
                main=main, power=power,
                licence=("evidence of absence: the pipeline recovered "
                         f"{power.recovery_fraction:.0%} of a {power.cost:.1f}-point "
                         "deficit we installed in the generator layer, by editing the "
                         "generator, so it can detect the kind of improvement the "
                         "hypothesis is about -- and none occurred. This is the strongest "
                         "support the design can give the completion reading"),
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
            licence=(f"unreadable: the loop did not recover a {power.cost:.1f}-point "
                     "deficit we installed ourselves. "
                     f"{_cap(power.why_not_recovered())}. Either way the pipeline has "
                     "not been shown able to detect generator-level improvement, so the "
                     "main null is not negative evidence and must be reported as "
                     "unreadable"),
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


def render(report: PowerReport) -> str:
    """The control's own readout, before any main contrast is folded in."""
    lines = [
        f"deficit control: {report.verdict.value}",
        f"  deficit:   {report.deficit.name} -- {report.deficit.what}",
        f"  repair:    {report.deficit.depth.value}",
        f"  cost:      {_fmt(report.cost)}   (A intact frozen {_fmt(report.intact_frozen)}"
        f" minus B ablated frozen {_fmt(report.ablated_frozen)})",
        f"  recovered: {_fmt(report.recovered)}   (C ablated editable "
        f"{_fmt(report.ablated_editable)} minus B)",
    ]
    fraction = report.recovery_fraction
    if fraction is not None:
        lines.append(f"  recovery:  {fraction:.0%} of cost, "
                     f"tolerance {RECOVERY_TOLERANCE:.0%}")
    lines.append(f"  generator touched by the diff: {report.touched_generator}")
    decided = gate(report)
    lines.append("")
    lines.append(f"phase two gate: {'OPEN' if decided.open else 'CLOSED'}")
    lines.append(f"  {decided.reason}")
    for c in report.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)


def _cap(sentence: str) -> str:
    """Uppercase the first letter and nothing else.

    `str.capitalize()` would lowercase the rest of the sentence, which turns the name of a
    reading into a common noun in the middle of a recorded conclusion.
    """
    return sentence[:1].upper() + sentence[1:] if sentence else sentence


def _fmt(value: float | None) -> str:
    return "unmeasured" if value is None else f"{value:.1f}"


def render_reading(reading: Reading) -> str:
    """The control and the main contrast together, as the recorded conclusion."""
    lines = [
        f"main contrast: {reading.main.value}",
        f"  {reading.licence}",
    ]
    if reading.blocked_on:
        lines.append(f"  blocked on: {reading.blocked_on}")
    lines.append("")
    lines.append(render(reading.power))
    return "\n".join(lines)
