"""Step 0: does the field's completion source show signs of running out?

## The prediction, and why it is the cheapest testable consequence

If completion draws on a finite source -- the generator's prior, or the accessible part
of the literature -- then as the field produces more systems, the accessible
improvements get taken. Two things should follow, and both are checkable against numbers
papers have already printed:

    later systems gain less                  the easy room has been used
    the gain/baseline slope approaches -1    what is left is exactly the headroom

The second is the sharper one, and getting it right took two wrong versions.

The obvious phrasing is "headroom explains more of the variance over time", and it is
wrong. As systems improve, baselines rise toward their ceilings, so the *variance* in
headroom shrinks -- and `gain = headroom` mechanically produces both a smaller mean and
a smaller spread. Variance explained therefore falls in a converging field, not rises.

What tightens is the **slope**. Early on, gains are whatever the method found and need not
correlate with how much room was left, giving a slope near zero. Late, the only gains
still available are the room that remains, giving a slope approaching -1. So:

    early era    slope near 0     gains are not explained by headroom
    late era     slope near -1    gains are nothing but headroom

and the prediction is that the slope moves from the first to the second.

## Why this is the right place to start

It needs no run, no model and no task set: it needs the pairs papers already report. So it
can falsify the framework's central prediction before anything is spent, and if the
prediction fails it makes the pre-registered two-arm experiment *more* necessary rather
than less -- a flat field would mean completion does not explain what has been happening,
which is the case where reachability matters.

## The confounds, which are severe and stated rather than corrected

Benchmarks change between papers, and a later paper may simply have chosen an easier
suite. Model generations change, and a stronger base model has both a higher baseline and
less room. Neither is correctable from the published numbers, so the analysis reports the
raw trend with intervals and, crucially, **the within-suite trend separately**: if the
prediction holds inside suites as well as across them, the benchmark confound cannot be
doing the work.

## What would falsify it

    headroom r-squared flat or falling over time, with within-suite agreement
    later systems gaining as much as earlier ones at the same headroom
    a suite whose later systems gain more at higher baselines

Any of those means completion is not exhausting, and the pre-registered experiment
becomes the only way to say anything.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from rise.measure.headroom import Observation, Signature, fit


@dataclass(frozen=True)
class DatedObservation(Observation):
    """A reported pair, with the year needed for a trend.

    Year is part of the record because the prediction is about *time*: the claim is that
    later work gains less because earlier work took the accessible room. A pair without a
    year cannot test that and is reported as undated rather than dropped silently.
    """

    year: int = 0

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.system, self.suite, self.model)


def load(path: Path | str) -> tuple[list[DatedObservation], list[dict], list[str]]:
    """Read the collected pairs, keeping undated ones out of the trend.

    Returns ``(dated, unusable, notes)``. The unusable list is returned rather than
    discarded so a reader can see what the sample cost: a meta-analysis that quietly
    drops the rows it could not use is reporting on a sample nobody can reconstruct.
    """
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    dated: list[DatedObservation] = []
    unusable: list[dict] = []

    for row in payload.get("pairs", []):
        year = row.get("year")
        if not year:
            unusable.append({**row, "why_unusable": "no year recorded"})
            continue
        if row.get("baseline") is None or row.get("evolved") is None:
            unusable.append({**row, "why_unusable": "baseline or evolved missing"})
            continue
        dated.append(DatedObservation(
            system=row["system"], suite=row["benchmark"], model=row["model"],
            baseline=float(row["baseline"]), evolved=float(row["evolved"]),
            source=row.get("source", ""), year=int(year),
        ))

    unusable.extend(payload.get("unusable_delta_only", []))
    return dated, unusable, payload.get("not_found", [])


@dataclass
class Trend:
    """The prediction's two halves, and the within-suite control."""

    n: int = 0
    years: list[int] = field(default_factory=list)
    overall: Signature | None = None
    by_era: list[tuple[int, Signature]] = field(default_factory=list)
    within_suite: list[tuple[str, Signature]] = field(default_factory=list)
    mean_gain_by_era: list[tuple[int, float]] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    @property
    def headroom_tightens(self) -> bool:
        """Whether the gain/baseline slope moves toward -1 over time.

        The slope and not the r-squared, which is the correction described in the module
        docstring: a converging field shrinks the *variance* in headroom, so variance
        explained falls even as the relationship becomes stronger. Both eras in the
        synthetic world fit perfectly (r-squared 1.0) and mean opposite things, which is
        exactly why r-squared cannot be the statistic.

        A slope that is flat or moves away from -1 falsifies the reading, and the caller
        is expected to say so rather than rounding it into support.
        """
        usable = [(y, s) for y, s in self.by_era if s.n >= 3]
        if len(usable) < 2:
            return False
        first, last = usable[0][1], usable[-1][1]
        if math.isnan(first.slope) or math.isnan(last.slope):
            return False
        return last.slope < first.slope

    @property
    def gains_shrink(self) -> bool:
        usable = [(y, g) for y, g in self.mean_gain_by_era]
        if len(usable) < 2:
            return False
        return usable[-1][1] < usable[0][1]

    def as_dict(self) -> dict:
        return {
            "n": self.n,
            "years": self.years,
            "overall": self.overall.as_dict() if self.overall else None,
            "by_era": [{"year": y, **s.as_dict()} for y, s in self.by_era],
            "within_suite": [{"suite": k, **s.as_dict()} for k, s in self.within_suite],
            "mean_gain_by_era": self.mean_gain_by_era,
            "headroom_tightens": self.headroom_tightens,
            "gains_shrink": self.gains_shrink,
            "caveats": self.caveats,
        }


def analyse(observations: list[DatedObservation], *, era_width: int = 1) -> Trend:
    """Fit the overall relationship, per era, and within each suite."""
    trend = Trend(n=len(observations))
    if not observations:
        trend.caveats.append("no dated observations")
        return trend

    trend.overall = fit(list(observations))
    trend.years = sorted({o.year for o in observations})

    buckets: dict[int, list[DatedObservation]] = {}
    for o in observations:
        buckets.setdefault(o.year // era_width * era_width, []).append(o)
    for year in sorted(buckets):
        sig = fit(list(buckets[year]))
        trend.by_era.append((year, sig))

    for year in sorted(buckets):
        gains = [o.delta for o in buckets[year]]
        trend.mean_gain_by_era.append((year, sum(gains) / len(gains)))

    suites: dict[str, list[DatedObservation]] = {}
    for o in observations:
        suites.setdefault(o.suite, []).append(o)
    for suite, obs in sorted(suites.items()):
        trend.within_suite.append((suite, fit(list(obs))))

    # The caveats a reader needs before believing any of it.
    if len(trend.years) < 3:
        trend.caveats.append(
            f"only {len(trend.years)} distinct years: a trend needs at least three to "
            "be more than a coincidence of two"
        )
    if len(suites) > 1:
        trend.caveats.append(
            "benchmark composition changes between years and cannot be corrected from "
            "published numbers; the within-suite fits are the control for it"
        )
    if trend.overall is not None and trend.overall.n < 15:
        trend.caveats.append(
            f"n={trend.overall.n}: this many points across this many benchmarks gives "
            "an indicative slope, not an estimate"
        )
    for suite, sig in trend.within_suite:
        if sig.n < 3:
            trend.caveats.append(
                f"suite {suite!r} has {sig.n} point(s): it cannot test the prediction "
                "on its own"
            )
    return trend


def render(trend: Trend) -> str:
    """A printable summary, with the falsification condition attached.

    The condition is printed rather than left in the docstring because the number is
    uninterpretable without it: a flat trend and a falling one mean different things and
    only the reader who knows which was predicted can tell.
    """
    lines = [f"dated pairs: {trend.n}   years: {trend.years}",
             f"  predicted: headroom r2 RISES over time and mean gain FALLS"]
    if trend.overall:
        o = trend.overall
        lines.append(f"  overall      slope {o.slope:+.3f}  r2 {o.r_squared:.3f}  "
                     f"n={o.n}")
    for year, sig in trend.by_era:
        lines.append(f"  {year}         slope {sig.slope:+.3f}  r2 {sig.r_squared:.3f}  "
                     f"n={sig.n}")
    for year, gain in trend.mean_gain_by_era:
        lines.append(f"  {year} mean gain {gain:+.2f}")
    for suite, sig in trend.within_suite:
        lines.append(f"  within {suite:22} slope {sig.slope:+.3f}  "
                     f"r2 {sig.r_squared:.3f}  n={sig.n}")
    lines.append(f"  headroom tightens: {trend.headroom_tightens}   "
                 f"gains shrink: {trend.gains_shrink}")
    for c in trend.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
