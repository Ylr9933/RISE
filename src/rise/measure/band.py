"""Compare a descriptive baseline band with a linear fit on comparable scores.

The earlier corpus band finding was withdrawn because the source data mix units.
The default boundaries are provisional design parameters, not estimated thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.measure.units import audit as audit_units
from rise.measure.units import to_percent as unit_to_percent
from rise.measure.units import unit_of

#: Provisional percentage band used for task selection.
WORKABLE_BAND = (10.0, 70.0)

#: Provisional low-score cutoff in percent. Chance depends on the task metric.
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
