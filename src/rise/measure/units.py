"""Whether the corpus's baselines are comparable, and the claim that died for want of it.

## What went wrong

`band.WORKABLE_BAND` is in per cent and every band comparison assumed the corpus's
`baseline` column is too. It is not. The column mixes scales and records no unit:

    559 primary seed->evolved rows
      377  a percentage, as the band analysis assumed
       80  a 0-1 fraction, so 0.51 means 51 per cent and not 0.51
       95  undeclared -- the metric string does not say
        7  not a rate at all: microseconds of runtime, tokens per trial, reward = 1500/runtime

The fraction rows were therefore read as scoring under one per cent and filed *outside*
the workable band, when 57 of them were inside it. PAST-Bench is the clean example: its
metric is recorded as "task score (0-1, higher is better)", so its published Memory,
Procedural, Information Gathering and Update baselines are 51, 44, 59 and 53 per cent --
squarely in the band and squarely in the tier the analysis called near-chance.

## Why the obvious repair does not work

Rescaling by parsing the metric string fails in both directions, and one example shows
why: the string `nine-benchmark average score (0-100)` contains `0-1` as a substring, so
a substring rule rescales a 74.1 per cent baseline to 7410. Meanwhile `answer F1` and
`overall F1 (higher is better)` are fractions on some rows and percentages on others, and
nothing in the row distinguishes them. A repaired corpus cannot be derived from free text;
the unit has to be recorded per row, by a person reading each source.

## What this costs the project

The band finding was load-bearing. It reported that gains concentrate where the baseline
is 10-70 per cent (mean +14.22 inside against +5.78 outside, binary indicator r-squared
0.107 against a linear fit's 0.000) and it was the *evidence* for the calibration
precondition in `probe.calibration`. **That comparison is withdrawn.** Re-running it with
the text-derived rescaling gives an out-of-band mean of +44.44 points, which is not
credible, and the two failures together mean neither the original nor the correction can
be quoted.

What survives is the reasoning that did not depend on the number: a task the harness
cannot do at all offers no surface for a harness change to act on, and this project's
earlier line failed by evaluating on exactly such tasks. That argument is sound on its own
and PAST-Bench's own design embodies it. What does *not* survive is the quantitative claim
that the boundary is at 10 and 70 per cent, or that a binary indicator beats a line.

So the calibration precondition stays -- a task set still has to be measured before it is
used -- while the specific band it names is now a placeholder pending the audit rather than
a fitted result. `calibration.Calibration.band` remains the right place to change it.

## The guard

`unresolved(rows)` reports how many rows have no declared unit, and `band.measure` refuses
to run while any remain, because a band comparison over mixed units is not a weaker result
than a correct one -- it is a result about the recording convention reported as a result
about harnesses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Unit(str, Enum):
    """What a row's `baseline` and `evolved` are measured in."""

    PERCENT = "percent"
    FRACTION = "fraction"
    OTHER = "other"
    """Not a rate at all -- runtime, tokens, an unbounded reward. Cannot enter a band
    comparison and cannot be rescaled into one."""

    UNDECLARED = "undeclared"
    """The row does not say. The state the corpus is currently in for most rows, and the
    reason the band finding is withdrawn."""


#: The unit each row carries. Almost empty: the corpus records the metric as free text and
#: the audit that would fill this has not been done, so a row absent from here is
#: `UNDECLARED` rather than assumed to be a percentage.
#:
#: What is here is the subset decidable by reading the metric alone, and it is all `OTHER`:
#: a row measured in microseconds of runtime, in tokens per trial, in an unbounded reward,
#: or as an MSE ratio is not a rate and cannot be rescaled into one at any exchange rate.
#: Declaring those is worth doing even though the rest stay unknown, because it separates
#: "we have not read this yet" from "this can never enter the comparison".
_K = "arXiv:2605.27276 SIA Table 3, row AlphaEvolve TriMul (reward)"
_D = "arXiv:2605.27276 SIA Table 3, row Denoising (mse norm)"
DECLARED: dict[str, Unit] = {
    f"{_K}|AlphaEvolve TriMul (CUDA kernel, H100)|reward = 1500/runtime (higher = faster)":
        Unit.OTHER,
    f"{_K}|AlphaEvolve TriMul|reward = 1500/runtime": Unit.OTHER,
    f"{_D}|MAGIC scRNA-seq denoising (pancreas, Baron et al. 2016)|mse_norm (higher = better)":
        Unit.OTHER,
    f"{_D}|MAGIC scRNA-seq denoising|mse_norm (higher = better)": Unit.OTHER,
    "arXiv:2605.24539 DemoEvolve Figure 3|Liar's Dice, held-out paired reward|"
    "paired reward (Figure 3)": Unit.OTHER,
}


@dataclass
class Audit:
    """How much of a row set can enter a band comparison."""

    usable: int = 0
    excluded: dict[str, int] = field(default_factory=dict)
    unresolved: int = 0
    other: int = 0

    @property
    def total(self) -> int:
        return self.usable + self.unresolved + self.other

    @property
    def comparable(self) -> bool:
        """Whether every row's unit is known.

        All-or-nothing on purpose. A band comparison that silently drops the rows it cannot
        read reports on the rows that happened to be recorded in the analyst's own
        convention, which is a selection effect produced by the corpus rather than found
        in it.
        """
        return self.unresolved == 0 and self.other == 0

    def as_dict(self) -> dict:
        return {"total": self.total, "usable": self.usable,
                "unresolved": self.unresolved, "other": self.other,
                "comparable": self.comparable}

    def why_not(self) -> str:
        if self.comparable:
            return "every row declares a unit"
        parts = []
        if self.unresolved:
            parts.append(f"{self.unresolved} rows do not declare a unit")
        if self.other:
            parts.append(f"{self.other} rows are not rates at all")
        return (", and ".join(parts) + ". A band comparison over mixed units reports the "
                "corpus's recording convention as a finding about harnesses, so it is "
                "refused rather than caveated")


def unit_of(row: dict) -> Unit:
    """The row's declared unit, or `UNDECLARED`.

    Deliberately does not read the metric string. Parsing it was tried and fails in both
    directions -- `(0-100)` contains `0-1`, and `F1` is a fraction on one row and a
    percentage on the next -- so a text-derived answer would be a guess wearing a field's
    name. The audit is a person reading each source, and until it happens the honest answer
    is that the unit is unknown.
    """
    key = f"{row.get('source', '')}|{row.get('benchmark', '')}|{row.get('metric', '')}"
    return DECLARED.get(key, Unit.UNDECLARED)


def audit(rows: list[dict]) -> Audit:
    """How many rows could enter a band comparison, and why the rest could not."""
    result = Audit()
    for row in rows:
        unit = unit_of(row)
        if unit is Unit.PERCENT:
            result.usable += 1
        elif unit is Unit.FRACTION:
            result.usable += 1
        elif unit is Unit.OTHER:
            result.other += 1
        else:
            result.unresolved += 1
    result.excluded = {"undeclared": result.unresolved, "other": result.other}
    return result


def to_percent(value: float, unit: Unit) -> float:
    """Rescale a declared value into per cent.

    Raises on anything undeclared or non-rate, because the alternative is a number that
    looks like a percentage and is not one -- which is the error this module exists to
    record.
    """
    if unit is Unit.PERCENT:
        return value
    if unit is Unit.FRACTION:
        return value * 100.0
    raise ValueError(
        f"{unit.value}: this cannot be expressed as a percentage, and inventing one is how "
        "the band comparison came to be wrong"
    )


def render(result: Audit) -> str:
    lines = [
        f"unit audit: {'comparable' if result.comparable else 'NOT COMPARABLE'}",
        f"  rows {result.total}: {result.usable} usable, "
        f"{result.unresolved} undeclared, {result.other} not rates",
    ]
    lines.append(f"  {result.why_not()}")
    return "\n".join(lines)
