"""How big the task pool has to be, and what it costs to calibrate one that size.

## The requirement, stated as a fraction

The split needs fifty placeable tasks: thirty held-out plus twenty held-in. So a pool of N
tasks holds only if fifty of them land in the placeable part of the band, and that fraction
falls fast with N:

    Terminal-Bench 2.1 alone        89 tasks    56% must be placeable
    + EvoAgentBench test           456          11%
    + AppWorld test                674         7.4%

`selection` established why 56 per cent is a demanding assumption rather than a formality:
the effective band is roughly 20 to 60 per cent, not the nominal 10 to 70, because a task
near an edge cannot be shown to be inside it at any affordable attempt count. A single
89-task benchmark has to have most of its tasks in a forty-point window; a thousand-task pool
has to have almost none outside it.

## The cost, which is the part that bites

Calibration rollouts are `pool x attempts per task`, and that product is not small:

    89 tasks x 20 attempts       1,780 rollouts
    674 tasks x 20 attempts     13,480 rollouts

The second is larger than the whole four-condition experiment, which is nine thousand. So
**calibrating a large pool is the dominant cost of the study**, and a plan that widens the
pool without noticing this has traded a sampling problem for a budget problem.

## Two stages, because the first one does not need to be precise

The first pass only has to find which tasks are *roughly* in the band; the second only has to
settle the ones near an edge. Precision matters where the decision is close and nowhere else,
so a first pass at four attempts can discard the tasks that are obviously far outside -- a
task at 0/4 or 4/4 is not near the band at any plausible rate -- and the second pass spends
its attempts on the remainder.

That is where the saving comes from, and it is why the second stage's size is a parameter
rather than an estimate: the fraction that survives the first pass is a property of the
benchmark, and it is measured rather than assumed.

## Why the sources are combined rather than substituted

A second source is not only extra tasks. The domains differ, and baseline spread across
domains is exactly the variation the headroom rung needs -- a single-difficulty pool cannot
estimate a slope however many tasks it has. The cost is that the harness faces heterogeneous
tasks and the setup is per-source, which is why the composition is a decision and not a
default.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: The split's requirement, matching `probe.instantiation`: held-out plus the minimum held-in.
REQUIRED_PLACEABLE = 50

#: Fraction of a pool that survives a cheap first pass. Measured, not assumed: the caller
#: supplies what it observed. The default is only used to illustrate the saving.
ILLUSTRATIVE_SURVIVAL = 0.45


def require_placeable(pool_size: int, *, required: int = REQUIRED_PLACEABLE) -> float:
    """The fraction of a pool that must be placeable for the split to be drawable."""
    if pool_size <= 0:
        raise ValueError("a pool of zero tasks cannot hold a split")
    return min(1.0, required / pool_size)


@dataclass(frozen=True)
class Source:
    """One benchmark contributing tasks to the pool."""

    name: str
    tasks: int
    #: Whether the payloads are redistributed. A source that ships only split ids costs
    #: setup time per benchmark, which is a real cost and not a footnote.
    ships_payloads: bool = True
    domains: int = 1
    note: str = ""


@dataclass(frozen=True)
class Pool:
    """A composition of sources, with what it implies."""

    sources: tuple[Source, ...]

    @property
    def tasks(self) -> int:
        return sum(s.tasks for s in self.sources)

    @property
    def domains(self) -> int:
        return sum(s.domains for s in self.sources)

    @property
    def required_fraction(self) -> float:
        return require_placeable(self.tasks)

    @property
    def needs_fetching(self) -> tuple[str, ...]:
        return tuple(s.name for s in self.sources if not s.ships_payloads)

    def problems(self) -> list[str]:
        """What would stop this composition holding a split. Empty means it can.

        Two checks, and both are arithmetic rather than preference. The domain count is
        deliberately *not* one of them: it is a proxy for whether baseline will vary, and a
        bad one -- TB2's own tasks span 15 to 75 per cent across a single suite, so a
        multi-domain pool is not required for a slope and a single-domain one is not
        disqualified by it. Baseline spread is measured in the calibration pass, and the
        readout says so rather than asserting it in advance.
        """
        problems: list[str] = []
        if self.tasks < REQUIRED_PLACEABLE:
            problems.append(
                f"{self.tasks} tasks cannot hold a split needing {REQUIRED_PLACEABLE}"
            )
        if self.required_fraction > 0.25:
            problems.append(
                f"{self.required_fraction:.0%} of the pool must be placeable, and the "
                "effective band is about forty points wide -- so this holds only if the "
                "benchmark's tasks cluster in it. A pool this shallow is the assumption the "
                "effective-band finding says not to make"
            )
        return problems

    def costs(self) -> list[str]:
        """What this composition costs, as distinct from what would stop it.

        Kept apart from `problems` because the two call for different responses: a problem
        means the split cannot be drawn, a cost means a decision about whether the setup is
        worth it. The recommendation would otherwise be inconsistent with its own assessment
        -- it did, before this split, when a per-source setup charge was filed as a blocker
        and the recommended pool was one that had one.
        """
        items: list[str] = []
        if self.needs_fetching:
            items.append(
                "setup is per-source: " + ", ".join(self.needs_fetching)
                + " ship split ids rather than payloads, so each underlying benchmark has to "
                  "be fetched and containerised separately"
            )
        if self.domains == 1:
            items.append(
                "one suite, so whether the baseline varies enough to estimate a slope is a "
                "property of that suite's task difficulties -- measured in the calibration "
                "pass rather than assumed here"
            )
        return items

    def assess(self) -> list[str]:
        """Everything worth saying, problems first. Kept for callers that want one list."""
        return self.problems() + self.costs()

    def calibration_rollouts(self, *, attempts: int) -> int:
        return self.tasks * attempts

    def staged_calibration_rollouts(self, *, first_attempts: int = 4,
                                    second_attempts: int = 24,
                                    survival: float = ILLUSTRATIVE_SURVIVAL) -> dict:
        """Rollouts for a two-stage pass against a single-stage one at the same precision.

        The saving is that the first pass is cheap and the second is small. It is a real
        saving only if the first pass at a few attempts actually resolves most tasks, which
        is a property of the pool's difficulty spread and is measured rather than assumed --
        hence `survival` as a parameter with an illustrative default.
        """
        first = self.tasks * first_attempts
        survivors = round(self.tasks * survival)
        second = survivors * second_attempts
        single = self.tasks * second_attempts
        return {
            "single_stage": single,
            "first_pass": first, "survivors": survivors, "second_pass": second,
            "staged_total": first + second,
            "saved": single - (first + second),
            "saved_fraction": (single - (first + second)) / single if single else 0.0,
        }

    def as_dict(self) -> dict:
        staged = self.staged_calibration_rollouts()
        return {"sources": [{"name": s.name, "tasks": s.tasks,
                             "ships_payloads": s.ships_payloads,
                             "domains": s.domains} for s in self.sources],
                "tasks": self.tasks, "domains": self.domains,
                "required_placeable_fraction": self.required_fraction,
                "calibration_rollouts_at_20": self.calibration_rollouts(attempts=20),
                "staged_calibration": staged,
                "problems": self.problems(), "costs": self.costs()}


#: The compositions worth considering, with the task counts from `probe.candidates` so the
#: two cannot drift.
def compositions() -> tuple[Pool, ...]:
    from rise.probe.candidates import CANDIDATES

    by_name = {c.name: c for c in CANDIDATES}

    def source(name: str, *, ships: bool, domains: int, note: str = "") -> Source:
        candidate = by_name[name]
        return Source(name=name, tasks=int(candidate.total_tasks or 0),
                      ships_payloads=ships, domains=domains, note=note)

    tb2 = Source(name="Terminal-Bench 2.1", tasks=89, ships_payloads=True, domains=1)
    evo = source("EvoAgentBench (five-domain revision)", ships=False, domains=5)
    appworld = source("AppWorld", ships=True, domains=2)
    omni = source("Omni-MATH", ships=True, domains=1)
    return (
        Pool(sources=(tb2,)),
        Pool(sources=(tb2, evo)),
        Pool(sources=(tb2, appworld)),
        Pool(sources=(tb2, evo, appworld)),
        Pool(sources=(tb2, evo, omni)),
    )


def recommend() -> Pool:
    """The composition the arithmetic favours, and why it is not the widest one.

    Terminal-Bench plus AppWorld. The required placeable fraction falls from 56 per cent to
    7.4, both sources ship payloads so there is no per-benchmark fetch, and AppWorld brings a
    real train and test-and-challenge split that TB2 does not have. Its cost is that it
    executes LLM-written Python in-process by default, so container isolation is a hard
    requirement rather than a preference for a harness that rewrites its own code.

    EvoAgentBench is the better pool on paper -- 11 per cent, six domains, a train/test split
    -- and is the composition to add if its setup is affordable, since it ships split ids and
    each of its five underlying benchmarks has to be fetched and containerised separately.
    It is second only on that cost, and if the fetch turns out cheap it displaces AppWorld.
    """
    pools = compositions()
    return next(p for p in pools if len(p.sources) == 2 and p.sources[1].name == "AppWorld")


def render(pool: Pool) -> str:
    lines = [f"pool: {pool.tasks} tasks across {pool.domains} domain(s)",
             f"  sources: " + ", ".join(f"{s.name} ({s.tasks})" for s in pool.sources),
             f"  required placeable fraction {pool.required_fraction:.1%}"]
    for key, value in pool.staged_calibration_rollouts().items():
        lines.append(f"  {key}: {value}")
    problems, costs = pool.problems(), pool.costs()
    lines.append("")
    if problems:
        lines.append("  problems:")
        for problem in problems:
            lines.append(f"    ! {problem}")
    else:
        lines.append("  no problems: the composition can hold the split")
    for cost in costs:
        lines.append(f"  cost: {cost}")
    return "\n".join(lines)
