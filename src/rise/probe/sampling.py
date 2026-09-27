"""What a task set has to be, in tasks and attempts, before the design can be read.

## The quantity that decides the dataset, and it is not the task count

`measure.reference` established that the headroom rung is readable only when the two
references separate, which needs roughly n >= 30 observations at a residual spread of 20
points and roughly a 15-point spread at n = 20. So the question a candidate dataset has to
answer is not "how many tasks does it have" but **what is the per-observation spread of
the gains**, and on a binary-scored benchmark that is set almost entirely by how many
attempts each task gets.

For one task solved with probability p under the base harness and p' after evolution, an
estimate from k attempts has variance p(1-p)/k, so the gain's variance is the sum of two
such terms. Averaging g tasks into one observation divides by g:

    residual spread (points) = 100 * sqrt( (p(1-p) + p'(1-p')) / (g * k) )

At p = 0.4 and p' = 0.55 that is 69.8 / sqrt(g*k) points, so:

    g*k =  4   spread 35 points   -- unreadable at any n a suite can afford
    g*k = 12   spread 20 points   -- readable at n = 30
    g*k = 40   spread 11 points   -- readable at n = 12
    g*k = 100  spread  7 points   -- readable with room to spare

**The number that matters is the product g*k, the attempts spent per observation**, and it
enters as a square root. A suite of 30 observations with 4-task groups and 3 attempts per
task costs 360 rollouts per evaluation and is readable; the same 30 observations read one
task at a time need 1200.

## Why the observation is a group and not a task

Reading the regression task-by-task needs k near 50 attempts per task to reach a 10-point
spread, because a single binary task at k = 4 has a 35-point spread. Grouping is what makes
the design affordable, and the cost of grouping is not noise but baseline range: tasks
inside a group no longer contribute their own baseline variation.

That cost is avoidable by *stratifying* rather than grouping at random. The predictor in
this regression is the baseline, so spreading it deliberately is the efficient design -- a
stratified sample estimates a slope better than a random one, which is why the calibration
pass should sort tasks into difficulty strata instead of taking whatever order it finds.

Grouping by measured baseline quintile is not a manipulation of the result: the group's
baseline is still the measured mean of its tasks, and the gain is untouched. What it
removes is the accident of a candidate suite happening to contain mostly mid-difficulty
tasks, which would leave the slope estimated over a compressed range -- the same
attenuation that made the corpus's pooled fit uninformative.

## What this module is for

Given a candidate suite's shape, it says whether the headroom rung would be readable and
what the run costs in rollouts and dollars, so a dataset can be chosen on arithmetic rather
than on familiarity. It is deliberately independent of any particular platform: it takes
tasks, attempts and prices as numbers.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from rise.measure.headroom import Observation
from rise.measure.reference import read

#: Solve rates the arithmetic is illustrated at, and the effect size. Not a prediction:
#: these are the mid-band values the corpus band finding puts gains around.
TYPICAL_BASELINE = 0.40
TYPICAL_EFFECT = 0.15

#: Attempts per observation below which the arithmetic says a suite is hopeless, used only
#: to make `verdict` say so rather than returning a number nobody should act on.
MIN_USABLE_ATTEMPTS_PER_OBSERVATION = 4

#: Attempts per observation at which the separation stops depending on the draw. At g*k =
#: 12 the predicted spread is 20 points and the verdict flips with the seed -- three of five
#: seeds separate at n = 30 -- so a suite chosen at that shape would be chosen because one
#: simulation happened to separate, which is the error this whole module exists to avoid.
#: At g*k = 15 the spread is 18 points and five of five separate.
ROBUST_ATTEMPTS_PER_OBSERVATION = 15

#: Seeds the separation is checked over. Small and fixed so a verdict is reproducible and a
#: reader can re-run it.
SEEDS = (1, 2, 3, 4, 5)


@dataclass(frozen=True)
class SuiteShape:
    """A candidate task set, as the numbers the design cares about.

    `tasks_per_observation` and `attempts_per_task` multiply into the quantity that
    controls the noise, so they are separate fields rather than one: a platform may trade
    them freely, and the trade is the interesting decision.
    """

    name: str
    observations: int
    tasks_per_observation: int
    attempts_per_task: int
    baseline: float = TYPICAL_BASELINE
    effect: float = TYPICAL_EFFECT
    #: Spread of the true baselines across observations, in points. A stratified design
    #: sets this deliberately; a suite taken as found has whatever it has.
    baseline_spread: float = 17.0

    @property
    def total_tasks(self) -> int:
        return self.observations * self.tasks_per_observation

    @property
    def attempts_per_observation(self) -> int:
        return self.tasks_per_observation * self.attempts_per_task

    @property
    def rollouts_per_evaluation(self) -> int:
        return self.total_tasks * self.attempts_per_task

    @property
    def residual_spread(self) -> float:
        """Predicted spread of the gains about the completion line, in points.

        The two variance terms are the base and evolved estimates of the same task; both
        are counted because a gain is a difference of two noisy rates, which is the step
        that makes a single binary task so expensive to read.
        """
        p, q = self.baseline, min(0.999, self.baseline + self.effect)
        variance = (p * (1 - p) + q * (1 - q)) / self.attempts_per_observation
        return 100.0 * variance ** 0.5


@dataclass
class Reading:
    """Whether a suite's shape supports the headroom rung, and what it costs."""

    shape: SuiteShape
    verdict: str
    reasoning: str
    seeds_separated: int = 0
    seeds_tried: int = 0
    rollout_cost: float | None = None
    caveats: list[str] = field(default_factory=list)

    @property
    def robustness(self) -> float:
        """Fraction of seeds whose draw separated the references.

        Carried because a verdict that depends on the draw is not a verdict: the shape is
        then chosen by the simulation rather than by the design.
        """
        if not self.seeds_tried:
            return 0.0
        return self.seeds_separated / self.seeds_tried

    def as_dict(self) -> dict:
        return {"suite": self.shape.name, "verdict": self.verdict,
                "reasoning": self.reasoning,
                "seeds_separated": self.seeds_separated,
                "seeds_tried": self.seeds_tried,
                "robustness": self.robustness,
                "observations": self.shape.observations,
                "total_tasks": self.shape.total_tasks,
                "attempts_per_observation": self.shape.attempts_per_observation,
                "residual_spread": self.shape.residual_spread,
                "rollouts_per_evaluation": self.shape.rollouts_per_evaluation,
                "rollout_cost": self.rollout_cost, "caveats": self.caveats}


def simulate(shape: SuiteShape, *, seed: int = 20260927,
             draws: int = 2000) -> list[Observation]:
    """Observations with this shape's noise, under the completion model.

    The completion model is the reference the design is tested against, so simulating it is
    the direct check on whether a suite of this shape could detect completion at all -- a
    suite that cannot is one where the falsifying clause would fire for a reason that has
    nothing to do with the method.
    """
    rng = random.Random(seed)
    spread = shape.baseline_spread
    # Baselines spread across the band, centred where the suite sits, then held fixed: the
    # design stratifies on the predictor, so the baseline is a design variable rather than
    # a draw. Only the gains carry noise.
    baselines = [max(1.0, min(95.0, shape.baseline * 100.0
                              + rng.gauss(0.0, spread)))
                 for _ in range(shape.observations)]
    noise = shape.residual_spread
    return [
        Observation(system=shape.name, suite=shape.name, model="simulated",
                    baseline=b,
                    evolved=b + (100.0 - b) + rng.gauss(0.0, noise),
                    source="simulated completion")
        for b in baselines
    ]


def assess(shape: SuiteShape, *, seeds: tuple[int, ...] = SEEDS,
           draws: int = 2000) -> Reading:
    """Would this suite's shape let the headroom rung be read, and at what cost.

    Simulated over several seeds rather than once, because the quantity that decides the
    answer -- whether the completion form's r-squared distribution clears the permutation
    null's -- moves with the draw. A shape that separates on one seed and not the next has
    been chosen by the simulation, so it is reported as marginal and not as readable.
    """
    if shape.attempts_per_observation < MIN_USABLE_ATTEMPTS_PER_OBSERVATION:
        return Reading(
            shape=shape, verdict="hopeless",
            reasoning=(
                f"{shape.tasks_per_observation} tasks x {shape.attempts_per_task} attempts "
                f"is {shape.attempts_per_observation} attempts per observation, giving a "
                f"{shape.residual_spread:.0f}-point spread. The completion form and the "
                "permutation null cannot separate at that noise for any n a suite can "
                "afford, so no amount of tasks fixes it -- the attempts have to rise"
            ),
        )
    if shape.observations < 3:
        return Reading(shape=shape, verdict="hopeless",
                       reasoning=f"{shape.observations} observations: no fit to read")

    separated = 0
    caveats: list[str] = []
    first = None
    for seed in seeds:
        observed = read(simulate(shape, seed=seed, draws=draws), draws=draws)
        first = first or observed
        if observed.references_are_separated:
            separated += 1
    assert first is not None

    if separated == len(seeds):
        verdict = "readable"
        reasoning = (
            f"at {shape.observations} observations and a {shape.residual_spread:.0f}-point "
            f"spread, the completion form predicts r-squared from "
            f"{first.completion.lo:.2f} while no relationship predicts at most "
            f"{first.permutation.hi:.2f}, and the two separate on every seed tried"
        )
    elif separated:
        verdict = "marginal"
        reasoning = (
            f"the references separate on {separated} of {len(seeds)} seeds at a "
            f"{shape.residual_spread:.0f}-point spread, so whether this suite could show "
            "completion at all depends on the draw. Reporting it as readable would be "
            "choosing the shape because a simulation separated, so it is reported as "
            "marginal; the fix is more attempts per observation, which is the only lever "
            "that makes the separation stop depending on the draw"
        )
    else:
        verdict = "unreadable"
        reasoning = (
            f"at {shape.observations} observations and a {shape.residual_spread:.0f}-point "
            f"spread the two references overlap on every seed (completion from "
            f"{first.completion.lo:.2f}, permutation to {first.permutation.hi:.2f}), so a "
            "low fit here could not be told from a suite incapable of producing a high one"
        )
    caveats.extend(first.caveats)
    return Reading(shape=shape, verdict=verdict, reasoning=reasoning,
                   seeds_separated=separated, seeds_tried=len(seeds), caveats=caveats)


def cheapest_readable(*, max_attempts_per_task: int = 8, max_tasks: int = 400,
                      targets: tuple[int, ...] = (12, 20, 30, 40),
                      draws: int = 1000) -> list[Reading]:
    """The least-rollout shape that reads on every seed, per target observation count.

    Only `readable` shapes are returned: a `marginal` one is cheaper but its separation
    came from the draw, and a frontier that listed it would be recommending the shape the
    simulation liked. Reported as a frontier rather than one recommendation because the
    attempt count a platform can afford is the binding constraint.
    """
    frontier: list[Reading] = []
    for n in targets:
        best: Reading | None = None
        for k in range(1, max_attempts_per_task + 1):
            for g in range(1, 9):
                if n * g > max_tasks:
                    break
                shape = SuiteShape(name=f"n={n} g={g} k={k}", observations=n,
                                   tasks_per_observation=g, attempts_per_task=k)
                candidate = assess(shape, draws=draws)
                if candidate.verdict == "readable":
                    best = candidate
                    break
            if best is not None:
                break
        if best is not None:
            frontier.append(best)
    return frontier


def rollout_budget(shape: SuiteShape, *, conditions: int = 4, rounds: int = 5,
                   price_per_rollout: float | None = None) -> dict:
    """What the whole experiment costs at this shape, not one evaluation of it.

    `conditions` defaults to the four of the deficit factorial and `rounds` to the
    efficacy floor, because a per-evaluation figure is the number that makes a suite look
    affordable when the experiment is not.
    """
    per_evaluation = shape.rollouts_per_evaluation
    total = per_evaluation * conditions * rounds
    out = {"suite": shape.name, "rollouts_per_evaluation": per_evaluation,
           "conditions": conditions, "rounds": rounds, "total_rollouts": total,
           "total_tasks": shape.total_tasks}
    if price_per_rollout is not None:
        out["cost_per_evaluation"] = per_evaluation * price_per_rollout
        out["total_cost"] = total * price_per_rollout
    return out


def render(reading: Reading) -> str:
    shape = reading.shape
    lines = [
        f"suite shape: {shape.name} -- {reading.verdict}",
        f"  observations {shape.observations}, "
        f"{shape.tasks_per_observation} tasks each = {shape.total_tasks} tasks",
        f"  attempts per task {shape.attempts_per_task}, "
        f"so {shape.attempts_per_observation} attempts per observation",
        f"  predicted residual spread {shape.residual_spread:.1f} points",
        f"  separated on {reading.seeds_separated}/{reading.seeds_tried} seeds",
        f"  rollouts per evaluation {shape.rollouts_per_evaluation}",
        "",
        f"  {reading.reasoning}",
    ]
    for c in reading.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
