"""Choosing which tasks are usable, and which half each one goes to.

## Selecting on a point estimate selects on noise

`probe.calibration` keeps the tasks whose measured baseline falls in the workable band. The
measurement is a proportion over a finite number of attempts, so it has an interval, and a
task whose baseline is 9.4 per cent plus or minus five is not a task at 9.4 per cent -- it is
a task that might be at 4 and might be at 15. Admitting it because the point estimate landed
just inside the band is selecting on the noise, and it biases the set towards tasks that
happened to measure high, which is a bias in the direction of the study's own predictor.

So a task is kept only when its **interval** lies inside the band, and the tasks whose
interval straddles an edge are reported separately rather than dropped. They are the honest
"we could not tell" set, and recording them is what lets a later reader see whether the
exclusions could have changed the answer.

The interval is Wilson's rather than the textbook normal approximation, because the cases
that matter here are exactly the ones where the approximation is worst: proportions near
zero, which is where a benchmark's unworkable tasks live. A normal interval can go negative
and can claim a precision it does not have at 2/8.

## Allocating the split by baseline, not at random

The held-out half is what the headroom rung reads, and that rung needs the baseline to
*vary* -- a half whose tasks all sit near the same difficulty cannot estimate a slope
however well calibrated it is. Allocating systematically over the tasks sorted by baseline
gives both halves the same spread, which is the efficient design for a regression and it is
also fair: a random split with 89 tasks regularly produces halves that differ by ten points
in mean baseline, and then the two halves are not comparable.

The allocation is deterministic given the scores and the count, which is what makes the split
reproducible and stops it being chosen after the fact.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from rise.measure.band import WORKABLE_BAND

#: 95 per cent. Stated as a constant so the interval's meaning is not buried in a call.
Z_95 = 1.959963985

#: Attempts at zero successes needed before the top of the interval falls below the band's
#: floor, so a task can be called too hard rather than undecided. Thirty-five, which is worth
#: knowing before choosing an attempt count for the calibration pass: at twenty, *nothing* is
#: ever classified too hard and every failure is honestly undecided instead.
ATTEMPTS_TO_DECIDE_A_FAILURE = 35


def wilson(successes: int, trials: int, *, z: float = Z_95) -> tuple[float, float]:
    """The Wilson score interval for a proportion, in per cent.

    Chosen over the normal approximation because the proportions this is applied to include
    zero and near-zero, where the normal interval is not merely inaccurate but can extend
    below zero and imply a precision the sample does not have.
    """
    if trials <= 0:
        return 0.0, 100.0
    # The bounds are exactly 0 and exactly 100 at the ends, and floating point must not be
    # allowed to say otherwise: a lower bound of 2.8e-15 on a task that failed every attempt
    # is a task that looks like it is above a band floor of zero, which is the sort of thing
    # that decides a membership test by rounding.
    if successes <= 0:
        return 0.0, min(100.0, 100.0 * z * z / (trials + z * z))
    if successes >= trials:
        return max(0.0, 100.0 * trials / (trials + z * z)), 100.0

    phat = successes / trials
    denominator = 1 + z * z / trials
    centre = (phat + z * z / (2 * trials)) / denominator
    half = (z / denominator) * math.sqrt(
        phat * (1 - phat) / trials + z * z / (4 * trials * trials))
    return max(0.0, (centre - half) * 100.0), min(100.0, (centre + half) * 100.0)


def attempts_to_place(proportion: float, *,
                      band: tuple[float, float] = WORKABLE_BAND,
                      limit: int = 20000) -> int | None:
    """Attempts needed before a task at this difficulty is *decidably* inside the band.

    The number decides whether a calibration pass is affordable, and it is much larger near
    the edges than the band's width suggests:

        task at  20%   28 attempts
        task at  25%   14
        task at  40%    8
        task at  60%   74
        task at  65%  313
        task at  15%  124
        task at  12%  821

    **So the nominal band is not the effective one.** The band is 10 to 70 per cent, but a
    task can only be shown to be inside it if its interval fits, and near an edge the
    interval cannot fit without an attempt count nobody will pay. The effective band is
    roughly 20 to 60 per cent, and a task outside that is not excluded for being unsuitable
    -- it is excluded for being unplaceable, which is a different sentence and a different
    remedy.

    Returns None only for a point that no attempt count can place, which is exactly the two
    edges: a task at 10 per cent can never have an interval whose lower bound is at least 10,
    and at 70 never one below 70. A task at 69 per cent is placeable in principle and needs
    about eight thousand attempts, so the useful statement near an edge is "unaffordable"
    rather than "impossible" -- and the caller decides which of those it is.
    """
    if not 0.0 < proportion < 1.0:
        return None
    lo, hi = band
    for trials in range(1, limit + 1):
        successes = round(proportion * trials)
        interval_lo, interval_hi = wilson(successes, trials)
        if interval_lo >= lo and interval_hi < hi:
            return trials
    return None


@dataclass(frozen=True)
class Measured:
    """One task's baseline, with the raw counts it came from."""

    task: str
    successes: int
    trials: int
    error: str = ""

    @property
    def baseline(self) -> float:
        return 100.0 * self.successes / self.trials if self.trials else float("nan")

    @property
    def interval(self) -> tuple[float, float]:
        return wilson(self.successes, self.trials)

    @property
    def usable(self) -> bool:
        return self.trials > 0 and not self.error


@dataclass
class Selection:
    """Which tasks were kept, which were excluded, and why each exclusion happened.

    The three exclusion reasons are kept apart because they call for different responses:
    `too_easy` and `too_hard` mean the pool should be widened or the harness strengthened,
    while `uncertain` means the measurement was too imprecise to decide and the response is
    more attempts on that task rather than a different task.
    """

    kept: list[str] = field(default_factory=list)
    too_easy: list[str] = field(default_factory=list)
    too_hard: list[str] = field(default_factory=list)
    uncertain: list[str] = field(default_factory=list)
    unmeasured: list[str] = field(default_factory=list)
    band: tuple[float, float] = WORKABLE_BAND
    #: Every baseline the pass saw, so the effective band can be reported from the pool
    #: rather than from the buckets -- a bucket holds names, and a name is not a difficulty.
    baselines: tuple[float, ...] = ()
    caveats: list[str] = field(default_factory=list)

    @property
    def n_kept(self) -> int:
        return len(self.kept)

    def as_dict(self) -> dict:
        effective = self.effective_band()
        return {"kept": self.kept, "n_kept": self.n_kept,
                "effective_band": list(effective) if effective else None,
                "too_easy": self.too_easy, "too_hard": self.too_hard,
                "uncertain": self.uncertain, "unmeasured": self.unmeasured,
                "band": list(self.band), "caveats": self.caveats}

    def effective_band(self) -> tuple[float, float] | None:
        """The part of the band a calibration pass could actually populate.

        Reported next to the kept count because the two failures look identical in a result
        and are not: a pool with nothing in band because the harness is too weak, and a pool
        with nothing in band because the tasks sit too near the edges to be placed.
        """
        placeable = [b for b in self.baselines
                     if attempts_to_place(b / 100.0, band=self.band) is not None]
        if not placeable:
            return None
        return min(placeable), max(placeable)

    def why_not(self) -> str:
        parts = []
        if self.too_hard:
            parts.append(f"{len(self.too_hard)} tasks are below the band, where a binary "
                         "metric is near chance and a harness change has no surface")
        if self.too_easy:
            parts.append(f"{len(self.too_easy)} tasks are at or above the top of the band, "
                         "where there is little left to gain")
        if self.uncertain:
            parts.append(f"{len(self.uncertain)} tasks have an interval straddling a band "
                         "edge, so whether they belong is not decidable at this attempt "
                         "count -- more attempts on those tasks is the fix, not more tasks")
        if self.unmeasured:
            parts.append(f"{len(self.unmeasured)} tasks were never scored")
        return "; ".join(parts) if parts else "every measured task was kept"


def select(measured: list[Measured], *,
           band: tuple[float, float] = WORKABLE_BAND) -> Selection:
    """Keep the tasks whose baseline interval lies inside the band.

    The interval test rather than the point estimate is the whole point: a task measured at
    9.4 per cent from eight attempts is a task that might be at 4 or at 15, and keeping it
    because the estimate landed inside the band selects for having measured high.
    """
    result = Selection(band=band,
                       baselines=tuple(m.baseline for m in measured if m.usable))
    lo, hi = band
    for item in measured:
        if not item.usable:
            result.unmeasured.append(item.task)
            continue
        interval_lo, interval_hi = item.interval
        if interval_hi < lo:
            result.too_hard.append(item.task)
        elif interval_lo >= hi:
            result.too_easy.append(item.task)
        elif interval_lo >= lo and interval_hi < hi:
            result.kept.append(item.task)
        else:
            result.uncertain.append(item.task)

    if result.n_kept < 12:
        result.caveats.append(
            f"only {result.n_kept} tasks are decidable and in band; the pool must be "
            "widened before the split can be drawn"
        )
    effective = result.effective_band()
    nominal_width = band[1] - band[0]
    if effective and (effective[1] - effective[0]) <= 0.6 * nominal_width:
        result.caveats.append(
            f"the pool spans {effective[0]:.0f}-{effective[1]:.0f} per cent, not the "
            f"nominal {band[0]:.0f}-{band[1]:.0f}: a task near an edge cannot be shown to "
            "be inside the band at any affordable attempt count, so the effective band is "
            "narrower than the band. Tasks outside it are unplaceable rather than "
            "unsuitable, and the remedy is a different pool rather than a bigger budget"
        )
    if result.uncertain and len(result.uncertain) > 0.25 * max(1, len(measured)):
        result.caveats.append(
            f"{len(result.uncertain)} of {len(measured)} tasks are undecided, which means "
            "the attempt count is too low to place them rather than that the band is wrong"
        )
    return result


@dataclass(frozen=True)
class Split:
    """The frozen task set: which tasks the loop may see, and which it may not."""

    held_in: tuple[str, ...]
    held_out: tuple[str, ...]
    held_out_baselines: tuple[float, ...] = ()
    held_in_baselines: tuple[float, ...] = ()
    caveats: tuple[str, ...] = ()

    @property
    def n_total(self) -> int:
        return len(self.held_in) + len(self.held_out)

    def baseline_spread(self, half: str) -> float:
        values = self.held_out_baselines if half == "held_out" else self.held_in_baselines
        return (max(values) - min(values)) if len(values) > 1 else 0.0

    def as_dict(self) -> dict:
        return {"held_in": list(self.held_in), "held_out": list(self.held_out),
                "held_out_baselines": list(self.held_out_baselines),
                "held_in_baselines": list(self.held_in_baselines),
                "n_total": self.n_total,
                "held_out_spread": self.baseline_spread("held_out"),
                "held_in_spread": self.baseline_spread("held_in"),
                "caveats": list(self.caveats)}


def allocate(measured: list[Measured], *, held_out: int,
             minimum_held_in: int = 20) -> Split:
    """Split the kept tasks, spreading the baseline over both halves.

    Systematic rather than random: with this many tasks a random split regularly produces
    halves whose mean baselines differ by ten points, and the held-out half is the one the
    slope is estimated on, so a half that happens to be uniformly hard is not comparable to
    one that is not.

    Ties are broken by task name so the allocation is reproducible: two runs of the same
    measurements must produce the same split, or the experiment's task set changes between
    runs and the result is not reportable.
    """
    kept = [m for m in measured if m.usable]
    kept.sort(key=lambda m: (m.baseline, m.task))
    caveats: list[str] = []

    if held_out >= len(kept):
        caveats.append(
            f"held-out was asked for {held_out} tasks and only {len(kept)} are available, "
            "so there is no held-in half at all and the loop has nothing to evolve against. "
            "This is a pool that failed the calibration, not a split that needs adjusting"
        )
    elif len(kept) - held_out < minimum_held_in:
        caveats.append(
            f"allocating {held_out} to held-out leaves {len(kept) - held_out} held-in, "
            f"below the minimum of {minimum_held_in}: the loop would be given a set small "
            "enough to overfit inside the run"
        )

    # Assign from the extremes inward so each half receives both hard and easy tasks. Every
    # other item, taken from the sorted list, does the same thing more simply and is what is
    # used: the point is that the halves interleave in baseline rather than divide it.
    held_out_names: list[str] = []
    held_in_names: list[str] = []
    for index, item in enumerate(kept):
        (held_out_names if index % 2 else held_in_names).append(item.task)

    # The alternating assignment gives the halves near-equal size; move the surplus into
    # held-in so the requested held-out count is met exactly, taking from the middle of the
    # held-out order so the spread is disturbed as little as possible.
    by_name = {m.task: m for m in kept}
    while len(held_out_names) > held_out:
        middle = len(held_out_names) // 2
        held_in_names.append(held_out_names.pop(middle))
    while len(held_out_names) < held_out and held_in_names:
        held_out_names.append(held_in_names.pop(len(held_in_names) // 2))

    held_out_sorted = sorted(held_out_names)
    held_in_sorted = sorted(held_in_names)
    return Split(
        held_in=tuple(held_in_sorted), held_out=tuple(held_out_sorted),
        held_out_baselines=tuple(round(by_name[t].baseline, 3) for t in held_out_sorted),
        held_in_baselines=tuple(round(by_name[t].baseline, 3) for t in held_in_sorted),
        caveats=tuple(caveats),
    )


def render(result: Selection | Split) -> str:
    if isinstance(result, Selection):
        effective = result.effective_band()
        lines = [f"task selection: {result.n_kept} kept of "
                 f"{result.n_kept + len(result.too_easy) + len(result.too_hard) + len(result.uncertain) + len(result.unmeasured)}",
                 f"  band {result.band[0]:.0f}-{result.band[1]:.0f}%",
                 f"  {result.why_not()}"]
        if effective:
            lines.append(f"  effective band from this pool {effective[0]:.0f}-"
                         f"{effective[1]:.0f}%")
        for caveat in result.caveats:
            lines.append(f"  caveat: {caveat}")
        return "\n".join(lines)
    lines = [f"split: {len(result.held_in)} held-in / {len(result.held_out)} held-out",
             f"  held-out baseline spread {result.baseline_spread('held_out'):.1f} points",
             f"  held-in  baseline spread {result.baseline_spread('held_in'):.1f} points"]
    for caveat in result.caveats:
        lines.append(f"  caveat: {caveat}")
    return "\n".join(lines)
