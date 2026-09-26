"""The response matrix, computed from the probe tasks and the platform's mechanisms.

## What the response of one mechanism on one task is

``retained(mechanism, task) - retained(base, task)``, where ``retained`` is the
fraction of the task's facts still present in the history after the mechanism has
run. The base harness compresses nothing, so its retention is 1.0 by construction
and the response is ``retained - 1``, i.e. the fraction of information the
mechanism *destroys*.

That is the honest pairing. It is not a score difference from a model run: the
question here is what a compression scheme does to information, which is decidable
from the conversation, and asking a model instead would fold model capability into
a measurement of the mechanism.

## The summariser is a variable, not a constant

``history_summary`` calls a summariser, and how good that summariser is decides
whether the mechanism preserves anything. Treating it as fixed would hide the
single largest determinant of the mechanism's response behind an implementation
detail. So it is an explicit parameter with two settings:

``fact_preserving``
    keeps every planted fact verbatim. The *upper bound* on what the mechanism can
    do, and the setting under which it is separable from eviction.
``prose_only``
    produces a plausible narrative summary containing none of the facts. The lower
    bound, and the setting under which summarisation can be **worse than dropping**
    -- a lossy summary destroys the information while looking like it preserved it,
    whereas dropping is at least visible.

Reporting both is what keeps the matrix interpretable: a single "summary" row would
be a number whose meaning depends on a summariser nobody described.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from rise.probe.tasks import Task, build_all, facts_retained

#: How much history the mechanisms are allowed to keep before they compress.
#: Deliberately tight so that both compressions actually fire on every probe task;
#: a budget that leaves the task uncompressed would measure nothing and read as a
#: null result about the mechanism.
HISTORY_BUDGET_CHARS = 2000

KEEP_LAST = 4


@dataclass
class MechanismConfig:
    """One row of the response matrix."""

    name: str
    apply: Callable[[list[dict]], list[dict]]
    note: str = ""


def _fact_preserving_summariser(facts: list[str]) -> Callable[[str], str]:
    """A summariser that keeps every planted fact -- the upper bound."""
    def summarise(text: str) -> str:
        kept = [f for f in facts if f in text]
        return "summary: " + " ".join(kept)
    return summarise


def _prose_only_summariser() -> Callable[[str], str]:
    """A plausible summary with none of the facts -- the lower bound."""
    def summarise(text: str) -> str:
        return ("summary: the agent inspected several files and ran a number of "
                "commands; nothing decisive was found until later in the session.")
    return summarise


def _lossy_summariser(facts: list[str]) -> Callable[[str], str]:
    """Keeps *some* of the facts -- the realistic middle case.

    An oracle that keeps everything is not a summariser, it is a copy: it makes the
    mechanism equivalent to leaving the middle alone, and a matrix built only from
    an oracle and a fabricator has no middle ground for a real implementation to
    fall in. Measured behaviour of any real summariser sits between the two, and
    the matrix is only useful if that space is represented.
    """
    def summarise(text: str) -> str:
        kept = [f for f in facts if f in text]
        return "summary: inspected the session; notable values: " + " ".join(kept[:1])
    return summarise


def _drop_middle(history: list[dict], keep_last: int = KEEP_LAST) -> list[dict]:
    """The eviction behaviour: keep the head and the newest turns, drop the rest.

    Written here rather than imported because the platform's copy of this
    behaviour is reachable only through the full harness invocation, and the probe
    needs it as a pure function of the history. The two are compared in
    ``tests/rise/test_probe_matrix.py`` against the platform's implementation, so
    this is a mirror with a check rather than a second source of truth.
    """
    if len(history) <= keep_last + 1:
        return history
    return history[:1] + history[-keep_last:]


def _summarise_middle(history: list[dict], summariser: Callable[[str], str],
                      keep_last: int = KEEP_LAST) -> list[dict]:
    if len(history) <= keep_last + 1:
        return history
    head, middle, tail = history[:1], history[1:-keep_last], history[-keep_last:]
    digest = summariser("\n".join(m.get("content", "") for m in middle))
    return head + [{"role": "user", "content": digest}] + tail


def standard_mechanisms(task: Task) -> list[MechanismConfig]:
    """The rows to measure for one task, given what that task plants.

    The summariser settings need the task's facts to build the fact-preserving
    variant, which is why this takes a task rather than being a module constant.
    """
    return [
        MechanismConfig(
            "base",
            lambda h: h,
            "no compression; retention is 1.0 by construction",
        ),
        MechanismConfig(
            "oldest_turn_eviction",
            _drop_middle,
            "drops the middle, costs no model call",
        ),
        MechanismConfig(
            "history_summary__fact_preserving",
            lambda h: _summarise_middle(h, _fact_preserving_summariser(list(task.facts))),
            "summarises the middle; summariser keeps every fact",
        ),
        MechanismConfig(
            "history_summary__lossy",
            lambda h: _summarise_middle(h, _lossy_summariser(list(task.facts))),
            "summarises the middle; summariser keeps one fact of however many",
        ),
        MechanismConfig(
            "oldest_turn_eviction__half",
            lambda h: _drop_middle(h, keep_last=KEEP_LAST + 6),
            "drops less of the middle, so it loses less than the full eviction",
        ),
        MechanismConfig(
            "history_summary__prose_only",
            lambda h: _summarise_middle(h, _prose_only_summariser()),
            "summarises the middle; summariser keeps none of the facts",
        ),
    ]


@dataclass
class MatrixResult:
    mechanisms: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    rows: dict[str, dict[str, float]] = field(default_factory=dict)

    def as_rise_matrix(self):
        """Hand the measured rows to the axis analysis."""
        from rise.measure.axes import ResponseMatrix
        m = ResponseMatrix(components=list(self.mechanisms), tasks=list(self.tasks))
        for comp, row in self.rows.items():
            for task, value in row.items():
                m.add(comp, task, value)
        return m


def measure_invariants(tasks: list[Task] | None = None) -> MatrixResult:
    """The matrix with rows of the form ``<mechanism>@<invariant>``.

    One number per mechanism was the mistake that produced a rank-1 matrix, and the
    fix is not a better scalar but a vector. Making each invariant its own *row*
    rather than folding it into a per-cell vector has two advantages: the existing
    axis analysis applies unchanged, and the analysis then answers a second question
    for free -- whether the invariants themselves are separate axes, or whether
    "presence" and "order" are two names for the same behaviour.

    ``None`` (not measurable for that task) is recorded as *unmeasured* rather than
    as zero, so a task that plants no repeats does not read as "every mechanism
    destroyed the repeats".
    """
    from rise.probe.invariants import signature

    tasks = tasks if tasks is not None else build_all()
    result = MatrixResult(tasks=[t.task_id for t in tasks])

    for task in tasks:
        for config in standard_mechanisms(task):
            transformed = config.apply(task.history)
            sig = signature(transformed, task)
            for inv, value in sig.items():
                if value is None:
                    continue
                row = f"{config.name}@{inv}"
                if row not in result.mechanisms:
                    result.mechanisms.append(row)
                result.rows.setdefault(row, {})[task.task_id] = value
    return result


def measure(tasks: list[Task] | None = None) -> MatrixResult:
    """Apply every mechanism to every task and record the destroyed fraction."""
    tasks = tasks if tasks is not None else build_all()
    result = MatrixResult(tasks=[t.task_id for t in tasks])

    for task in tasks:
        for config in standard_mechanisms(task):
            if config.name not in result.mechanisms:
                result.mechanisms.append(config.name)
            transformed = config.apply(task.history)
            retained = facts_retained(transformed, task.facts)
            # Response = what the mechanism destroyed. The base harness destroys
            # nothing, so a response of 0 means "this mechanism cost us nothing".
            result.rows.setdefault(config.name, {})[task.task_id] = retained - 1.0

        # A length check that makes a wiring bug loud: a mechanism that never
        # fired would report 0 destruction and read as harmless.
        for config in standard_mechanisms(task):
            if config.name == "base":
                continue
            transformed = config.apply(task.history)
            original_chars = sum(len(m.get("content", "")) for m in task.history)
            new_chars = sum(len(m.get("content", "")) for m in transformed)
            if new_chars >= original_chars:
                raise AssertionError(
                    f"{config.name} did not compress {task.task_id} at all "
                    f"({new_chars} >= {original_chars} chars); the budget "
                    f"({HISTORY_BUDGET_CHARS}) is too generous for this task, and "
                    "an unfired mechanism would be measured as a null result"
                )

    return result
