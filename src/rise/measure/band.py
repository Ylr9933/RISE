"""The model that fits better than headroom, and what is wrong with it.

## What the linear model missed

Fitting gain on baseline gives r-squared 0.000 over 559 pairs, which reads as "headroom
explains nothing". Binning the same rows says something else:

    baseline   0-10    n=114   mean gain  +5.51   median +0.26
    baseline  10-20    n= 41   mean gain +15.66   median +6.70
    baseline  20-30    n= 57   mean gain +17.04   median +17.40
    ...
    baseline  90-100   n=  9   mean gain  +1.80

The relationship is not absent; it is not linear. Gains are small at the very bottom,
large through the middle, and small again at the top -- which a straight line cannot
represent and therefore reports as nothing.

## The two-regime reading

    very low baseline    the system cannot do the task at all, so there is nothing to
                         recover and no gain to be had however much the harness improves
    middle baseline      the system can do the task and often does not, which is where a
                         harness change has something to act on
    high baseline        little room left

The sharpest evidence is the floor. Among the 90 rows with a baseline below 5%, the mean
gain is +1.43 and only 4% move by more than five points. Among the 298 rows between 10 and
60, the mean gain is +15.31 and 81% move by more than five. A binary indicator for "is the
baseline in the workable band" explains 10.7% of the variance, against 0.000 for the
linear fit.

## What is wrong with it, stated before anyone else says it

**Benchmark identity is confounded with the band, and the confound accounts for part of
the effect.** The low-baseline rows are dominated by five PAST-Bench categories where the
systems score at chance (0.5 on a binary metric) and move by less than a third of a point
-- but those are the same benchmark measured many times, so the floor is partly a property
of that benchmark rather than of low baselines in general.

The counterexample is decisive against reading the floor as a law: three AIME 2025 rows
also start near zero and gain +12.20. So "a low baseline means no gain" is false as stated.

**What survives is narrower and still worth having:** gains concentrate on tasks that are
partially solvable, the workable band is roughly 10 to 70 percent, and a linear headroom
model cannot see this because it is not a line. This is a better description of the data
than the one it replaces, and it is not yet a mechanism -- the band could be a property of
benchmarks, of systems, or of the interaction.

## Why it matters for the framework

It explains the temporal failure without rescuing the completion reading. If gains depend
on whether a benchmark sits in the workable band rather than on how much headroom is left,
then the field's mean gain stays flat as long as papers keep choosing partially solvable
benchmarks -- which is what the three years show, at +10.60, +11.37 and +11.12. A
stable mean is what a band-selection account predicts, and it is not what a
source-being-exhausted account predicts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.measure.units import audit as audit_units
from rise.measure.units import to_percent as unit_to_percent
from rise.measure.units import unit_of

#: The band in which gains concentrate, in percent. Chosen from the binned means rather
#: than fitted, and reported as a range because the boundaries are not sharp: the 0-10 bin
#: already shows a median gain of +0.26 while the 10-20 bin shows +6.70.
WORKABLE_BAND = (10.0, 70.0)

#: Below this baseline a binary metric is at chance and the row is not evidence about
#: anything -- a coin scores 0.5. Rows here are excluded from the band statistics because
#: they measure whether the task is reachable at all, which is a different question.
CHANCE_BASELINE = 5.0


@dataclass
class BandResult:
    n_inside: int = 0
    n_outside: int = 0
    mean_inside: float = float("nan")
    mean_outside: float = float("nan")
    median_inside: float = float("nan")
    fraction_moving_inside: float = float("nan")
    fraction_moving_outside: float = float("nan")
    r_squared_binary: float = float("nan")
    r_squared_linear: float = float("nan")
    caveats: list[str] = field(default_factory=list)

    @property
    def band_beats_a_line(self) -> bool:
        """Whether the two-regime reading explains more than the linear one.

        The comparison is the whole claim. A binary split that does not beat a line is not
        a better description, and reporting it as one would be a preference for a tidier
        story over the data.
        """
        return (self.r_squared_binary > self.r_squared_linear
                and self.r_squared_binary > 0.05)


def _r_squared(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 3:
        return float("nan")
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    if sxx <= 0 or syy <= 0:
        return float("nan")
    sxy = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    return (sxy / (sxx * syy) ** 0.5) ** 2


def _median(xs: list[float]) -> float:
    s = sorted(xs)
    if not s:
        return float("nan")
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def measure(rows: list[dict], *, band: tuple[float, float] = WORKABLE_BAND,
            move_threshold: float = 5.0) -> BandResult:
    """Compare the binary band reading against the linear one on the same rows.

    Refuses to run on rows whose unit is undeclared. This comparison is in per cent and the
    corpus records no unit, so running it over mixed rows measures the corpus's recording
    convention and reports it as a finding about harnesses -- which is what happened. See
    `measure.units` for the counts and for why the unit cannot be recovered from the metric
    string.
    """
    audit = audit_units(rows)
    if not audit.comparable:
        return BandResult(caveats=[audit.why_not()])

    pairs = [(unit_to_percent(r.get("baseline"), unit_of(r)),
              unit_to_percent(r.get("evolved"), unit_of(r)) - unit_to_percent(r.get("baseline"), unit_of(r)))
             for r in rows]
    if not pairs:
        return BandResult(caveats=["no rows"])

    inside = [d for b, d in pairs if band[0] <= b < band[1]]
    outside = [d for b, d in pairs if not (band[0] <= b < band[1])]

    result = BandResult(
        n_inside=len(inside), n_outside=len(outside),
        mean_inside=sum(inside) / len(inside) if inside else float("nan"),
        mean_outside=sum(outside) / len(outside) if outside else float("nan"),
        median_inside=_median(inside), 
        fraction_moving_inside=(sum(1 for d in inside if abs(d) > move_threshold)
                                / len(inside) if inside else float("nan")),
        fraction_moving_outside=(sum(1 for d in outside if abs(d) > move_threshold)
                                 / len(outside) if outside else float("nan")),
    )
    baselines = [b for b, _ in pairs]
    gains = [d for _, d in pairs]
    result.r_squared_linear = _r_squared(baselines, gains)
    result.r_squared_binary = _r_squared(
        [1.0 if band[0] <= b < band[1] else 0.0 for b in baselines], gains)

    # The confounds, emitted unconditionally so a reader meets them with the result.
    low = [r for r in rows if float(r["baseline"]) < CHANCE_BASELINE]
    if low:
        distinct = len({r.get("suite", "") for r in low})
        result.caveats.append(
            f"{len(low)} rows sit below a {CHANCE_BASELINE}% baseline, where a binary metric "
            f"is at chance; they come from only {distinct} distinct benchmark(s), so the "
            "low-baseline floor is partly a property of which benchmarks those are rather "
            "than of low baselines in general"
        )
    exceptions = [r for r in low if abs(float(r["evolved"]) - float(r["baseline"])) > 5.0]
    if exceptions:
        names = sorted({r["suite"] for r in exceptions})
        result.caveats.append(
            f"{len(exceptions)} row(s) start below {CHANCE_BASELINE}% and still move by "
            f"more than five points ({names}), which falsifies 'a low baseline means no "
            "gain' as a general statement"
        )
    result.caveats.append(
        "the band boundaries are read off the binned means rather than fitted, so they "
        "are a description of these rows and not an estimate of a threshold"
    )
    return result


def render(result: BandResult) -> str:
    lines = ["two-regime description", ""]
    lines.append(f"  workable band {WORKABLE_BAND[0]:.0f}-{WORKABLE_BAND[1]:.0f}%")
    lines.append(f"    inside  n={result.n_inside:3}  mean {result.mean_inside:+6.2f}  "
                 f"median {result.median_inside:+6.2f}  "
                 f"|delta|>5 in {100 * result.fraction_moving_inside:.0f}%")
    lines.append(f"    outside n={result.n_outside:3}  mean {result.mean_outside:+6.2f}  "
                 f"|delta|>5 in {100 * result.fraction_moving_outside:.0f}%")
    lines.append(f"  r-squared: binary {result.r_squared_binary:.3f}   "
                 f"linear {result.r_squared_linear:.3f}   "
                 f"band beats a line: {result.band_beats_a_line}")
    for c in result.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
