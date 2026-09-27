"""Prerequisites for the two-arm experiment, taken from what the corpus taught.

## The design was complete and still not runnable

`probe.design` already fixes the arms, the seven held-fixed quantities and four decision
rules, and its `check()` returns no gaps. What it lacked is a *precondition on the task
set*, and the corpus work supplied it.

## The corpus finding that changes the design

Across 559 published evolution-gain pairs, the mean gain is +1.43 where the baseline is
below 5% and +15.31 where it is between 10 and 60 -- 4% of the low-baseline rows move by
more than five points, against 81% of the middle ones. A binary indicator for the workable
band explains 10.7% of the variance where a linear headroom fit explains 0.000.

The reading is that a task the system cannot do at all yields nothing to recover, so a
harness change has no surface to act on. **That is not a subtlety; it is the documented
cause of this project's earlier failure.** A benchmark whose systems score at chance gave
gains indistinguishable from noise at two evaluation episodes per family, and the
conclusion drawn at the time was that the method was weak.

So the experiment cannot use an arbitrary task set. It needs one where the baseline sits
in the workable band, which cannot be known before measuring, which means the task set
must be **calibrated** rather than chosen.

## The calibration, and why it has to be a separate pass

    candidate pool   a large set of tasks
    calibrate        score the base harness on all of them, unevolved
    select           keep the tasks whose baseline is in the band
    freeze           the surviving set is the task set for both arms

Selecting on the *base harness's* score and not on a candidate's matters: a task chosen
because a candidate improved it would be chosen for the treatment's benefit, and the two
arms would then face different task sets.

## What the corpus also cannot do, and why that is the point of running this

Every claim the corpus supported was between-system, and the one place it could have
supported a causal claim -- the primary tier versus the re-evaluation tier, a 9.4-point
gap at p below 0.0001 -- is confounded by the two tiers containing different systems on
different benchmarks. The corpus can say what the field reports. Only a paired run with
one arm varying can say what caused what, which is what this experiment is for.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.measure.band import CHANCE_BASELINE, WORKABLE_BAND
from rise.probe.design import Design
from rise.probe.power import RECOVERY_TOLERANCE, Deficit


@dataclass(frozen=True)
class Calibration:
    """The task-selection pass, which must happen before either arm runs."""

    candidate_pool: int
    band: tuple[float, float] = WORKABLE_BAND
    minimum_selected: int = 12

    def check(self, measured: dict[str, float]) -> list[str]:
        """What is wrong with the calibrated set. Empty means the experiment may run.

        Reports rather than raises, because an inadequate pool is the expected first
        outcome and the useful response is to widen the pool rather than to restart.

        `measured` maps task id to the base harness's score **as a percentage**, matching
        `band.WORKABLE_BAND`. A caller who passes 0.4 for "40%" gets a pool reported as
        entirely below the band, which reads as a finding about the harness and is a unit
        error, so that pattern is called out separately.
        """
        problems: list[str] = []
        selected = self.select(measured)
        if len(selected) < self.minimum_selected:
            problems.append(
                f"only {len(selected)} of {len(measured)} candidate tasks have a baseline "
                f"in {self.band[0]:.0f}-{self.band[1]:.0f}%; the experiment needs at least "
                f"{self.minimum_selected}, so the pool must be widened before it can run"
            )
        if not measured:
            problems.append("nothing was calibrated; the pool was empty or unscored")
        if self._looks_like_fractions(measured):
            problems.append(
                f"every score is at or below 1.0 while the band is in percent "
                f"({self.band[0]:.0f}-{self.band[1]:.0f}); if these are fractions (0.4 for "
                "40%) the pool must be rescaled before it is read, and if they are genuine "
                "percentages then the harness is at chance on all of them and the "
                "chance-floor gap below applies instead"
            )
        near_zero = [t for t, s in measured.items() if s < CHANCE_BASELINE]
        if near_zero and len(near_zero) > 0.5 * max(len(measured), 1):
            problems.append(
                f"{len(near_zero)} of {len(measured)} tasks score below a "
                f"{CHANCE_BASELINE}% baseline, where a binary metric is at chance. A pool "
                "like this cannot be rescued by selection -- it means the base harness "
                "cannot do these tasks, which is a finding about the harness rather than "
                "a reason to keep the experiment"
            )
        return problems

    @staticmethod
    def _looks_like_fractions(measured: dict[str, float]) -> bool:
        """Whether the scores are plausibly 0-1 fractions rather than percentages.

        A pool where every task scores below one percent is possible and is already
        blocked by the chance-floor check, so this only adds a diagnosis; it never turns a
        runnable pool into a blocked one. Ignored for very small pools, where "not enough
        tasks" is the real problem and this would be noise.
        """
        if len(measured) < 5:
            return False
        top = max(measured.values())
        return 0.0 < top <= 1.0

    def select(self, measured: dict[str, float]) -> list[str]:
        """Tasks whose baseline falls in the band, sorted for reproducibility.

        Sorted because a task set assembled from a dict's iteration order is not
        reproducible across runs, and an experiment whose task set changes between runs
        cannot be reported.
        """
        lo, hi = self.band
        return sorted(t for t, s in measured.items() if lo <= s < hi)


#: Evidence the efficacy reading needs before it can say anything. Below these, a null
#: result is indistinguishable from an unreadable one and must be reported as the latter.
MIN_ROUNDS_FOR_EFFICACY = 5
MIN_ACCEPTED_FOR_EFFICACY = 3

#: Tasks needed before the headroom rung can be read at all, from `measure.reference`:
#: the permutation and completion references separate at n=30 for a 25-point residual
#: spread, but not at n=12 for a 15-point one. The band alone gives 12, so a task set that
#: satisfies the calibration can still be too small to answer the question it was
#: calibrated for -- which is the kind of gap that looks like a result.
MIN_FOR_HEADROOM_RUNG = 30


@dataclass
class Readiness:
    """Whether the experiment can run, and what is missing if not."""

    design_gaps: list[str] = field(default_factory=list)
    calibration_gaps: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.design_gaps and not self.calibration_gaps

    def as_dict(self) -> dict:
        return {"ready": self.ready, "design_gaps": self.design_gaps,
                "calibration_gaps": self.calibration_gaps, "caveats": self.caveats}


def readiness(measured: dict[str, float] | None,
              calibration: Calibration | None = None,
              deficit: Deficit | None = None) -> Readiness:
    """Everything that must hold before the two arms are run.

    Deliberately returns the union of independent checks rather than short-circuiting:
    a caller who has a calibrated task set but an incomplete design should see both, since
    fixing one does not fix the other.
    """
    result = Readiness(design_gaps=Design().check())
    if measured is None:
        result.calibration_gaps.append(
            "the task set has not been calibrated; without it the tasks may be ones the "
            "base harness cannot do at all, which is the failure mode that ended this "
            "project's earlier line"
        )
    else:
        result.calibration_gaps.extend(
            (calibration or Calibration(candidate_pool=len(measured))).check(measured))

    if deficit is None:
        result.calibration_gaps.append(
            "no deficit has been defined to install in the generator layer, so a null in "
            "the +GENERATOR arm could not be told from a pipeline that cannot detect "
            "generator-level improvement at all; the ablation and its repairability are a "
            "precondition, because a control chosen after seeing the null always looks "
            "adequate"
        )
    elif not deficit.usable:
        result.calibration_gaps.append(
            f"the deficit control is not a fair test -- {deficit.why_unusable()}"
        )
    else:
        result.caveats.append(
            f"the deficit in {deficit.name} cannot be priced in advance: its cost is "
            "condition A minus condition B with the generator frozen, measured in phase "
            "one, and a cost of nothing closes the design before phase two"
        )
        result.caveats.append(
            f"a null in the main contrast counts as a negative result only if the loop "
            f"recovers at least {RECOVERY_TOLERANCE:.0%} of that cost with the generator "
            "layer touched; otherwise it is reported as unreadable"
        )

    if measured:
        chosen = (calibration or Calibration(candidate_pool=len(measured))).select(measured)
        if len(chosen) < MIN_FOR_HEADROOM_RUNG:
            result.caveats.append(
                f"{len(chosen)} tasks clear the workable band but the headroom rung reads "
                f"unreadably below about {MIN_FOR_HEADROOM_RUNG}: at a 20-point residual "
                "spread the permutation null and the completion form predict overlapping "
                "r-squared, so the fit cannot say either way. The band alone does not fix "
                "the sample size -- more tasks or quieter ones are needed"
            )

    result.caveats.append(
        "selecting on the base harness's score rather than a candidate's, because a task "
        "chosen for a candidate's benefit would be chosen for the treatment and the arms "
        "would then face different task sets"
    )
    result.caveats.append(
        f"the efficacy reading needs at least {MIN_ROUNDS_FOR_EFFICACY} rounds and "
        f"{MIN_ACCEPTED_FOR_EFFICACY} accepted edits; below either, a null is "
        "indistinguishable from an unreadable result and must be reported as unreadable"
    )
    return result


def render(result: Readiness) -> str:
    lines = [f"experiment readiness: {'READY' if result.ready else 'NOT READY'}", ""]
    for label, gaps in (("design", result.design_gaps),
                        ("calibration", result.calibration_gaps)):
        if gaps:
            lines.append(f"  {label} gaps:")
            for g in gaps:
                lines.append(f"      - {g}")
    for c in result.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
