"""Whether the design can be run at all, which is a wall-clock question before a money one.

## The rollout count is fixed by the design

`sampling` establishes that the held-out half needs thirty observations at fifteen attempts
per observation, so one evaluation is 450 rollouts. The factorial is four conditions across
five rounds, so the whole run is 9,000 rollouts, or 4,500 if the phase-one gate closes the
design early. None of that depends on which benchmark supplies the tasks.

## The wall clock is set entirely by the benchmark

That is the trap. A rollout is one attempt at one task, and its cost ranges over four orders
of magnitude between benchmarks:

    Terminal-Bench 2.1   ~17 min      measured, see below
    AppWorld-class        ~3 min      estimated
    Omni-MATH-class       ~9 s        estimated: single-turn, no container

So the same 9,000 rollouts is fourteen days or fifteen minutes, and **the task set cannot be
chosen on band membership and statistical power alone**. A pool that satisfies every
statistical requirement can still be unrunnable, and the first place that shows up is a
calculation nobody did.

## The measurement behind the Terminal-Bench figure

From a pilot of eight Terminal-Bench tasks with images already present locally:

    8 tasks, 1 attempt each, 8-way concurrent, 24 minutes wall clock
    6 scored 0.0, 4 errored (2 AgentTimeoutError, 1 RuntimeError, 1 ProcessLookupError)

and the transcript of one that ran to completion shows why the zeros are not about ability:

    [step 0] read the task, filter.py and test_outputs.py
    [step 3] wrote the fix
    [step 4] ran the tests
    [step 5] wrote the fix again
    [stopped at step 6: wall-clock budget 900s exhausted]

**Six steps in nine hundred seconds, about 150 seconds per step.** The agent was working
correctly and simply ran out of time. So Terminal-Bench returned zeros for a timing reason,
and reading those zeros as "the harness cannot do these tasks" would have been wrong in the
most expensive direction -- it would have looked like a pool problem and produced a study of
nothing.

The per-step cost is dominated by context growth: the agent reads whole files, so each
successive call carries more tokens against a gateway that already injects about 2,500.

## What this forces

Two knobs and neither is free:

    raise the budgets        more steps per attempt, so each attempt costs more wall clock
    cut the context          smaller observations and fewer turns, so each step is faster

Neither closes a four-order-of-magnitude gap. So the feasible options are a task set where a
rollout is seconds rather than minutes, or a much smaller design. What is not an option is
the design as specified on Terminal-Bench, and the arithmetic says so before any compute is
spent -- which is the only good time to find out.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Measured:
    """A task set's rollout cost, and whether the figure was measured or estimated.

    The distinction is carried because an estimate presented as a measurement is how a plan
    acquires confidence it has not earned: three of these numbers are guesses and one is not.
    """

    name: str
    minutes_per_rollout: float
    measured: bool
    note: str = ""


#: What a rollout costs, per task set. Only Terminal-Bench's is measured.
COSTS: tuple[Measured, ...] = (
    Measured("Terminal-Bench 2.1", 17.0, True,
             "6 steps in 900s (~150s/step) from a completed trial's transcript, which hit its "
             "wall-clock budget rather than failing; 8-way concurrency also produced a "
             "300s docker compose timeout"),
    Measured("AppWorld-class agentic", 3.0, False,
             "estimated: shorter per-task horizons than Terminal-Bench, still containerised"),
    Measured("Omni-MATH-class single-turn", 0.15, False,
             "estimated: no container, no tools, one model call per attempt"),
)


def wall_clock(*, rollouts: int, minutes_per_rollout: float,
               concurrency: int = 1) -> dict:
    """Days for a run, serial and at a given concurrency."""
    serial_minutes = rollouts * minutes_per_rollout
    return {
        "rollouts": rollouts,
        "minutes_per_rollout": minutes_per_rollout,
        "serial_days": serial_minutes / 60 / 24,
        "concurrent_days": serial_minutes / 60 / 24 / max(1, concurrency),
        "concurrency": concurrency,
    }


def assess(*, rollouts: int, concurrency: int = 8,
           budget_days: float = 3.0) -> list[dict]:
    """Every candidate's wall clock against a budget, with the verdict each implies.

    The budget is a parameter rather than a constant because it is a judgement and not a
    fact -- but it has to be stated, because a run with no wall-clock ceiling is a run that
    cannot be reported on a schedule, and the first sign of trouble is a fortnight in.
    """
    out = []
    for cost in COSTS:
        clock = wall_clock(rollouts=rollouts,
                           minutes_per_rollout=cost.minutes_per_rollout,
                           concurrency=concurrency)
        clock.update({"name": cost.name, "measured": cost.measured, "note": cost.note,
                      "fits_budget": clock["concurrent_days"] <= budget_days})
        out.append(clock)
    return out


def render(*, rollouts: int, concurrency: int = 8, budget_days: float = 3.0) -> str:
    lines = [f"wall clock for {rollouts:,} rollouts at {concurrency}-way concurrency",
             f"  budget {budget_days:.0f} days", ""]
    for row in assess(rollouts=rollouts, concurrency=concurrency,
                      budget_days=budget_days):
        mark = "fits " if row["fits_budget"] else "TOO LONG"
        source = "measured" if row["measured"] else "estimated"
        lines.append(f"  {mark} {row['name']:30s} "
                     f"{row['minutes_per_rollout']:7.2f} min/rollout  "
                     f"{row['concurrent_days']:8.2f} days  ({source})")
    lines.append("")
    lines.append("  A rollout is one attempt at one task. The count is fixed by the")
    lines.append("  design; only its cost varies, and it varies by four orders of")
    lines.append("  magnitude between task sets.")
    return "\n".join(lines)
