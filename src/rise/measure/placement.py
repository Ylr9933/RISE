"""Where the recorded field sits, and what it would cost to place the rest.

## What this produces

One table, and it is the field-level version of the ladder: for each system, the
cheapest rung that yields a verdict, and for the ones that yield none, the evidence that
would place them. Two numbers come out of it that no single system's paper can produce:

    how much of the field is *settled* by reading its code
    what the rest would cost to settle

## Why the cost column is the useful half

A claim that a system might be self-improving can be answered in three ways, and they
differ by orders of magnitude: read a file, fit a regression to numbers the paper
already printed, or run the method twice. Reporting the cost next to the verdict turns
"we cannot know" into "we would need two runs", which is a plan. It also makes visible
where the field's evidence actually stops, which is uniformly at the first rung.

## The placement is not a grade

A system refuted at rung one is not a bad system -- RRSI improves every held-out split
it reports, which is a real result. What rung one says is that the result cannot be
self-improvement, and the same table shows that no system in the sample can, which is a
statement about what the field has built rather than about any one author.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.measure.discriminators import KNOWN_SURFACES
from rise.measure.generator import PROFILES, by_name as profile_of
from rise.measure.ladder import Outcome, Rung, evaluate


@dataclass
class Placement:
    """One system's position, and what it would take to move it."""

    name: str
    verdict: str
    stopped_at: str | None
    cost: str
    settles: str
    would_need: str = ""


#: What each rung costs and what a verdict there settles. Named here so the table's cost
#: column is derived rather than typed per row, which is how a table drifts.
RUNG_COST = {
    Rung.REACHABILITY: ("read the code", "settles the case outright"),
    Rung.HEADROOM: ("fit the paper's own numbers",
                    "makes completion sufficient for this sample"),
    Rung.COMPOUNDING: ("two runs of the method",
                       "settles the case outright if nothing carries over"),
    Rung.EFFICACY: ("one run plus its proposal history",
                    "separates an improving search from a fixed recipe"),
}


def place(name: str) -> Placement:
    """Run the ladder for one recorded system and describe what stopped it."""
    verdict = evaluate(surface=_surface_for(name))
    if verdict.stopped_at is not None:
        cost, settles = RUNG_COST[verdict.stopped_at]
    else:
        cost, settles = "none incurred", "nothing"
    need = ""
    if verdict.outcome is Outcome.UNREADABLE:
        need = _cheapest_missing(name)
    return Placement(
        name=name,
        verdict=verdict.outcome.value,
        stopped_at=verdict.stopped_at.value if verdict.stopped_at else None,
        cost=cost,
        settles=settles,
        would_need=need,
    )


def _surface_for(name: str):
    for s in KNOWN_SURFACES:
        if s.name == name:
            return s
    return None


def _cheapest_missing(name: str) -> str:
    """The next piece of evidence that would move this system, in the ladder's order."""
    try:
        profile = profile_of(name)
    except KeyError:
        return "a recorded generator profile"
    if not profile.can_change_form:
        return (
            "nothing -- structure already excludes it, and the ladder should have "
            "refuted it; a system reaching here while unwritable is a bookkeeping error"
        )
    return (
        "the headroom fit within one suite (its own published numbers may suffice), "
        "then two runs for compounding, then a proposal history for efficacy"
    )


@dataclass
class Census:
    placements: list[Placement] = field(default_factory=list)

    @property
    def settled_without_experiment(self) -> list[str]:
        return [p.name for p in self.placements if p.cost == "read the code"]

    @property
    def needing_runs(self) -> list[str]:
        return [p.name for p in self.placements if p.would_need]

    def as_table(self) -> str:
        width = max(len(p.name) for p in self.placements) + 2
        lines = [f"{'system':<{width}}{'verdict':<24}{'stopped at':<14}cost",
                 "-" * (width + 62)]
        for p in self.placements:
            lines.append(f"{p.name:<{width}}{p.verdict:<24}"
                         f"{(p.stopped_at or '-'):<14}{p.cost}")
        return "\n".join(lines)

    def as_dict(self) -> dict:
        return {
            "systems": len(self.placements),
            "settled_by_reading": self.settled_without_experiment,
            "needing_runs": self.needing_runs,
            "placements": [p.__dict__ for p in self.placements],
        }


def census() -> Census:
    """Place every system that has both a surface and a generator profile recorded."""
    profiled = {p.name for p in PROFILES}
    names = [s.name for s in KNOWN_SURFACES if s.name in profiled]
    return Census(placements=[place(n) for n in names])
