"""Step 0, run: does headroom explain the gains, and does pooling hide it?

## What was measured

Twenty-five published (baseline, evolved) pairs transcribed from three papers, fitted
three ways: pooled across every pair, within each benchmark using the model sweep one
paper supplies, and within one benchmark across data subsets.

## The result

    pooled, all 25 pairs, 14 benchmarks      slope -0.281   r2 0.246   undecidable
    ALFWorld, three models                   slope -1.044   r2 0.993   headroom-dominated
    tau3-Bench, three models                 slope -0.750   r2 0.989   headroom-dominated
    SWE-bench Verified, three models         slope -0.144   r2 0.839   headroom-dominated
    GAIA, three models                       slope -0.229   r2 0.680   headroom-dominated
    WebShop, three models                    slope +0.163   r2 0.674   opposite sign
    SWE-bench Verified, AHE's eight subsets  slope -0.064   r2 0.047   no relationship

Two things follow, and they are different in kind.

**The design rule is confirmed on real numbers.** The pooled fit -- the way a
meta-analysis would naturally be run, and the only form available to a reader comparing
papers -- explains a quarter of the variance and cannot decide anything. Split to
within-benchmark model sweeps, four of five explain the large majority of it. The
information is destroyed by pooling, exactly as the earlier note predicted from
HarnessX's table alone, and now demonstrated on a wider sample.

**But "headroom dominates" is not universal, and the exceptions are informative.** AHE's
per-repository fit explains almost nothing, and its mean gain is *negative* while four of
five HarnessX benchmarks show a large positive one. AHE's variance is driven by which
repository each row is, not by how much room was left. So the headroom reading is a
property of a family of results rather than of the field.

## What this does and does not establish

It establishes that **for one system's benchmark sweeps, the gain is close to the room
available**, which is the completion signature, and that a pooled analysis would have
missed it. It does not establish that the field's gains are completion in general:
WebShop runs the other way, AHE does not fit at all, and the sample is three systems from
one year.

The temporal prediction is not tested. `YEARS_PRESENT` is a single year, so the corpus
cannot speak to it and this module does not pretend otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.measure.headroom import Observation, Signature, fit
from rise.probe.published_pairs import ALL, YEARS_PRESENT, Pair


def as_observations(pairs: tuple[Pair, ...] | list[Pair]) -> list[Observation]:
    return [Observation(system=p.system, suite=p.suite, model=p.model,
                        baseline=p.baseline, evolved=p.evolved, source=p.source)
            for p in pairs]


@dataclass
class Step0:
    pooled: Signature | None = None
    within_benchmark: list[tuple[str, Signature]] = field(default_factory=list)
    within_system: list[tuple[str, Signature]] = field(default_factory=list)
    years: tuple[int, ...] = ()
    caveats: list[str] = field(default_factory=list)

    @property
    def n_supporting_headroom(self) -> int:
        return sum(1 for _, s in self.within_benchmark if s.headroom_is_sufficient)

    @property
    def n_opposite_sign(self) -> int:
        return sum(1 for _, s in self.within_benchmark if s.slope > 0)

    @property
    def pooling_hides_the_signal(self) -> bool:
        """Whether the within-benchmark evidence is stronger than the pooled evidence.

        The claim the design rule makes, stated as a comparison rather than a threshold:
        if the pooled fit decides nothing while the split fits decide most of it, pooling
        is what obscured the relationship.
        """
        if self.pooled is None or not self.within_benchmark:
            return False
        if self.pooled.headroom_is_sufficient:
            return False  # nothing was hidden; pooling was enough
        return self.n_supporting_headroom >= 2

    def as_dict(self) -> dict:
        return {
            "years": list(self.years),
            "pooled": self.pooled.as_dict() if self.pooled else None,
            "n_within_benchmark": len(self.within_benchmark),
            "n_supporting_headroom": self.n_supporting_headroom,
            "n_opposite_sign": self.n_opposite_sign,
            "pooling_hides_the_signal": self.pooling_hides_the_signal,
            "within_benchmark": [{"benchmark": b, **s.as_dict()}
                                 for b, s in self.within_benchmark],
            "within_system": [{"system": k, **s.as_dict()}
                              for k, s in self.within_system],
            "caveats": self.caveats,
        }


def run(pairs: tuple[Pair, ...] = ALL) -> Step0:
    """Fit pooled, within benchmark, and within system."""
    result = Step0(years=YEARS_PRESENT)
    obs = as_observations(pairs)
    result.pooled = fit(obs)

    by_benchmark: dict[str, list[Observation]] = {}
    for o in obs:
        by_benchmark.setdefault(o.suite, []).append(o)
    for bench, group in sorted(by_benchmark.items()):
        # Only grids with more than two points can carry a slope. A one-point group is
        # not a benchmark sweep -- AHE's per-repository rows are subsets of one benchmark,
        # and listing each as its own "benchmark" would turn a 4-of-5 result into 4-of-14
        # and bury the finding under groups that cannot carry a slope at all.
        if len(group) < 3:
            continue
        result.within_benchmark.append((bench, fit(group)))

    by_system: dict[str, list[Observation]] = {}
    for o in obs:
        by_system.setdefault(o.system, []).append(o)
    for system, group in sorted(by_system.items()):
        result.within_system.append((system, fit(group)))

    thin = sorted(b for b, g in by_benchmark.items() if len(g) < 3)
    if thin:
        result.caveats.append(
            f"{len(thin)} group(s) have fewer than three points and are excluded from the "
            f"within-benchmark fits: {thin}. They are subsets of benchmarks rather than "
            "benchmark sweeps, and a one-point group has no slope to report."
        )
    if len(result.years) < 3:
        result.caveats.append(
            f"the corpus spans {len(result.years)} year(s) ({list(result.years)}), so the "
            "temporal prediction -- that the room gets used up as the field proceeds -- "
            "cannot be tested here at all. Reporting a trend from it would be fitting a "
            "line through one date."
        )
    if result.n_opposite_sign:
        result.caveats.append(
            f"{result.n_opposite_sign} within-benchmark fit(s) have a positive slope, so "
            "'headroom explains the gain' is a property of a family of results and not of "
            "the field"
        )
    return result


def render(step0: Step0) -> str:
    lines = ["step 0 -- does headroom explain the gains, and does pooling hide it?", ""]
    if step0.pooled:
        p = step0.pooled
        lines.append(f"  pooled           slope {p.slope:+.3f}  r2 {p.r_squared:.3f}  "
                     f"n={p.n}  decidable={p.headroom_is_sufficient}")
    for bench, s in step0.within_benchmark:
        verdict = ("headroom" if s.headroom_is_sufficient
                   else "opposite" if s.slope > 0
                   else "weak" if s.n >= 3 else "too few points")
        lines.append(f"  {bench:24} slope {s.slope:+.3f}  r2 {s.r_squared:.3f}  "
                     f"n={s.n}  {verdict}")
    lines.append("")
    lines.append(f"  supporting headroom      : {step0.n_supporting_headroom}"
                 f"/{len(step0.within_benchmark)}")
    lines.append(f"  opposite sign            : {step0.n_opposite_sign}")
    lines.append(f"  pooling hides the signal : {step0.pooling_hides_the_signal}")
    for c in step0.caveats:
        lines.append(f"  caveat: {c}")
    return "\n".join(lines)
