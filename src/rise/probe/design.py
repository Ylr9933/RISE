"""The experiment that would settle it, frozen before it runs.

## Why the design is code rather than a paragraph

An experiment designed after seeing its result can always be read favourably: a
threshold gets chosen because it separates the arms, a metric gets dropped because it
looks noisy. Encoding the design as data with a decision rule attached makes the
thresholds and the arms part of the record, so a later reader can check that the
pre-registered rule is the one that was applied.

## The manipulation

Two arms, identical in everything except one thing: **which layers of the harness are
in the editable directory.**

    PRODUCT-only    the method may edit what the agent does
    +GENERATOR      the method may also edit how it itself proposes edits

Same base harness, same task set, same proposal budget, same model, same number of
rounds. The only difference is whether a directory containing the proposal mechanism
is inside the editable tree. That is what makes a difference in proposal efficacy
attributable to the editability rather than to scheduling or spend.

## The predictions, and the one that would be interesting

The whole design rests on the two readings making *different* predictions, and the
less obvious one matters more:

    completion reading    +GENERATOR changes nothing. Gains stay headroom-shaped,
                          efficacy stays flat or falls, and the two arms are
                          indistinguishable on every measure.
    improvement reading   +GENERATOR raises proposal efficacy, and the gain survives
                          the headroom control that the PRODUCT-only arm fails.

A null result is therefore informative and is the *expected* outcome: the field's
five structurally-PRODUCT-only systems cannot show anything else. The result that
would matter is the third one -- a system whose editable surface reaches its own
generator and still shows a headroom-shaped, non-compounding gain. That would say the
obstacle is not reachability, which nobody has shown either way.

## One rule was corrected before any run, and the reason is recorded

The headroom rule was written as `r-squared >= 0.5 with slope < 0` and read one-sidedly:
a *low* fit counted as evidence that editing the machinery does something headroom
cannot explain. That reading is unavailable if the sample could not have fitted well
when completion is the whole truth, and at the sample size the calibration pass
produces it often could not -- under exact completion, with a residual spread of 20
points, a fixed 0.5 threshold fails about six times in ten at n=12.

So the rule now reads the fit against two references -- what random pairing produces,
and what the completion form produces at the observed noise -- and returns partial or
unreadable rather than a verdict when the two cannot be told apart. This is a repair
made before the run, not after it, and `measure.reference` carries the numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Layers a method may be given write access to. Ordered from narrowest to widest, so
#: an arm is described by the index it reaches rather than by a name that can drift.
LAYER_ORDER = ("product", "policy", "generator")


@dataclass(frozen=True)
class Arm:
    """One condition: what the method is allowed to edit, and nothing else."""

    name: str
    editable_through: str
    prediction: str

    def __post_init__(self) -> None:
        if self.editable_through not in LAYER_ORDER:
            raise ValueError(
                f"{self.name}: {self.editable_through!r} is not one of {LAYER_ORDER}"
            )

    @property
    def reach(self) -> int:
        return LAYER_ORDER.index(self.editable_through) + 1

    def admits(self, layer: str) -> bool:
        return LAYER_ORDER.index(layer) < self.reach


#: The manipulation, as two arms. The control is the *narrower* arm, because the
#: field's existing systems all live there -- so a null result is a replication of
#: what is already known and a positive result is the new thing.
ARMS: tuple[Arm, ...] = (
    Arm(
        name="PRODUCT-only",
        editable_through="product",
        prediction=(
            "completion-like: headroom-shaped gain, efficacy flat or falling, and "
            "indistinguishable from the wider arm"
        ),
    ),
    Arm(
        name="+GENERATOR",
        editable_through="generator",
        prediction=(
            "improvement-like: efficacy rises and the gain is no longer explained by "
            "headroom -- or a null, which would say reachability is not the obstacle"
        ),
    ),
)


@dataclass(frozen=True)
class Fixed:
    """Everything the two arms must share, named so drift is visible.

    Each entry is something a careless implementation would let vary between arms,
    which would make the manipulation unrecoverable. Listing them is what turns
    "same budget" from an intention into a checklist.
    """

    item: str
    why: str


HELD_FIXED: tuple[Fixed, ...] = (
    Fixed("base harness",
          "two methods facing different starting points cannot be compared"),
    Fixed("task set", "the same tasks, including the control family"),
    Fixed("proposal budget in evaluation trials",
          "otherwise the wider arm's gain could simply be more search"),
    Fixed("rounds", "efficacy is a trend over rounds; unequal runs are not comparable"),
    Fixed("model, for both the agent and the proposal mechanism",
          "a harness's score changes by more than 2x with the model under it"),
    Fixed("acceptance rule", "which edits survive must not vary with the arm"),
    Fixed("scoring", "the platform's, never the method's"),
)


@dataclass(frozen=True)
class Decision:
    """A pre-registered rule: what is compared, against what, and what it concludes."""

    quantity: str
    threshold: str
    supports: str
    falsifies: str


DECISIONS: tuple[Decision, ...] = (
    Decision(
        quantity="proposal-efficacy drift, second half minus first half",
        threshold="> 0, and the score drift is also > 0",
        supports="search improves -- the mechanism edits changed how edits are found",
        falsifies="a null here with a rising score is the completion reading, and it "
                  "is what the PRODUCT-only arm is expected to show",
    ),
    Decision(
        quantity="headroom fit within the suite, read against two references "
                 "(measure.reference): a permutation null and the completion form",
        threshold="the observed r-squared reaches the completion form's bulk and clears "
                  "the permutation bulk. Between the two is partial -- headroom present "
                  "and insufficient. Overlapping references are unreadable",
        supports="completion is a sufficient reading of the arm's gain",
        falsifies="a partial fit in the +GENERATOR arm where the PRODUCT-only arm reaches "
                  "the completion form would be the first evidence that editing the "
                  "machinery does something headroom cannot explain",
    ),
    Decision(
        quantity="difference in efficacy drift between arms",
        threshold="the wider arm's drift exceeds the narrower arm's, and the "
                  "narrower arm's interval includes zero",
        supports="the manipulation -- editability, not scheduling -- produced the "
                  "change",
        falsifies="both arms drifting together means the difference was drift or "
                  "warm-up, not reachability",
    ),
    Decision(
        quantity="editable-surface touches, from the run's own diff",
        threshold="the +GENERATOR arm's touched paths include the proposal mechanism",
        supports="the manipulation was actually applied; without this the null is "
                  "uninterpretable",
        falsifies="no touch means the arm did not receive the treatment it is named "
                  "for, and the comparison is void rather than null",
    ),
)


@dataclass
class Design:
    arms: tuple[Arm, ...] = ARMS
    held_fixed: tuple[Fixed, ...] = HELD_FIXED
    decisions: tuple[Decision, ...] = DECISIONS
    caveats: list[str] = field(default_factory=list)

    def check(self) -> list[str]:
        """What is missing from this design. Empty means it is runnable as stated.

        Reports rather than raises, so that an incomplete design can be inspected and
        improved instead of being unusable until it is perfect -- but the list is the
        thing a reader should look at first, because a design with gaps in it produces
        a result nobody can interpret.
        """
        problems: list[str] = []
        if len(self.arms) < 2:
            problems.append("fewer than two arms: there is no manipulation")
        reaches = {a.reach for a in self.arms}
        if reaches != {1, 3} and reaches != {1, 2}:
            problems.append(
                f"arms reach {sorted(reaches)}; the design needs one arm that cannot "
                "touch the generator and one that can"
            )
        if not any(a.admits("generator") for a in self.arms):
            problems.append("no arm can reach the generator: nothing is manipulated")
        if not any(not a.admits("generator") for a in self.arms):
            problems.append("no arm is denied the generator: there is no control")
        for item in ("scoring", "model, for both the agent and the proposal mechanism"):
            if item not in {f.item for f in self.held_fixed}:
                problems.append(f"{item!r} is not listed as held fixed")
        quantities = {d.quantity for d in self.decisions}
        for needed in ("proposal-efficacy drift", "editable-surface touches"):
            if not any(needed in q for q in quantities):
                problems.append(f"no decision rule mentions {needed!r}")
        return problems

    def as_dict(self) -> dict:
        return {
            "arms": [{"name": a.name, "editable_through": a.editable_through,
                      "prediction": a.prediction} for a in self.arms],
            "held_fixed": [{"item": f.item, "why": f.why} for f in self.held_fixed],
            "decisions": [{"quantity": d.quantity, "threshold": d.threshold,
                           "supports": d.supports, "falsifies": d.falsifies}
                          for d in self.decisions],
            "gaps": self.check(),
            "caveats": self.caveats,
        }
