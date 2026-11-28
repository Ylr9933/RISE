"""Exploratory statistics over published harness-evolution score pairs.

Conclusion flags require a complete unit audit. Raw fits from unresolved or
non-rate rows remain available for inspection, with an explicit caveat.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from rise.measure.headroom import Observation
from rise.measure.nullmodel import NullModel, small_sample_null
from rise.measure.units import Audit, audit, to_percent, unit_of

#: Bundled published-pair corpus.
CORPUS = Path(__file__).with_name("pairs_raw.json")


@dataclass
class YearResult:
    year: int
    n: int = 0
    systems: int = 0
    suites: int = 0
    slope: float = float("nan")
    r_squared: float = float("nan")
    mean_gain: float = float("nan")
    p_value: float = float("nan")


@dataclass
class CorpusResult:
    n_pairs: int = 0
    n_systems: int = 0
    pooled_r_squared: float = float("nan")
    pooled_slope: float = float("nan")
    pooled_mean_gain: float = float("nan")
    by_year: list[YearResult] = field(default_factory=list)
    pooled_null: NullModel | None = None
    caveats: list[str] = field(default_factory=list)
    unit_audit: Audit | None = None

    @property
    def temporal_prediction_holds(self) -> bool | None:
        """Whether the slope moves toward -1 and the mean gain falls.

        Both halves are required, because they are two faces of the same claim: gains
        becoming nothing but headroom necessarily makes the mean fall as baselines rise.
        Checking only the slope would accept a corpus where the mean is flat.
        """
        if self.unit_audit is None or not self.unit_audit.comparable or not self.n_pairs:
            return None
        years = [y for y in self.by_year if y.n >= 5]
        if len(years) < 3:
            return False
        slopes_move_to_minus_one = years[-1].slope < years[0].slope
        gains_fall = years[-1].mean_gain < years[0].mean_gain
        return slopes_move_to_minus_one and gains_fall

    @property
    def headroom_explains_the_gains(self) -> bool | None:
        """The pooled criterion, against the same null the small-sample work used."""
        if self.unit_audit is None or not self.unit_audit.comparable or not self.n_pairs:
            return None
        return (self.pooled_r_squared >= 0.5 and self.pooled_slope < 0
                and self.pooled_null is not None
                and self.pooled_null.r_squared_is_meaningful)

    def as_dict(self) -> dict:
        return {
            "unit_audit": self.unit_audit.as_dict() if self.unit_audit else None,
            "n_pairs": self.n_pairs,
            "n_systems": self.n_systems,
            "pooled": {"slope": self.pooled_slope,
                       "r_squared": self.pooled_r_squared,
                       "mean_gain": self.pooled_mean_gain},
            "pooled_null": self.pooled_null.as_dict() if self.pooled_null else None,
            "by_year": [y.__dict__ for y in self.by_year],
            "headroom_explains_the_gains": self.headroom_explains_the_gains,
            "temporal_prediction_holds": self.temporal_prediction_holds,
            "caveats": self.caveats,
        }


def load_corpus(path: Path | str = CORPUS, *,
                primary_only: bool = True) -> list[dict]:
    """Read the corpus, by default excluding the negative-re-evaluation tier.

    The tier is excluded by default rather than included-and-flagged, because pooling a
    re-evaluation with the claim it re-evaluates would average a result with its own
    refutation. A caller wanting the critique literature asks for it explicitly.
    """
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = [p for p in payload["pairs"] if p["pair_type"] == "seed_to_evolved"]
    if primary_only:
        rows = [p for p in rows if p["evidence_tier"] == "primary_claim"]
    return rows


def _observations(rows: list[dict]) -> list[Observation]:
    return [Observation(p["system"], p["suite"], p["model"],
                        float(p["baseline"]), float(p["evolved"]), p["source"])
            for p in rows]


def run(path: Path | str = CORPUS, *, draws: int = 20000) -> CorpusResult:
    """Pooled fit, per-year fits, and the two predictions tested against both."""
    from rise.measure.headroom import fit

    rows = load_corpus(path)
    unit_audit = audit(rows)
    result = CorpusResult(n_pairs=len(rows), n_systems=len({r["system"] for r in rows}),
                          unit_audit=unit_audit)
    if rows and not unit_audit.comparable:
        result.caveats.append(
            "Raw pooled and yearly statistics are exploratory and cannot support "
            "conclusions because units are not comparable. " + unit_audit.why_not()
        )
    elif rows:
        rows = [{**row, "baseline": to_percent(float(row["baseline"]), unit_of(row)),
                 "evolved": to_percent(float(row["evolved"]), unit_of(row))}
                for row in rows]
    if not rows:
        result.caveats.append("no rows after filtering")
        return result

    obs = _observations(rows)
    pooled = fit(obs)
    result.pooled_slope = pooled.slope
    result.pooled_r_squared = pooled.r_squared
    result.pooled_mean_gain = pooled.mean_delta
    result.pooled_null = small_sample_null(obs, draws=draws)

    for year in sorted({r["year"] for r in rows}):
        group = [r for r in rows if r["year"] == year]
        sig = fit(_observations(group))
        null = small_sample_null(_observations(group), draws=min(draws, 5000))
        result.by_year.append(YearResult(
            year=year, n=sig.n,
            systems=len({r["system"] for r in group}),
            suites=len({r["suite"] for r in group}),
            slope=sig.slope, r_squared=sig.r_squared,
            mean_gain=sig.mean_delta, p_value=null.p_value,
        ))

    sizes = [y.n for y in result.by_year]
    if max(sizes) > 10 * max(1, min(sizes)):
        result.caveats.append(
            f"the years differ by more than an order of magnitude in size ({sizes}), so a "
            "per-year number is a different population rather than a point on a series"
        )
    if result.n_systems / max(result.n_pairs, 1) < 0.2:
        result.caveats.append(
            f"{result.n_systems} systems across {result.n_pairs} pairs: many contribute "
            "one row, so a pooled fit is dominated by whichever system reported most"
        )
    return result


def render(result: CorpusResult) -> str:
    lines = ["corpus-wide result", ""]
    if result.unit_audit and not result.unit_audit.comparable:
        lines.append("  raw statistics below are exploratory and use non-comparable units")
    lines.append(f"  pairs {result.n_pairs}   systems {result.n_systems}")
    lines.append(f"  pooled   slope {result.pooled_slope:+.3f}   "
                 f"r2 {result.pooled_r_squared:.3f}   "
                 f"mean gain {result.pooled_mean_gain:+.2f}")
    lines.append("")
    lines.append(f"  {'year':>6} {'n':>5} {'sys':>5} {'suites':>7} {'slope':>8} "
                 f"{'r2':>7} {'p':>7} {'mean':>7}")
    for y in result.by_year:
        lines.append(f"  {y.year:>6} {y.n:>5} {y.systems:>5} {y.suites:>7} "
                     f"{y.slope:>+8.3f} {y.r_squared:>7.3f} {y.p_value:>7.3f} "
                     f"{y.mean_gain:>+7.2f}")
    lines.append("")
    lines.append(f"  headroom explains the gains      : "
                 f"{result.headroom_explains_the_gains}")
    lines.append(f"  temporal prediction holds        : "
                 f"{result.temporal_prediction_holds}")
    for c in result.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
