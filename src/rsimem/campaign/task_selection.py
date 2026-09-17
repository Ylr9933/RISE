"""Turn measured pass rates into the four kinds of task a comparison needs.

A task where the bare agent already succeeds cannot show that memory helps; a task where
neither the bare agent nor a memory-enabled one succeeds cannot either.  What carries
information is the intersection -- hard for the baseline, fixed by the candidate -- and it is
rare enough that it has to be *found* rather than assumed.  Recuris' campaign does this by
measurement and states the rule in its split files; this module is the same rule as code,
because a classification that lives only in prose cannot be re-run when the baseline changes.

The four kinds, in the vocabulary the borrowed splits use:

``FIXABLE``
    the baseline rarely passes and the candidate usually does -- the evidence that this task
    can distinguish the two at all.
``IMPROVABLE``
    the baseline sometimes passes and the candidate usually does -- usable, noisier.  The
    borrowed rule's prose overlaps FIXABLE at one pass in eight; here the bands are disjoint
    because FIXABLE is tested first, so a task is never counted as both.
``ANCHOR``
    the baseline always passes.  Kept as a regression sentinel: a memory system that breaks
    one has made things worse, which a mean over improvable tasks alone would hide.
``WALL_SUSPECT``
    neither passes.  Excluded, because it contributes a constant to every arm -- the same
    reason `ArmSummary.always_failed` names such cases instead of averaging them in.

Everything here is a pure function of measured rates, so the classification can be tested
without running an episode and re-derived when the numbers change.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

FIXABLE = "fixable"
IMPROVABLE = "improvable"
ANCHOR = "anchor"
WALL_SUSPECT = "wall_suspect"
UNSORTED = "unsorted"

_ALL = (FIXABLE, IMPROVABLE, ANCHOR, WALL_SUSPECT, UNSORTED)


@dataclass(frozen=True, slots=True)
class TaskOutcome:
    """What one task did under one arm, across however many replicates it was given."""

    case_id: str
    runs: int
    passes: int

    def __post_init__(self) -> None:
        if self.runs < 0 or self.passes < 0 or self.passes > self.runs:
            raise ValueError("a task outcome needs 0 <= passes <= runs")

    @property
    def rate(self) -> float:
        """``None`` would be better for "never measured", but a rate of zero runs is not a
        rate; callers filter those out with :func:`pass_rates`."""

        return self.passes / self.runs if self.runs else 0.0


def pass_rates(rows: Iterable[Mapping[str, Any]]) -> dict[str, TaskOutcome]:
    """Aggregate result rows into per-case pass rates.

    Unmeasured episodes -- a harness failure, an unscorable one -- are **excluded** rather
    than counted as failures.  Counting them would make a broken apparatus look like a hard
    task, and the classification's whole job is to tell those apart.
    """

    totals: dict[str, list[int]] = {}
    for row in rows:
        if row.get("reward") is None:
            continue
        case_id = str(row.get("case_id", ""))
        if not case_id:
            continue
        bucket = totals.setdefault(case_id, [0, 0])
        bucket[0] += 1
        bucket[1] += 1 if row.get("reward") == 1.0 else 0
    return {
        case_id: TaskOutcome(case_id=case_id, runs=runs, passes=passes)
        for case_id, (runs, passes) in totals.items()
    }


def classify(
    baseline: Mapping[str, TaskOutcome],
    candidate: Mapping[str, TaskOutcome] | None = None,
    *,
    fixable_baseline_max: float = 0.125,
    fixable_candidate_min: float = 0.75,
    improvable_baseline_max: float = 0.25,
    wall_suspect_max: float = 0.25,
) -> dict[str, str]:
    """Sort each case into one of the four kinds.

    Without a candidate only the baseline is known, which is enough to identify anchors and
    to say which cases are *not* saturated -- the first thing a headroom check wants.
    """

    kinds: dict[str, str] = {}
    for case_id, outcome in baseline.items():
        if outcome.rate >= 1.0:
            kinds[case_id] = ANCHOR
            continue
        other = (candidate or {}).get(case_id)
        if other is None:
            # No candidate yet: "baseline does not always pass" is all that can be said.
            kinds[case_id] = UNSORTED
            continue
        if outcome.rate <= fixable_baseline_max and other.rate >= fixable_candidate_min:
            kinds[case_id] = FIXABLE
        elif outcome.rate <= improvable_baseline_max and other.rate >= fixable_candidate_min:
            kinds[case_id] = IMPROVABLE
        elif outcome.rate <= wall_suspect_max and other.rate <= wall_suspect_max:
            kinds[case_id] = WALL_SUSPECT
        else:
            kinds[case_id] = UNSORTED
    return kinds


def counts(kinds: Mapping[str, str]) -> dict[str, int]:
    """How many of each kind, including the empty ones -- a missing class is information."""

    return {kind: sum(1 for value in kinds.values() if value == kind) for kind in _ALL}


def headroom(kinds: Mapping[str, str]) -> tuple[str, ...]:
    """The cases that can distinguish a memory system from no memory system.

    Fixable first: those are the ones the candidate is known to repair.  Improvable ones are
    usable and noisier, so they are included but after.
    """

    return tuple(
        case_id
        for kind in (FIXABLE, IMPROVABLE)
        for case_id, value in kinds.items()
        if value == kind
    )


def pass_hat_k(passes: int, runs: int, k: int) -> float | None:
    """tau2's ``pass^k``: the chance that ``k`` trials of this task, drawn from the measured
    ones without replacement, all pass.

    ``C(passes, k) / C(runs, k)`` -- the unbiased estimator, not ``(passes/runs)**k``, which
    would be the answer only if trials were independent draws *with* replacement and would
    understate a task that has already been seen to pass.

    ``None`` when the task has fewer than ``k`` measured runs, because the quantity is then
    undefined rather than zero.  Returning zero would put an unmeasured task into the average
    as a failure -- the same error the classification refuses to make with harness failures.
    """

    if k < 1:
        raise ValueError("pass^k is defined for k >= 1")
    if runs < 0 or passes < 0 or passes > runs:
        raise ValueError("pass^k needs 0 <= passes <= runs")
    if runs < k:
        return None
    return math.comb(passes, k) / math.comb(runs, k)


def mean_pass_hat_k(outcomes: Mapping[str, TaskOutcome], k: int) -> float | None:
    """``pass^k`` averaged over the tasks that have enough runs to define it.

    ``None`` when no task does -- and the caller is expected to say how many tasks the mean
    covered, since a mean over three of sixteen tasks is a different claim from one over all
    sixteen.
    """

    values = [
        value
        for outcome in outcomes.values()
        if (value := pass_hat_k(outcome.passes, outcome.runs, k)) is not None
    ]
    return sum(values) / len(values) if values else None


def as_selection(
    *,
    train: Sequence[str],
    dev: Sequence[str],
    comment: str,
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """A selection file in the shape the borrowed ones use, so it can be passed back in.

    ``train`` and ``dev`` are the borrowed vocabulary -- the learning phase and the measured
    one -- and writing our own selection in their shape means a sweep does not care which of
    the two it was given.
    """

    if not train:
        raise ValueError("a selection needs at least one training task")
    if not dev:
        raise ValueError("a selection needs at least one measured task")
    overlap = sorted(set(train) & set(dev))
    if overlap:
        raise ValueError(f"a task cannot be both training and measured: {overlap[:3]}")
    payload: dict[str, Any] = {
        "train": list(train),
        "dev": list(dev),
        "test": [],
        "selection_rule": comment,
    }
    if provenance:
        payload["provenance"] = dict(provenance)
    return payload


__all__ = [
    "ANCHOR",
    "FIXABLE",
    "IMPROVABLE",
    "UNSORTED",
    "WALL_SUSPECT",
    "TaskOutcome",
    "as_selection",
    "classify",
    "counts",
    "headroom",
    "mean_pass_hat_k",
    "pass_hat_k",
    "pass_rates",
]
