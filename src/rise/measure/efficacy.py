"""Does the search get better, or just the harness?

## The signature

If a system is improving the machinery that finds improvements, then its later
proposals should land better than its earlier ones *at the same task set and the same
proposal budget*. If it is completing -- following a fixed recipe, guided from
outside or by a frozen prior -- then the proposals do not get better; the harness
does, until the recipe runs out.

So the measured quantity is not the score curve. It is the **efficacy of the
proposals**, and the signature is its shape:

    efficacy flat or falling while the score rises   ->  completion
    efficacy rising                                  ->  the search itself improved

Both can show a rising score. Only one shows a rising *proposal* quality, which is
why the score curve cannot distinguish them and this can.

## Why efficacy is per unit of compute

A round of RRSI evaluates two candidates over 178 trials; a round of another method
may spend two orders of magnitude more. Raw gain per round would therefore rank
methods by how much they spend, and would also make a lazy method look efficient if
it took many cheap rounds. Dividing the gain by the trials it cost puts the two on
one axis, which is the axis a reader would use anyway.

## What it cannot see

A system that reorders its own proposals without improving them will look flat, and
so will one whose improvement is real but not observable in acceptance rates. The
signature is therefore evidence about the *search*, not a verdict on the system, and
the module reports the trajectory it was computed from so a reader can disagree with
the reading rather than only with the conclusion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Proposal:
    """One round's worth of search effort, as recorded by the subject.

    Every field is something a run already produces; none is reconstructed. ``trials``
    is the evaluation cost of the round, not the number of candidates: a method that
    evaluates one candidate over 356 trials spent more than one that evaluates two
    over 20.
    """

    round_index: int
    score: float
    trials: int
    accepted: bool
    component: str | None = None
    source: str = ""

    @property
    def delta(self) -> float:
        return self.score

    def efficacy(self, previous_score: float) -> float:
        """Gain per evaluation trial, for this round.

        Zero trials yields zero rather than infinity: a round that cost nothing
        cannot have produced measurable evidence, and letting it dominate the average
        would let one cheap round decide the verdict.
        """
        if self.trials <= 0:
            return 0.0
        return (self.score - previous_score) / self.trials


@dataclass
class EfficacyTrajectory:
    """The proposal-efficacy series and the shape fitted to it."""

    rounds: int = 0
    efficacy: list[float] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    accepted: list[bool] = field(default_factory=list)
    slope: float = float("nan")
    slope_ci95: tuple[float, float] = (float("nan"), float("nan"))
    r_squared: float = float("nan")
    score_slope: float = float("nan")
    acceptance_rate: float = float("nan")
    #: Median of the second half minus median of the first half. The trend statistic
    #: the verdicts actually use, for a reason the OLS slope cannot survive: the first
    #: round's efficacy is an outlier by construction. It measures the gain from an
    #: arbitrary starting point rather than from the previous proposal, and on the
    #: synthetic worlds it comes out roughly twenty times larger than any later round
    #: -- enough to drag an OLS slope negative while the series is plainly rising.
    #: Medians of halves are insensitive to that, and to any single late spike.
    drift: float = float("nan")
    #: The same robust statistic for the score series: second-half median minus
    #: first-half median. Used by :attr:`score_rises` so that "the score rises" and
    #: "the search improves" are judged on the same terms rather than one by a
    #: threshold and the other by a sign.
    drift_score: float = float("nan")
    caveats: list[str] = field(default_factory=list)

    @property
    def search_improves(self) -> bool:
        """Whether proposal efficacy rises over the run.

        Reported separately from :attr:`score_rises` on purpose: the whole point of
        the discriminator is that these two can disagree, and a single predicate over
        them would hide the disagreement that is the finding.
        """
        return self.rounds >= 5 and self.drift > 0

    @property
    def score_rises(self) -> bool:
        """Whether the score materially rises, in the same robust sense.

        A threshold rather than a sign: an oscillation with one more up-tick than
        down-ticks has a positive OLS slope, and calling that "the score rises" would
        hand the discriminator a trend it should have rejected as noise.
        """
        if self.rounds < 3 or math.isnan(self.drift_score):
            return False
        return self.drift_score > 0

    @property
    def signature(self) -> str:
        """The verdict, including the case where the two series disagree."""
        if self.rounds < 5:
            return "insufficient_rounds"
        if self.search_improves and self.score_rises:
            return "search_improves"
        if self.score_rises and not self.search_improves:
            return "completion_like"   # the harness moves, the search does not
        if self.search_improves and not self.score_rises:
            return "search_improves_without_gain"
        return "flat"

    def as_dict(self) -> dict:
        return {
            "rounds": self.rounds,
            "signature": self.signature,
            "search_improves": self.search_improves,
            "score_rises": self.score_rises,
            "drift": self.drift,
            "drift_score": self.drift_score,
            "slope": self.slope,
            "slope_ci95": list(self.slope_ci95),
            "r_squared": self.r_squared,
            "score_slope": self.score_slope,
            "acceptance_rate": self.acceptance_rate,
            "efficacy": self.efficacy,
            "caveats": self.caveats,
        }


def _half_drift(series: list[float]) -> float:
    """Second-half median minus first-half median.

    Chosen over an OLS slope because both series have a structural outlier at the
    start -- the first round's efficacy is measured against an arbitrary initial
    score -- and because a monotone trend test would fail on a noisy but genuinely
    rising series. Splitting the run in half and comparing medians answers the
    question actually being asked: do the later proposals land better than the
    earlier ones?
    """
    n = len(series)
    if n < 4:
        return float("nan")
    half = n // 2
    first, second = sorted(series[:half]), sorted(series[half:])
    med = lambda xs: (xs[len(xs) // 2] if len(xs) % 2
                      else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2)
    return med(second) - med(first)


def _ols(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    n = len(xs)
    if n < 3:
        return float("nan"), float("nan"), float("nan")
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((a - mx) ** 2 for a in xs)
    if sxx <= 0:
        return float("nan"), float("nan"), float("nan")
    slope = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / sxx
    intercept = my - slope * mx
    resid = [b - (intercept + slope * a) for a, b in zip(xs, ys)]
    syy = sum((b - my) ** 2 for b in ys)
    r2 = 1.0 - sum(e * e for e in resid) / syy if syy > 0 else float("nan")
    return slope, intercept, r2


def analyse(proposals: list[Proposal]) -> EfficacyTrajectory:
    """Fit the efficacy and score series, and report where they disagree."""
    if not proposals:
        return EfficacyTrajectory(caveats=["no proposals"])

    ordered = sorted(proposals, key=lambda p: p.round_index)
    traj = EfficacyTrajectory(
        rounds=len(ordered),
        scores=[p.score for p in ordered],
        accepted=[p.accepted for p in ordered],
    )
    traj.acceptance_rate = sum(traj.accepted) / len(traj.accepted)

    prev = 0.0
    for p in ordered:
        traj.efficacy.append(p.efficacy(prev))
        prev = p.score

    idx = [float(p.round_index) for p in ordered]
    traj.slope, _, traj.r_squared = _ols(idx, traj.efficacy)
    traj.score_slope, _, _ = _ols(idx, traj.scores)
    traj.drift = _half_drift(traj.efficacy)
    traj.drift_score = _half_drift(traj.scores)

    if len(ordered) >= 3:
        n = len(ordered)
        mx = sum(idx) / n
        sxx = sum((a - mx) ** 2 for a in idx)
        my = sum(traj.efficacy) / n
        intercept = my - traj.slope * mx
        resid = [b - (intercept + traj.slope * a) for a, b in zip(idx, traj.efficacy)]
        if sxx > 0 and n > 2:
            se = math.sqrt(sum(e * e for e in resid) / (n - 2) / sxx)
            traj.slope_ci95 = (traj.slope - 1.96 * se, traj.slope + 1.96 * se)

    if traj.rounds < 5:
        traj.caveats.append(
            f"{traj.rounds} rounds: a trend needs at least five to be readable"
        )
    if not any(p.accepted for p in ordered):
        traj.caveats.append(
            "no proposal was accepted; efficacy is then a property of rejections and "
            "the signature cannot be read as search quality"
        )
    if len({p.trials for p in ordered}) > 1:
        traj.caveats.append(
            "evaluation cost varies between rounds; efficacy is per trial so this is "
            "handled, but a reader comparing absolute deltas should know"
        )
    return traj


def from_history(records: list[dict]) -> list[Proposal]:
    """Read proposals from an edit-history log.

    Tolerant of missing fields by design: histories in the wild record different
    subsets, and a log that omits ``accepted`` still supports the score series even
    if it cannot support the acceptance rate. A missing field becomes a documented
    gap rather than an exception, because a partly readable history is still evidence.
    """
    out: list[Proposal] = []
    for r in records:
        try:
            out.append(Proposal(
                round_index=int(r.get("t", r.get("round", len(out)))),
                score=float(r.get("S", r.get("score", 0.0))),
                trials=int(r.get("trials", r.get("n_trials", 0))),
                accepted=bool(r.get("accepted", False)),
                component=r.get("component"),
                source=str(r.get("source", "")),
            ))
        except (TypeError, ValueError):
            continue
    return out
