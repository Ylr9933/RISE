"""The headroom signature: does a gain scale with how much room was left?

## The discriminator

Completion fills a gap. So its gain should be largest where the starting point is
weakest and should vanish as the starting point approaches its ceiling. An
improvement to the machinery that produces improvements has no reason to care how
much room the starting point had.

That gives a slope to measure, and it turns a verbal argument into a number with a
stated falsification condition:

    gain_i = a + b * baseline_i
    b < 0 and headroom explains most of the variance  ->  completion is sufficient
    b ~ 0, or headroom explains little                ->  something else is needed

## Why the condition is "explains most of the variance" and not "is negative"

A negative slope on its own is weak: any benchmark with a ceiling has one, because
a system at 95% cannot gain 20 points no matter what it does. The discriminator only
bites when headroom accounts for *most* of the spread in gains. Below that threshold
the honest report is that the data cannot separate the readings, and the number says
so instead of a verdict.

## The power problem, which is the real obstacle

Ranges here are narrow by construction: harness evolution is evaluated on suites
where the baseline already sits between 20% and 95%, so the regressor spans a factor
of a few and the residual is dominated by which task suite each point came from.
With n in the teens and a confound between suite and baseline, the slope is
estimable but the *variance explained* is not stable. Reporting an interval and n
alongside is therefore mandatory rather than polite, and a single-suite sample is
marked as such because suite differences cannot be separated from headroom in it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Observation:
    """One reported (baseline, evolved) pair.

    Every field is required to be *reported* by the source rather than inferred: a
    point whose baseline was never printed cannot be used, because reconstructing a
    baseline from a delta is how a table acquires points the authors never measured.
    """

    system: str
    suite: str
    model: str
    baseline: float
    evolved: float
    source: str

    @property
    def delta(self) -> float:
        return self.evolved - self.baseline


@dataclass
class Signature:
    """The fitted slope, with the quantities needed to read it honestly."""

    n: int = 0
    slope: float = float("nan")
    intercept: float = float("nan")
    r: float = float("nan")
    r_squared: float = float("nan")
    slope_ci95: tuple[float, float] = (float("nan"), float("nan"))
    mean_delta: float = float("nan")
    n_suites: int = 0
    suites: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    @property
    def headroom_is_sufficient(self) -> bool:
        """Whether *this sample's* fit supports reading the gains as completion alone.

        Threshold on variance explained, not on the sign of the slope: compressed
        ranges make a negative slope nearly guaranteed and nearly uninformative, and
        what distinguishes the readings is whether headroom leaves anything to explain.

        Deliberately says nothing about n. Sample size is statistical power, not part
        of the definition, and folding a minimum into this predicate would report a
        well-fitted small sample as "headroom insufficient" -- which reads as evidence
        for the opposite conclusion. Power is carried in :attr:`caveats` instead, where
        a reader sees it as a limitation rather than as a result.
        """
        return (self.slope < 0
                and not math.isnan(self.r_squared) and self.r_squared >= 0.5)

    def as_dict(self) -> dict:
        return {
            "n": self.n,
            "n_suites": self.n_suites,
            "slope": self.slope,
            "slope_ci95": list(self.slope_ci95),
            "intercept": self.intercept,
            "r_squared": self.r_squared,
            "mean_delta": self.mean_delta,
            "headroom_is_sufficient": self.headroom_is_sufficient,
            "suites": self.suites,
            "caveats": self.caveats,
        }


def _pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return float("nan")
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    if sxx <= 0 or syy <= 0:
        return float("nan")
    return sxy / math.sqrt(sxx * syy)


def fit(observations: list[Observation]) -> Signature:
    """OLS of delta on baseline, with the caveats the sample actually warrants."""
    if not observations:
        return Signature(caveats=["no observations"])
    xs = [o.baseline for o in observations]
    ds = [o.delta for o in observations]
    n = len(xs)
    sig = Signature(n=n, mean_delta=sum(ds) / n)
    sig.suites = sorted({o.suite for o in observations})
    sig.n_suites = len(sig.suites)

    if n < 3:
        sig.caveats.append(f"n={n}: too few points for a slope")
        return sig

    r = _pearson(xs, ds)
    sig.r = r
    sig.r_squared = r * r if not math.isnan(r) else float("nan")
    mx, md = sum(xs) / n, sum(ds) / n
    sxx = sum((a - mx) ** 2 for a in xs)
    if sxx <= 0:
        sig.caveats.append("every observation shares one baseline; no slope exists")
        return sig
    slope = sum((a - mx) * (b - md) for a, b in zip(xs, ds)) / sxx
    sig.slope = slope
    sig.intercept = md - slope * mx

    # Standard error of the slope, then a normal-approximation interval. With n in
    # the teens this understates the width, which is why it is reported next to n
    # rather than instead of it.
    resid = [b - (sig.intercept + slope * a) for a, b in zip(xs, ds)]
    dof = n - 2
    if dof > 0 and sxx > 0:
        se = math.sqrt(sum(e * e for e in resid) / dof / sxx)
        sig.slope_ci95 = (slope - 1.96 * se, slope + 1.96 * se)
    else:
        sig.caveats.append("no residual degrees of freedom; interval not estimable")

    if sig.n_suites > 1:
        # The confound that matters: a suite with a low baseline and a large gain
        # produces the same negative slope as a genuine headroom effect, and the two
        # cannot be told apart without within-suite variation.
        within = _within_suite_slopes(observations)
        if within:
            sig.caveats.append(
                "suite and baseline are confounded across the pooled sample; "
                f"within-suite slopes are {[round(s, 3) for s in within]}"
            )
    if n < 15:
        sig.caveats.append(f"n={n}: a slope from this many points is indicative only")

    # Whether the threshold verdict means anything depends on whether this sample could
    # have produced the opposite verdict, which a fixed r-squared cut cannot say. Both
    # directions of failure are recorded, because each is a different way for the rule to
    # mislead: a low fit at a sample that could not have fitted well is not evidence
    # against completion, and a high fit inside what random pairing produces at a small n
    # is not evidence for it.
    sig.caveats.extend(_power_caveats(observations, sig))
    return sig


def _power_caveats(observations: list[Observation], sig: Signature) -> list[str]:
    """What the sample could have shown, attached to whichever verdict it produced.

    Imported here rather than at module scope because `measure.reference` reads
    `Observation` from this module; the dependency runs one way and this is the cheaper
    place to keep it. Draws are capped below the reference module's default because this
    feeds a caveat rather than a recorded verdict, and `fit` is called once per arm.
    """
    if sig.n < 3 or math.isnan(sig.r_squared):
        return []
    from rise.measure.reference import HeadroomVerdict, read

    reading = read(observations, draws=1000)
    if reading.verdict is HeadroomVerdict.UNREADABLE:
        return [
            f"this fit cannot be read either way at n={sig.n}: a residual spread of "
            f"{reading.residual_sd:.1f} points makes the completion form predict "
            f"r-squared from {reading.completion.lo:.2f}, which overlaps what random "
            f"pairing produces, so the sample could not have returned a decisive answer"
        ]
    if sig.headroom_is_sufficient:
        return [
            f"the fit clears the threshold but sits within what random pairing produces at "
            f"n={sig.n} (up to {reading.permutation.hi:.2f}), so completion is not "
            "established by this sample"
        ]
    if reading.verdict is HeadroomVerdict.PARTIAL:
        return [
            f"headroom is present and short of what completion predicts "
            f"(r-squared {reading.observed_r_squared:.2f} against a completion form "
            f"reaching {reading.completion.lo:.2f}), so completion does not account for "
            "the gains"
        ]
    return []


def _within_suite_slopes(observations: list[Observation]) -> list[float]:
    """Slopes computed inside a single suite, where the suite cannot be a confound.

    This is the closest thing to a clean test available from published numbers, so it
    is computed and reported even when the pooled figure is what gets quoted.
    """
    by_suite: dict[str, list[Observation]] = {}
    for o in observations:
        by_suite.setdefault(o.suite, []).append(o)
    out: list[float] = []
    for suite, obs in sorted(by_suite.items()):
        if len(obs) < 3:
            continue
        xs = [o.baseline for o in obs]
        ds = [o.delta for o in obs]
        mx, md = sum(xs) / len(xs), sum(ds) / len(ds)
        sxx = sum((a - mx) ** 2 for a in xs)
        if sxx <= 0:
            continue
        out.append(sum((a - mx) * (b - md) for a, b in zip(xs, ds)) / sxx)
    return out


#: HarnessX Table 4, pass@2, fifteen model-benchmark configurations, copied verbatim.
#: The table reports "Evolved = peak accuracy achieved", so every delta here is a
#: maximum over up to fifteen rounds on the same task set it is scored on -- a
#: selection effect that inflates the gain and is not corrected for below, because
#: correcting it needs the unselected trajectory, which the paper does not print.
HARNESSX_TABLE4: tuple[Observation, ...] = tuple(
    Observation(system="HarnessX", suite=suite, model=model,
                baseline=base, evolved=evolved,
                source="harnessx.txt:881-899, Table 4 (pass@2)")
    for suite, model, base, evolved in (
        ("ALFWorld", "Sonnet 4.6", 83.6, 94.8),
        ("ALFWorld", "GPT-5.4", 76.9, 97.8),
        ("ALFWorld", "Qwen3.5-9B", 53.0, 97.0),
        ("WebShop", "Sonnet 4.6", 60.0, 76.0),
        ("WebShop", "GPT-5.4", 55.0, 73.0),
        ("WebShop", "Qwen3.5-9B", 36.0, 49.0),
        ("GAIA", "Sonnet 4.6", 73.8, 83.5),
        ("GAIA", "GPT-5.4", 73.8, 73.8),
        ("GAIA", "Qwen3.5-9B", 20.3, 37.4),
        ("SWE-bench Verified", "Sonnet 4.6", 76.4, 87.3),
        ("SWE-bench Verified", "GPT-5.4", 45.5, 63.6),
        ("SWE-bench Verified", "Qwen3.5-9B", 23.6, 41.8),
        ("tau3-Bench", "Sonnet 4.6", 89.6, 95.0),
        ("tau3-Bench", "GPT-5.4", 76.2, 90.7),
        ("tau3-Bench", "Qwen3.5-9B", 93.5, 94.6),
    )
)

#: RRSI Table 3: the same method under two frozen policies. Two points cannot give a
#: slope; recorded because it is the *within-method* contrast, which is the closest
#: published thing to an experimental manipulation of headroom.
RRSI_TABLE3: tuple[Observation, ...] = (
    Observation(system="RRSI", suite="Terminal-Bench 2.1", model="Claude Opus 4.8",
                baseline=74.2, evolved=80.2, source="rrsi_clean.txt:522-528, Table 3"),
    Observation(system="RRSI", suite="Terminal-Bench 2.1", model="Gemini 3.5 Flash",
                baseline=64.6, evolved=78.7, source="rrsi_clean.txt:522-528, Table 3"),
)

#: HarnessX's own five-suite means, for a suite-level view of the same data.
HARNESSX_SUITE_MEANS: tuple[Observation, ...] = tuple(
    Observation(system="HarnessX", suite=suite, model="mean of three",
                baseline=base, evolved=evolved,
                source="derived from harnessx.txt:881-899")
    for suite, base, evolved in (
        ("ALFWorld", 71.2, 96.5),
        ("WebShop", 50.3, 66.0),
        ("GAIA", 56.0, 64.9),
        ("SWE-bench Verified", 48.5, 64.2),
        ("tau3-Bench", 86.4, 93.4),
    )
)
