"""Reading a headroom fit against two references instead of one threshold.

## The rule this replaces, and the run it would have broken

`design.DECISIONS` reads the headroom fit as `r-squared >= 0.5 with slope < 0`, and its
falsifying clause says a low r-squared where the other arm fits well would be "the first
evidence that editing the machinery does something headroom cannot explain". So a *low*
fit is being read as support for the paper's central claim.

That reading is only available if the test could have produced a high fit when completion
is the whole truth. At the sample size the calibration pass produces, it often could not:

    n=12, baselines spread over the workable band, true model gain = remaining headroom
      residual sd  5 pts   rule fires 100%
      residual sd 10 pts   rule fires  96%
      residual sd 15 pts   rule fires  70%
      residual sd 20 pts   rule fires  43%
      residual sd 25 pts   rule fires  26%

Per-task residual spreads of 15 to 25 points are ordinary for a binary-scored agent
benchmark. So in the majority of runs where completion is exactly true, the fixed
threshold fails -- and the falsifying clause would report that failure as a discovery.
**A rule whose threshold sits above the value its own hypothesis produces manufactures the
claim it is meant to test.**

## Why the threshold cannot simply be lowered

0.5 is not too high in general; it is too high *for this noise and this sample*. Lowering
it to 0.4 would break the other direction, admitting noise. And the calibration pass makes
this worse rather than better: keeping only tasks whose baseline is in 10-70% removes the
very spread in baseline that a regression needs, which attenuates both the slope and the
r-squared by construction. Two parts of the design pull against each other:

    calibration    keep the tasks where gains appear -- baseline inside the band
    the fit        needs baseline to vary widely to estimate a slope against gain

Both are right. The resolution is not to weaken either one but to stop reading the fit
against a constant.

## Two references, and the interval between them

The fit's r-squared is read against what r-squared looks like under two models:

    permutation null    gains paired with baselines at random -- no relationship at all
    completion form     gain = remaining headroom + noise, at the observed noise

The second is the hypothesis the arm is supposed to be tested against, and it fixes the
slope at -1 rather than fitting it. That is what keeps it from being circular: a free
slope would give back the observed fit exactly, so the reference has to say what pure
completion *predicts* -- every point of remaining headroom captured -- and let the noise be
the only free quantity.

The reading is then positional rather than thresholded:

    observed near the completion reference    completion describes this arm
    observed near the permutation null        the arm is not headroom-shaped
    the two references overlap                the sample cannot separate them: unreadable

The third case is the one the fixed threshold was silently reporting as a finding, and it
is the same discipline the deficit control applies to the null: **a test that could not
have shown the thing must not be read as having ruled it out.**
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum

from rise.measure.headroom import Observation
from rise.measure.nullmodel import _r_squared

#: Ceiling the completion form is measured against: a harness that captures all remaining
#: headroom reaches this score. 100 because the corpus records accuracies as percentages.
CEILING = 100.0

#: Reference distributions are Monte Carlo, so they need a seed and a draw count to be
#: reproducible. A p-value that changes between runs is one a reader cannot check.
DRAWS = 20000
SEED = 20260927

#: How close to a reference counts as "described by" it, in quantile terms. Observed inside
#: the central 90% of a reference is read as consistent with it.
CENTRAL = 0.90


class HeadroomVerdict(str, Enum):
    """What the fit supports, given whether the sample could have supported anything."""

    COMPLETION = "completion"
    """The fit sits inside the completion reference's bulk: gains are headroom-shaped, and
    completion is a sufficient reading of this arm."""

    NOT_COMPLETION = "not_completion"
    """The fit sits at or below the permutation bulk and the references are separated, so
    this arm's gains are not headroom-shaped at all -- and the test could have said
    otherwise."""

    PARTIAL = "partial"
    """The fit sits between the two bulks: headroom is present and does not account for
    the gains. Completion is not sufficient, and this is not the same reading as no
    relationship."""

    UNREADABLE = "unreadable"
    """The two references overlap at this sample size and noise, so the fit cannot separate
    completion from no relationship. No conclusion either way; this is not a null."""

    UNDEFINED = "undefined"
    """Too few points, or a constant series, so there is no fit to read."""


@dataclass(frozen=True)
class Reference:
    """One model's r-squared distribution, at the observed shape and noise."""

    label: str
    median: float
    lo: float
    hi: float

    def contains(self, value: float) -> bool:
        return self.lo <= value <= self.hi

    def as_dict(self) -> dict:
        return {"label": self.label, "median": self.median, "lo": self.lo, "hi": self.hi}


@dataclass(frozen=True)
class HeadroomReading:
    """The fit, both references, and what may be concluded."""

    observed_r_squared: float
    observed_slope: float
    n: int
    permutation: Reference
    completion: Reference
    residual_sd: float
    verdict: HeadroomVerdict
    reasoning: str
    caveats: list[str] = field(default_factory=list)

    @property
    def references_are_separated(self) -> bool:
        """Whether the completion form is distinguishable from no relationship here."""
        return self.completion.lo > self.permutation.hi

    @property
    def reaches_the_fixed_threshold(self) -> bool:
        """What the old `r-squared >= 0.5` rule would have concluded, kept so a reader can
        see the two rules disagree rather than having to reconstruct it."""
        return self.observed_slope < 0 and self.observed_r_squared >= 0.5

    def as_dict(self) -> dict:
        return {"verdict": self.verdict.value,
                "observed_r_squared": self.observed_r_squared,
                "observed_slope": self.observed_slope,
                "n": self.n, "residual_sd": self.residual_sd,
                "permutation": self.permutation.as_dict(),
                "completion": self.completion.as_dict(),
                "references_are_separated": self.references_are_separated,
                "would_pass_fixed_threshold": self.reaches_the_fixed_threshold,
                "reasoning": self.reasoning, "caveats": self.caveats}


def _quantile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return float("nan")
    idx = min(len(sorted_values) - 1, max(0, int(round(q * (len(sorted_values) - 1)))))
    return sorted_values[idx]


def _reference(label: str, values: list[float], central: float = CENTRAL) -> Reference:
    ordered = sorted(values)
    tail = (1.0 - central) / 2.0
    return Reference(label=label, median=_quantile(ordered, 0.5),
                     lo=_quantile(ordered, tail), hi=_quantile(ordered, 1.0 - tail))


def references(observations: list[Observation], *, draws: int = DRAWS,
               seed: int = SEED) -> tuple[Reference, Reference, float] | None:
    """The permutation and completion references for this sample's shape and noise.

    The noise is estimated from the residuals about the *best-fitting* line rather than
    about the completion line, and that choice is what makes the test able to reject
    completion at all. Residuals about the completion line are inflated exactly when
    completion is false -- the model under test absorbs its own discrepancy as noise, its
    reference spreads to cover everything, and the arm can then never be found not to be
    headroom-shaped. A model-free estimate gives both references the same noise and lets
    the slope difference decide.

    Exposed separately from `read` so a caller can look at the two distributions without
    accepting a verdict.
    """
    n = len(observations)
    if n < 3:
        return None
    baselines = [o.baseline for o in observations]
    gains = [o.delta for o in observations]
    if len(set(baselines)) < 2 or len(set(gains)) < 2:
        return None

    fitted_slope = _slope(baselines, gains)
    if fitted_slope is None:
        return None
    intercept = sum(gains) / n - fitted_slope * (sum(baselines) / n)
    # n-2, because two parameters were spent on the line the residuals are measured from.
    residual_sd = _sd([g - (intercept + fitted_slope * b)
                       for b, g in zip(baselines, gains)], dof=2)
    predicted = [CEILING - b for b in baselines]
    rng = random.Random(seed)

    permuted: list[float] = []
    completed: list[float] = []
    for _ in range(draws):
        shuffled = gains[:]
        rng.shuffle(shuffled)
        r = _r_squared(baselines, shuffled)
        if r is not None:
            permuted.append(r)

        noisy = [p + rng.gauss(0.0, residual_sd) for p in predicted]
        r = _r_squared(baselines, noisy)
        if r is not None:
            completed.append(r)

    if not permuted or not completed:
        return None
    return (_reference("permutation (no relationship)", permuted),
            _reference("completion form (gain = remaining headroom)", completed),
            residual_sd)


def _sd(values: list[float], dof: int = 1) -> float:
    n = len(values)
    if n <= dof:
        return 0.0
    mean = sum(values) / n
    return (sum((v - mean) ** 2 for v in values) / (n - dof)) ** 0.5


def read(observations: list[Observation], *, draws: int = DRAWS,
         seed: int = SEED) -> HeadroomReading:
    """Read a headroom fit against both references, refusing to decide when they overlap.

    The order of the checks is the point. Separation is established *before* the
    observation is placed, because a sample where the two models predict the same
    r-squared cannot support a conclusion about which one holds -- however close the
    observation sits to either.
    """
    n = len(observations)
    baselines = [o.baseline for o in observations]
    gains = [o.delta for o in observations]
    observed = _r_squared(baselines, gains)
    slope = _slope(baselines, gains)

    refs = references(observations, draws=draws, seed=seed)
    if observed is None or slope is None or refs is None:
        empty = Reference("undefined", float("nan"), float("nan"), float("nan"))
        return HeadroomReading(
            observed_r_squared=observed if observed is not None else float("nan"),
            observed_slope=slope if slope is not None else float("nan"),
            n=n, permutation=empty, completion=empty, residual_sd=float("nan"),
            verdict=HeadroomVerdict.UNDEFINED,
            reasoning=("no fit to read: fewer than three points, or one of the two series "
                       "is constant, so r-squared is undefined"),
        )

    permutation, completion, residual_sd = refs
    caveats: list[str] = []

    if completion.lo <= permutation.hi:
        verdict = HeadroomVerdict.UNREADABLE
        reasoning = (
            f"at n={n} with a residual spread of {residual_sd:.1f} points, the completion "
            f"form predicts r-squared from {completion.lo:.2f} to {completion.hi:.2f} while "
            f"no relationship predicts {permutation.lo:.2f} to {permutation.hi:.2f}. The "
            "two overlap, so this sample cannot tell completion from no relationship at "
            "all and the fit must be reported as unreadable rather than as either. This is "
            "not a null result: it says the sample was too small or too noisy to ask"
        )
    elif observed <= permutation.hi:
        # At or below the permutation bulk. Below it is the strongest available evidence
        # of no relationship -- a fit worse than random pairing, which happens when the
        # gains lean the wrong way -- so both sides of the bulk are one conclusion.
        verdict = HeadroomVerdict.NOT_COMPLETION
        reasoning = (
            f"observed r-squared {observed:.3f} is at or below the permutation bulk "
            f"({permutation.lo:.2f} to {permutation.hi:.2f}) and clear of the completion "
            f"form (from {completion.lo:.2f}), so this arm's gains are not headroom-shaped "
            "-- and the sample was large and quiet enough that completion would have been "
            "detected had it held"
        )
    elif observed < completion.lo:
        verdict = HeadroomVerdict.PARTIAL
        reasoning = (
            f"observed r-squared {observed:.3f} sits above the permutation bulk (up to "
            f"{permutation.hi:.2f}) but below the completion form (from {completion.lo:.2f} "
            f"at a residual spread of {residual_sd:.1f} points). Headroom is present and "
            "does not account for the gains, so completion is not a sufficient reading. "
            "This is the direction the ladder calls unexplained, and unlike the fixed "
            "threshold it is not claimed as a discovery: the fit is short of what "
            "completion predicts, at a noise level that would have shown completion had it "
            "held"
        )
    else:
        verdict = HeadroomVerdict.COMPLETION
        reasoning = (
            f"observed r-squared {observed:.3f} reaches the completion form's bulk "
            f"(from {completion.lo:.2f}) and is clear of the permutation bulk (up to "
            f"{permutation.hi:.2f}), so this arm's gains are headroom-shaped and "
            "completion is a sufficient reading"
        )

    return HeadroomReading(
        observed_r_squared=observed, observed_slope=slope, n=n,
        permutation=permutation, completion=completion, residual_sd=residual_sd,
        verdict=verdict, reasoning=reasoning, caveats=caveats,
    )


def _slope(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom


def render(reading: HeadroomReading) -> str:
    lines = [
        f"headroom fit: {reading.verdict.value}",
        f"  n={reading.n}  observed r-squared {reading.observed_r_squared:.3f}  "
        f"slope {reading.observed_slope:+.3f}  residual spread {reading.residual_sd:.1f} pts",
        f"  permutation null:  {reading.permutation.lo:.2f} .. {reading.permutation.hi:.2f} "
        f"(median {reading.permutation.median:.2f})",
        f"  completion form:   {reading.completion.lo:.2f} .. {reading.completion.hi:.2f} "
        f"(median {reading.completion.median:.2f})",
        f"  references separated: {reading.references_are_separated}",
        f"  the fixed r-squared >= 0.5 rule would have said: "
        f"{'completion' if reading.reaches_the_fixed_threshold else 'not completion'}",
        "",
        f"  {reading.reasoning}",
    ]
    for c in reading.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
