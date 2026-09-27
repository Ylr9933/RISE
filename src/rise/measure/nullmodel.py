"""What a fit is worth at small n, and why this module had to be written.

## The error it exists to prevent

A three-point fit of gain against baseline came out at r-squared 0.993, and that number
was reported as evidence: headroom dominates, pooling hides the signal, the design rule is
confirmed. A permutation test says otherwise.

    observed r-squared 0.993
    median r-squared under random pairing of the same three values  0.324
    90th percentile under random pairing                           0.993
    p(r-squared >= observed)                                       0.165

With three points, most of the r-squared range is reachable by shuffling the labels. The
fit was not evidence of anything, and the two conclusions drawn from it -- that headroom
explains the gains, and that pooling is what hides it -- do not survive.

## Why the error was easy to make, and will be again

Three things lined up to make it look real. The fit was *inside* a benchmark, which is
the form the design rule recommends, so it looked like the rule working. The slope came
out near -1, which is the theoretically predicted value, so it looked like the mechanism.
And a second benchmark (tau3-Bench, r-squared 0.989) agreed, which looked like replication
-- from two samples that share the same small-n inflation.

Neither the slope nor the agreement is evidence when the sampling distribution is wide
enough to produce both. The check is cheap and it should be automatic, so it is: every
fit now reports the small-sample null it is being compared against, and callers are
expected to consult it rather than the r-squared alone.

## The null, and how it is computed

Randomly permute the gains against the baselines and recompute r-squared, many times. The
resulting distribution is what this sample size produces from nothing, and it depends only
on the values present -- so it is worth reporting per fit rather than as a rule of thumb.
At n=3 the median is around 0.3 and the 90th percentile reaches 0.99; at n=6 the median
falls below 0.15. Reporting the percentile rather than a fixed threshold is deliberate: the
threshold that would be right at n=3 is far too lax at n=20.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from rise.measure.headroom import Observation, Signature


@dataclass
class NullModel:
    """What r-squared looks like under random pairing, at this sample size and shape."""

    n: int
    draws: int
    observed_r_squared: float = float("nan")
    median: float = float("nan")
    p90: float = float("nan")
    p95: float = float("nan")
    p_value: float = float("nan")
    caveat: str = ""

    @property
    def r_squared_is_meaningful(self) -> bool:
        """Whether the observed fit beats what shuffling produces.

        A five-percent threshold, one-sided. Deliberately conservative at small n: with
        three points almost any r-squared can be produced, so the test will usually fail
        and that is the correct behaviour -- a small-sample fit should fail a significance
        test rather than pass on the strength of the slope's sign.
        """
        if self.n < 3 or self.draws < 1000:
            return False
        return self.p_value < 0.05

    def as_dict(self) -> dict:
        return {
            "n": self.n,
            "draws": self.draws,
            "observed_r_squared": self.observed_r_squared,
            "null_median": self.median,
            "null_p90": self.p90,
            "null_p95": self.p95,
            "p_value": self.p_value,
            "r_squared_is_meaningful": self.r_squared_is_meaningful,
            "caveat": self.caveat,
        }


def _r_squared(baselines: list[float], gains: list[float]) -> float | None:
    n = len(baselines)
    if n < 3:
        return None
    mb, mg = sum(baselines) / n, sum(gains) / n
    sbb = sum((a - mb) ** 2 for a in baselines)
    sgg = sum((b - mg) ** 2 for b in gains)
    if sbb <= 0 or sgg <= 0:
        return None
    r = sum((a - mb) * (b - mg) for a, b in zip(baselines, gains))
    return (r / (sbb * sgg) ** 0.5) ** 2


def small_sample_null(observations: list[Observation], *, draws: int = 20000,
                      seed: int = 20260927) -> NullModel:
    """Permutation null for the r-squared of this fit.

    Seeded so a reported p-value is reproducible: an unseeded permutation test is a
    number that changes between runs, which is exactly the kind of thing a reader cannot
    check.
    """
    n = len(observations)
    model = NullModel(n=n, draws=draws)
    if n < 3:
        model.caveat = f"n={n}: no fit to test"
        return model

    baselines = [o.baseline for o in observations]
    gains = [o.delta for o in observations]
    observed = _r_squared(baselines, gains)
    if observed is None:
        model.caveat = "one of the two series is constant; r-squared is undefined"
        return model
    model.observed_r_squared = observed

    rng = random.Random(seed)
    null: list[float] = []
    for _ in range(draws):
        shuffled = gains[:]
        rng.shuffle(shuffled)
        value = _r_squared(baselines, shuffled)
        if value is not None:
            null.append(value)
    if not null:
        model.caveat = "no permutation produced a defined r-squared"
        return model

    null.sort()
    model.median = null[len(null) // 2]
    model.p90 = null[int(len(null) * 0.90)]
    model.p95 = null[int(len(null) * 0.95)]
    model.p_value = sum(1 for v in null if v >= observed) / len(null)

    if not model.r_squared_is_meaningful:
        model.caveat = (
            f"r-squared {observed:.3f} is not distinguishable from what shuffling these "
            f"{n} values produces (median {model.median:.3f}, p={model.p_value:.3f}). The "
            "slope may still be reported as an observation; it is not evidence."
        )
    return model


@dataclass
class TestedSignature:
    """A fit together with the null it has to beat."""

    label: str
    signature: Signature
    null: NullModel

    @property
    def qualifies(self) -> bool:
        """Both the fit's own criterion and the permutation test.

        Requiring both is what stops a large r-squared at small n from counting: the
        headroom criterion alone accepted the three-point fit that this module exists
        because of.
        """
        return self.signature.headroom_is_sufficient and self.null.r_squared_is_meaningful

    def as_dict(self) -> dict:
        return {
            "label": self.label,
            "signature": self.signature.as_dict(),
            "null": self.null.as_dict(),
            "qualifies": self.qualifies,
        }


def fit_and_test(label: str, observations: list[Observation], *,
                 draws: int = 20000) -> TestedSignature:
    """Fit and test in one call, which is the form callers should use.

    Kept as the single entry point so it is not possible to obtain a signature without
    also obtaining the null it must be read against.

    Named ``fit_and_test`` and not ``test``: a bare ``test`` in an importable module is
    collected by pytest as a test function, and it failed collection with a request for
    fixtures -- which is a real collision rather than a naming preference, and cost a run
    to notice.
    """
    from rise.measure.headroom import fit
    return TestedSignature(label=label, signature=fit(observations),
                           null=small_sample_null(observations, draws=draws))
