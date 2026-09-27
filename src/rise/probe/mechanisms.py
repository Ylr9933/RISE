"""RISE's own implementations of the compression mechanisms.

## Why RISE implements these itself

The probe measures what a compression scheme does to a conversation. That is a
property of the scheme, and it is measurable without running any external platform:
apply the transform to a history and inspect what survived. RISE therefore owns its
own implementations, and the probe is self-contained.

Two consequences worth stating, because both are easy to get subtly wrong:

* **These are implementations of published mechanisms, not the mechanisms.** A
  probe that measured another project's code would be measuring that code, and a
  measurement layer that depends on the thing it measures is not a measurement
  layer. The dictionary records where each mechanism comes from
  (``moves.catalogue``); the code here is RISE's reading of it.
* **Reading the source changed two of them.** Both corrections are recorded in the
  docstrings below rather than silently applied, because a paper that lists a
  mechanism by name and implements the intuitive reading of that name has measured
  something nobody published.

## The mechanisms

``history_summary``
    Replace the compressed span with a model-written summary. The summariser's
    quality is a *parameter*, not a constant: an oracle summariser is
    indistinguishable from not compressing, and a purely narrative one destroys
    everything, so a single "summary" number would mean nothing without saying which.

``oldest_turn_eviction``
    Free up space by dropping turns. Despite the name it drops from the **recent**
    end -- see the docstring; the intuitive reading is the wrong one.

``proactive_summarization_trigger``
    Not a third way to compress: a policy on *when* summarisation runs. This is the
    correction that matters most for the dictionary, which had listed it as a peer
    of ``history_summary`` when it is a modifier of it.

``output_truncation``
    Bound a tool result before it enters the history. Middle-out, because the head
    carries the framing and the tail carries the error.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

#: Every mechanism this module can switch on, and the authority on what RISE
#: implements. A mechanism measured but absent here cannot be measured at all, and
#: the dictionary is checked against this list in both directions by test.
REGISTERED: tuple[str, ...] = (
    "history_summary",
    "oldest_turn_eviction",
    "proactive_summarization_trigger",
    "output_truncation",
)

DEFAULT = {
    "enabled": [],
    # Room the conversation may occupy before a mechanism has to act.
    "context_budget_chars": 24000,
    # The trigger's threshold: act once free space falls below this.
    "proactive_threshold_chars": 8000,
    # What a non-proactive compaction aims to leave free.
    "target_free_chars": 4000,
    "max_output_chars": 10000,
    # How many trailing messages a summary must leave untouched.
    "summarise_keep_last": 2,
    # Summariser quality: "fact_preserving" | "lossy" | "prose_only".
    "summariser": "lossy",
}


def load_config(harness_root: Path | None = None) -> dict:
    """Defaults, optionally overridden by a ``mechanisms.json``.

    An unknown mechanism name raises. Silently dropping it would run the base
    harness while the record claimed the mechanism was on, which is
    indistinguishable from a measured null.
    """
    cfg = dict(DEFAULT)
    if harness_root is not None:
        path = Path(harness_root) / "mechanisms.json"
        if path.exists():
            cfg.update(json.loads(path.read_text()))
    cfg["enabled"] = list(cfg.get("enabled") or [])
    for name in cfg["enabled"]:
        if name not in REGISTERED:
            raise ValueError(
                f"unknown mechanism {name!r}; RISE implements {list(REGISTERED)}"
            )
    return cfg


# ------------------------------------------------------------------ helpers ---

def history_chars(messages: list[dict]) -> int:
    return sum(len(m.get("content", "")) for m in messages)


def _is_leading_system(messages: list[dict]) -> bool:
    return bool(messages) and messages[0].get("role") == "system"


# ------------------------------------------------------------- summarisers ---

def fact_preserving_summariser(facts: tuple[str, ...]) -> Callable[[str], str]:
    """Keeps every fact it finds. The *upper bound*, and not a realistic summary.

    Worth having precisely because it is unrealistic: it shows what the mechanism
    could do if summarisation were lossless, which makes the gap to a real
    summariser a measurable quantity rather than a complaint.
    """
    def summarise(text: str) -> str:
        return "summary: " + " ".join(f for f in facts if f in text)
    return summarise


def lossy_summariser(facts: tuple[str, ...], keep: int = 1) -> Callable[[str], str]:
    """Keeps a few facts and drops the rest. The realistic middle case."""
    def summarise(text: str) -> str:
        kept = [f for f in facts if f in text][:keep]
        return "summary: session notes; notable values " + " ".join(kept)
    return summarise


def prose_only_summariser() -> Callable[[str], str]:
    """A plausible narrative containing nothing checkable. The lower bound."""
    def summarise(text: str) -> str:
        return ("summary: the agent inspected several files and ran commands; "
                "nothing decisive was found until later in the session.")
    return summarise


def make_summariser(cfg: dict, facts: tuple[str, ...] = ()) -> Callable[[str], str]:
    kind = cfg.get("summariser", DEFAULT["summariser"])
    if kind == "fact_preserving":
        return fact_preserving_summariser(facts)
    if kind == "prose_only":
        return prose_only_summariser()
    return lossy_summariser(facts)


# -------------------------------------------------------------- mechanisms ---

def _compressed_span(messages: list[dict], keep_last: int
                     ) -> tuple[list[dict], list[dict], list[dict]]:
    head: list[dict] = []
    body = messages
    if _is_leading_system(messages):
        head, body = messages[:1], messages[1:]
    if len(body) <= keep_last:
        return head, [], body
    return head, body[:-keep_last], body[-keep_last:]


def _summarise_span(messages: list[dict], cfg: dict,
                    summarise: Callable[[str], str] | None) -> list[dict]:
    keep_last = int(cfg.get("summarise_keep_last", DEFAULT["summarise_keep_last"]))
    head, middle, tail = _compressed_span(messages, keep_last)
    if not middle:
        return messages
    if summarise is None:
        # No summariser: drop rather than fabricate. Dropping is visible in the
        # trace; an invented summary is not, and would make the mechanism look both
        # cheaper and more effective than it was.
        return head + tail
    digest = summarise("\n".join(m.get("content", "") for m in middle))
    return head + [{"role": "user", "content": digest}] + tail


def _evict_to_free_space(messages: list[dict], cfg: dict) -> list[dict]:
    """Free space by dropping turns from the **recent** end.

    The name says "oldest" and the published mechanism does not do that. This was
    corrected against the source while probing it, and the correction is kept
    visible because it is exactly the kind of thing a mechanism dictionary gets
    wrong when it is assembled from names instead of from implementations: an edit
    that drops the wrong end is a different edit, and a probe task with an
    early-planted fact is built to expose precisely that difference.
    """
    budget = int(cfg.get("context_budget_chars", DEFAULT["context_budget_chars"]))
    target = int(cfg.get("target_free_chars", DEFAULT["target_free_chars"]))
    kept = list(messages)
    while len(kept) > 1:
        if budget - history_chars(kept) >= target:
            break
        kept = kept[:-2] if len(kept) >= 2 else kept[:-1]
    return kept


def _effective_threshold(cfg: dict) -> int:
    """The trigger's threshold, clamped above the floor.

    A threshold below the floor would mean "act only when less space is free than a
    compaction would itself leave", i.e. never -- so the clamp is what keeps a
    misconfigured threshold from silently disabling the mechanism.
    """
    ceiling = int(cfg.get("context_budget_chars", DEFAULT["context_budget_chars"]))
    floor = int(cfg.get("target_free_chars", DEFAULT["target_free_chars"]))
    want = int(cfg.get("proactive_threshold_chars",
                       DEFAULT["proactive_threshold_chars"]))
    return max(want, floor + 1) if want <= floor else min(want, ceiling)


def apply_history_mechanisms(messages: list[dict], cfg: dict,
                             summarise: Callable[[str], str] | None = None
                             ) -> list[dict]:
    """Apply the enabled history mechanisms.

    ``history_summary`` and ``oldest_turn_eviction`` are alternatives, not layers:
    both exist to make the history fit. ``proactive_summarization_trigger`` is not a
    third alternative -- it is the *policy* on when the first one runs. With the
    policy off, summarisation is reactive: it waits until free space falls to the
    level at which eviction would otherwise step in. With the policy on it acts
    earlier, at the proactive threshold, deliberately leaving room unused. **That
    window is the mechanism**, and it is what separates "summarising helps" from
    "summarising every step helps".
    """
    enabled = cfg.get("enabled", [])
    summary_on = "history_summary" in enabled
    trigger_on = "proactive_summarization_trigger" in enabled
    eviction_on = "oldest_turn_eviction" in enabled

    if not (summary_on or eviction_on):
        return messages

    budget = int(cfg.get("context_budget_chars", DEFAULT["context_budget_chars"]))
    free = budget - history_chars(messages)

    if summary_on:
        floor = (_effective_threshold(cfg) if trigger_on
                 else int(cfg.get("target_free_chars", DEFAULT["target_free_chars"])))
        if free >= floor:
            return messages
        return _summarise_span(messages, cfg, summarise)

    return _evict_to_free_space(messages, cfg)


def apply_output_mechanisms(text: str, cfg: dict) -> str:
    """Bound a tool result before it enters the history, keeping both ends.

    Middle-out rather than head-only: the head carries the command's framing and the
    tail carries the error, so truncating one end discards the more informative half.
    """
    if "output_truncation" not in cfg.get("enabled", []):
        return text
    limit = int(cfg.get("max_output_chars", DEFAULT["max_output_chars"]))
    if len(text) <= limit:
        return text
    half = max(1, limit // 2)
    return (text[:half]
            + f"\n[... output limited to {limit} chars; "
              f"{len(text) - limit} interior chars omitted ...]\n"
            + text[-half:])


@dataclass(frozen=True)
class Mechanism:
    name: str
    kind: str
    cost: str


MECHANISMS = {
    "history_summary": Mechanism("history_summary", "history", "model_call"),
    "oldest_turn_eviction": Mechanism("oldest_turn_eviction", "history", "free"),
    "proactive_summarization_trigger": Mechanism(
        "proactive_summarization_trigger", "history", "policy"),
    "output_truncation": Mechanism("output_truncation", "tool_output", "free"),
}
