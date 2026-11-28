"""Acceptance rules for a memory self-update attempt.

This module is the constructive half of the RSIMem contribution: instead of
treating "accept the update" as a fixed constant (as every method surveyed does),
it makes the decision a first-class, replaceable rule.

The survey result that motivates the shape of these rules (see
``docs/archive/legacy/paper_positioning.md`` section 5.7) is that no surveyed method calibrates
its gate from history:

* AdaMem and MemQ have **no gate** at all;
* MemPro's gate is prompt text with no number;
* EvolveMem uses a **fixed** ``delta > 0.003``;
* MemEvolve uses a threshold-free paired comparison plus a fixed-criteria
  validity smoke test;
* Recuris uses a fixed bootstrap with ``reg_cap``.

Two rules here are ours:

``M1NoHeadroom``
    Abstain when the baseline already saturates the metric.  This is
    mathematically necessary rather than statistical: nothing can improve on a
    perfect score, so accepting is a pure downside bet.

``M2CalibratedLCB``
    Set the bar from the *evidence for improvement*, estimated on other updates
    sharing the same failure signature: accept when the lower confidence bound
    of the expected delta stays above zero.

``M2CalibratedLCB`` deliberately gates on the **lower confidence bound**, not on
the raw variance.  Gating on variance alone was measured to be harmful: in the
frozen 26-family set the ``skill`` signature has the largest spread (sd 0.118,
3.9x the ``memory`` signature's 0.031) *and* the largest mean (+0.0463), so
"raise the bar wherever the variance is high" would reject the one group that
actually pays.  That is the same structural error as the declared-surface gate
that cost -0.0171.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Mapping, Protocol, runtime_checkable

#: A score at or above this counts as saturated for ``M1NoHeadroom``.  Scores are
#: means over graded episodes, so 1.0 is the ceiling on the PAST-Bench metrics.
SATURATION_CEILING = 1.0

#: Two-sided 95% normal quantile, the default ``k`` for ``M2CalibratedLCB``.
DEFAULT_K = 1.96


@dataclass(frozen=True, slots=True)
class UpdateEvidence:
    """What a rule may look at when deciding on one update attempt.

    ``history`` holds the observed deltas of *other* updates sharing this
    signature, and never the delta of the update being decided.  Callers must
    enforce that exclusion: including the current sample would let the rule read
    the outcome it is trying to predict.
    """

    signature: str
    baseline_score: float
    history: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.signature, str) or not self.signature:
            raise ValueError("update evidence requires a non-empty signature")
        if not math.isfinite(self.baseline_score):
            raise ValueError("update evidence requires a finite baseline score")
        if any(not math.isfinite(value) for value in self.history):
            raise ValueError("update evidence history must be finite")


@dataclass(frozen=True, slots=True)
class AcceptanceDecision:
    """The verdict, with the arithmetic that produced it."""

    accepted: bool
    rule: str
    reason_code: str
    detail: Mapping[str, float] = field(default_factory=dict)


@runtime_checkable
class AcceptanceRule(Protocol):
    """Decide whether a proposed memory update may be kept.

    ``uses_candidate_outcome`` marks whether the rule must *measure the candidate
    on the reporting set* before deciding.  This distinction is the whole point of
    the paper's gate analysis: a rule that measures the candidate on the same set
    it later reports on is selecting on the evaluation set, so its apparent gain
    is not deployable.  EvolveMem's ``acceptance_threshold`` is exactly such a
    rule, and the offline replay quantifies what that peeking is worth.
    """

    name: str
    uses_candidate_outcome: bool

    def decide(self, evidence: UpdateEvidence) -> AcceptanceDecision: ...


@dataclass(frozen=True, slots=True)
class NoGate:
    """Accept unconditionally -- the current behaviour of AdaMem and MemQ."""

    name: str = "no_gate"
    uses_candidate_outcome: bool = False

    def decide(self, evidence: UpdateEvidence) -> AcceptanceDecision:
        return AcceptanceDecision(True, self.name, "accepted_without_gate")


@dataclass(frozen=True, slots=True)
class FixedThreshold:
    """Accept only a measured improvement above a fixed constant.

    This is EvolveMem's gate (``acceptance_threshold = 0.003``).  It needs the
    candidate's *measured* delta, which is legitimate because the method
    evaluates the candidate before deciding; the comparison is against a
    constant that never changes with history.

    ⚠️ Because the measurement happens on the reporting set, a positive replay
    result for this rule is an **upper bound**, not a deployable gain.  The rule
    says so through ``uses_candidate_outcome``.
    """

    threshold: float
    name: str = "fixed_threshold"
    uses_candidate_outcome: bool = True

    def __post_init__(self) -> None:
        if not math.isfinite(self.threshold):
            raise ValueError("fixed threshold must be finite")

    def decide(self, evidence: UpdateEvidence) -> AcceptanceDecision:
        # A fixed gate cannot see the candidate's delta from ``evidence`` alone;
        # ``detail`` carries it in when a replay supplies one.
        raise NotImplementedError(
            "FixedThreshold needs a measured delta; use decide_measured"
        )

    def decide_measured(self, *, measured_delta: float) -> AcceptanceDecision:
        accepted = measured_delta > self.threshold
        return AcceptanceDecision(
            accepted, self.name,
            "improved_above_threshold" if accepted else "reverted_below_threshold",
            {"measured_delta": measured_delta, "threshold": self.threshold},
        )


@dataclass(frozen=True, slots=True)
class M1NoHeadroom:
    """Abstain when the baseline cannot possibly improve."""

    ceiling: float = SATURATION_CEILING
    name: str = "m1_no_headroom"
    uses_candidate_outcome: bool = False

    def decide(self, evidence: UpdateEvidence) -> AcceptanceDecision:
        saturated = evidence.baseline_score >= self.ceiling
        return AcceptanceDecision(
            not saturated, self.name,
            "no_headroom_abstain" if saturated else "headroom_present",
            {"baseline_score": evidence.baseline_score, "ceiling": self.ceiling},
        )


@dataclass(frozen=True, slots=True)
class M2CalibratedLCB:
    """Gate on the lower confidence bound of the expected delta.

    ``min_samples`` guards against estimating a spread from too few updates.  If
    a signature has too little history the rule falls back to
    ``fallback_accepted`` and records ``reason_code="insufficient_history"``, so
    the behaviour is explicit rather than silently arbitrary.
    """

    k: float = DEFAULT_K
    min_samples: int = 3
    fallback_accepted: bool = True
    name: str = "m2_calibrated_lcb"
    uses_candidate_outcome: bool = False

    def __post_init__(self) -> None:
        if self.min_samples < 2:
            raise ValueError("M2 needs at least two historical samples to estimate a spread")

    def decide(self, evidence: UpdateEvidence) -> AcceptanceDecision:
        history = evidence.history
        n = len(history)
        if n < self.min_samples:
            return AcceptanceDecision(
                self.fallback_accepted, self.name, "insufficient_history",
                {"n": float(n), "min_samples": float(self.min_samples)},
            )
        mean = statistics.fmean(history)
        spread = statistics.stdev(history) if n > 1 else 0.0
        standard_error = spread / math.sqrt(n)
        lcb = mean - self.k * standard_error
        accepted = lcb > 0.0
        return AcceptanceDecision(
            accepted, self.name,
            "lcb_above_zero" if accepted else "lcb_below_zero",
            {
                "n": float(n), "mean": mean, "sd": spread,
                "standard_error": standard_error, "lcb": lcb, "k": self.k,
            },
        )


def reference_rules() -> tuple[AcceptanceRule, ...]:
    """The rule set the paper compares, in reporting order."""
    return (
        NoGate(),
        FixedThreshold(0.003),
        M1NoHeadroom(),
        M2CalibratedLCB(),
    )


__all__ = [
    "AcceptanceDecision", "AcceptanceRule", "DEFAULT_K", "FixedThreshold",
    "M1NoHeadroom", "M2CalibratedLCB", "NoGate", "SATURATION_CEILING",
    "UpdateEvidence", "reference_rules",
]
