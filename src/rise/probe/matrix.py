"""The response matrix: mechanisms x tasks x invariants, measured.

## What is measured

For each (mechanism, task) pair the mechanism is applied to the task's history and
a vector of structural invariants is read off the result. Each ``(mechanism,
invariant)`` pair becomes a **row** of the matrix, so the existing axis analysis
applies unchanged and it answers two questions at once: which mechanisms are the
same axis, and which invariants are the same axis.

The alternative -- one number per (mechanism, task) -- was tried and produced a
rank-1 matrix. That was partly a defect in the ruler: a scalar "how much survived"
cannot see *where*, *in what order*, or *how many times*, so every mechanism scored
as a fixed fraction of every other. The invariants are the fix.

## Self-contained on purpose

The mechanisms are RISE's own (``rise.probe.mechanisms``). Measuring another
project's code would make RISE a client of the thing it measures, and the two
projects are independent. The mechanisms are RISE's reading of published work; the
dictionary carries the provenance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from rise.probe import mechanisms as mech
from rise.probe.invariants import signature
from rise.probe.tasks import Task, build_all

#: How much room the conversation may occupy. Small enough that compression fires on
#: every probe task: an unfired mechanism reports no destruction and reads as
#: harmless, so ``measure`` raises rather than quietly emitting a null row.
CONTEXT_BUDGET_CHARS = 2000

#: What a compaction aims to leave free. Large enough that compaction fires once the
#: budget is exceeded, small enough to leave a window for the trigger to act in
#: earlier -- that window is the only place the trigger is observable.
TARGET_FREE_CHARS = 400


@dataclass
class MechanismConfig:
    name: str
    apply: Callable[[list[dict]], list[dict]]
    note: str = ""


def _with(**over) -> dict:
    cfg = {"enabled": [], "summariser": "lossy",
           "context_budget_chars": CONTEXT_BUDGET_CHARS,
           "target_free_chars": TARGET_FREE_CHARS}
    cfg.update(over)
    return cfg


def _reactive_summary(facts: tuple[str, ...], quality: str) -> Callable[[list[dict]], list[dict]]:
    """Summarise once free space drops to the eviction floor."""
    def apply(history: list[dict]) -> list[dict]:
        cfg = _with(enabled=["history_summary"], summariser=quality)
        return mech.apply_history_mechanisms(history, cfg, mech.make_summariser(cfg, facts))
    return apply


def _proactive_summary(facts: tuple[str, ...], quality: str,
                       threshold: int) -> Callable[[list[dict]], list[dict]]:
    """Summarise as soon as free space drops below the trigger's threshold."""
    def apply(history: list[dict]) -> list[dict]:
        cfg = _with(enabled=["history_summary", "proactive_summarization_trigger"],
                    summariser=quality, proactive_threshold_chars=threshold)
        return mech.apply_history_mechanisms(history, cfg, mech.make_summariser(cfg, facts))
    return apply


def _eviction() -> Callable[[list[dict]], list[dict]]:
    def apply(history: list[dict]) -> list[dict]:
        return mech.apply_history_mechanisms(
            history, _with(enabled=["oldest_turn_eviction"]))
    return apply


def _truncation(limit: int) -> Callable[[list[dict]], list[dict]]:
    def apply(history: list[dict]) -> list[dict]:
        cfg = _with(enabled=["output_truncation"], max_output_chars=limit)
        return [{**m, "content": mech.apply_output_mechanisms(m.get("content", ""), cfg)}
                for m in history]
    return apply


def _reorder_only() -> Callable[[list[dict]], list[dict]]:
    """Keep every token, reverse the order of the compressed span.

    The falsification mechanism, and the only one here that separates the
    invariants. Every other mechanism preserves order exactly when it preserves
    content -- eviction drops whole turns, summarisation replaces a span wholesale --
    so `presence`, `order` and `verbatim` come out perfectly collinear and it is
    tempting to conclude they are one property. This mechanism keeps all the content
    and permutes it, which drops `presence~order` from 1.00 to about 0.55.

    The conclusion that follows is narrower than "the invariants are one axis" and
    more useful: **they are one axis for this family of mechanisms.** Any mechanism
    that reorders what it keeps -- deduplicating, ranking context by relevance --
    makes them separate again, and reporting them as one would then be wrong.
    """
    def apply(history: list[dict]) -> list[dict]:
        head = history[:1] if history and history[0].get("role") == "system" else []
        body = history[len(head):]
        if len(body) <= 2:
            return history
        middle, tail = body[:-2], body[-2:]
        merged = "\n".join(m.get("content", "") for m in reversed(middle))
        return head + [{"role": "user", "content": merged}] + tail
    return apply


def standard_mechanisms(task: Task) -> list[MechanismConfig]:
    """The rows to measure for one task.

    The summariser quality is a row dimension rather than a constant, because it is
    the single largest determinant of what summarisation does and a "summary" row
    whose summariser is undescribed has no meaning. Three settings bracket the
    space: an oracle (which is a copy, and therefore not a summariser at all), a
    realistic lossy one, and a fabricator that keeps nothing.
    """
    facts = tuple(task.facts)
    return [
        MechanismConfig("base", lambda h: h, "no compression; every invariant maximal"),
        MechanismConfig("oldest_turn_eviction", _eviction(),
                        "frees space from the recent end, costs nothing"),
        MechanismConfig("history_summary@fact_preserving",
                        _reactive_summary(facts, "fact_preserving"),
                        "oracle summariser -- the upper bound, and not realistic"),
        MechanismConfig("history_summary@lossy",
                        _reactive_summary(facts, "lossy"),
                        "keeps some facts, drops the rest"),
        MechanismConfig("history_summary@prose_only",
                        _reactive_summary(facts, "prose_only"),
                        "keeps nothing checkable -- the lower bound"),
        MechanismConfig("proactive_summary@lossy",
                        _proactive_summary(facts, "lossy", TARGET_FREE_CHARS + 200),
                        "same summariser, acts earlier -- separates when from whether"),
        MechanismConfig("reorder_keep_all", _reorder_only(),
                        "keeps every token, permutes the span -- separates order "
                        "from presence"),
        MechanismConfig("output_truncation@half",
                        _truncation(mech.DEFAULT["max_output_chars"] // 2),
                        "bounds each tool result, keeping both ends"),
    ]


@dataclass
class MatrixResult:
    mechanisms: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    rows: dict[str, dict[str, float]] = field(default_factory=dict)
    unmeasured: dict[str, list[str]] = field(default_factory=dict)

    def as_rise_matrix(self):
        from rise.measure.axes import ResponseMatrix
        m = ResponseMatrix(components=list(self.mechanisms), tasks=list(self.tasks))
        for comp, row in self.rows.items():
            for task, value in row.items():
                m.add(comp, task, value)
        return m


#: Families whose facts sit where compression can lose them. The control family is
#: excluded because it is constant by construction: a column with no variation adds
#: no rank, and leaving it in dilutes the variance shares without changing structure.
CONTROL_FAMILY = "late_binding"


def measure_discriminating(tasks: list[Task] | None = None):
    """The matrix over the families that can actually discriminate.

    Kept here rather than in a test because it is a measurement decision, not a test
    fixture: the control family's *job* is to be constant, so including it in a rank
    computation asks a question about a column that was designed not to vary.
    """
    from rise.measure.axes import ResponseMatrix
    result = measure(tasks)
    tasks = [t for t in result.tasks if t != CONTROL_FAMILY]
    m = ResponseMatrix(components=list(result.mechanisms), tasks=tasks)
    for comp, row in result.rows.items():
        for t in tasks:
            if t in row:
                m.add(comp, t, row[t])
    return m


def measure(tasks: list[Task] | None = None) -> MatrixResult:
    """Apply every mechanism to every task and record every invariant.

    Raises if a mechanism left a task's history unchanged. An unfired mechanism
    reports no destruction, which is indistinguishable from a mechanism that had no
    effect -- and the second is a finding while the first is a bug.
    """
    tasks = tasks if tasks is not None else build_all()
    result = MatrixResult(tasks=[t.task_id for t in tasks])

    for task in tasks:
        original_chars = mech.history_chars(task.history)
        for config in standard_mechanisms(task):
            transformed = config.apply(task.history)
            is_history_mechanism = config.name.split("@")[0] in (
                "oldest_turn_eviction", "history_summary", "proactive_summary")
            # The control family is below the budget on purpose, so no mechanism
            # fires on it and the "must compress" check does not apply. The exemption
            # is keyed on the task declaring itself a control rather than on the task
            # id, so adding a second control family cannot silently escape the check.
            is_control = task.location == "control_below_budget"
            if is_history_mechanism and config.name != "base" and not is_control:
                if mech.history_chars(transformed) >= original_chars:
                    raise AssertionError(
                        f"{config.name} did not compress {task.task_id} "
                        f"({mech.history_chars(transformed)} >= {original_chars} chars); "
                        "the budget is too generous for this task, and an unfired "
                        "mechanism measures as a null result"
                    )
            for inv, value in signature(transformed, task).items():
                if value is None:
                    result.unmeasured.setdefault(f"{config.name}@{inv}", []).append(
                        task.task_id)
                    continue
                row = f"{config.name}@{inv}"
                if row not in result.mechanisms:
                    result.mechanisms.append(row)
                result.rows.setdefault(row, {})[task.task_id] = value
    return result
