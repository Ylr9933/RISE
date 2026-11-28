"""The tau2 producer for the ``canonical_events`` channel.

The channel vocabulary already had the name; nothing produced it, so ``validate_channels``
refused it and the ``F3``-``F5`` rungs were unreachable on this benchmark.  This module is
the missing producer: a deterministic, model-free projection of a finished episode into a
stream of typed one-line events.

Why a *second* rendering of an episode the ``trajectory`` channel already carries is worth a
channel of its own -- and the answer is not "it says more":

* **It is a pure function of the recorded episode.**  :func:`canonical_events` reads the
  payload :meth:`~rsimem.benchmarks.tau2.episode.EpisodeResult.to_json` writes, so it needs no
  tau2 import, no live run and no model, and the same episode always yields the same lines.
  The transcript channel is assembled by whoever ran the episode; this one can be recomputed
  from the file afterwards, which is what makes the two comparable at all.
* **It is a lossy projection, deliberately.**  Surface is dropped -- timestamps, usage blobs,
  audio flags, the system prompt, reasoning -- and what survives is the *shape* of the
  episode: what the agent said, which tools it reached for with which arguments, what came
  back, whether the call failed, what the user said, and how it ended.  A contrast between
  this channel and ``trajectory`` therefore measures a difference in **rendering**, not a
  difference in information, and a campaign must report it as exactly that.
* **It does not truncate the way the transcript does.**  The transcript channel caps itself at
  a fixed number of messages, which silently drops the *beginning* of a long episode -- the
  part where the user says what they want.  Events are compact enough that the cap here is a
  backstop rather than a routine loss, and when it does bite it elides the middle, keeping the
  request and the ending, and says so in the stream.

What the events deliberately do **not** carry: the reward and the database match.  Those are
``terminal_outcome``.  A stream that quietly included the score would make an ablation that
drops ``terminal_outcome`` measure nothing, which is the precise failure the channel design
exists to prevent.  The termination reason *is* included: how the episode ended -- the agent
stopped, the user stopped, the step budget ran out -- is a property of the episode's shape,
not of its grade.

Totality is part of the contract.  :func:`canonical_events` never raises: it accepts any
mapping, ignores what it does not recognise, renders what it cannot parse as a line saying so,
and never lets one bad message cost the episode.  A producer that could fail at runtime would
let a run declare the channel and receive nothing, which is the starvation the refusal
existed to make visible.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Mapping

#: Characters kept from one free-text field (an utterance, a tool result).  Collapsed
#: whitespace first, so this bounds a single line rather than a formatted blob.
TEXT_CLIP = 240

#: Characters kept from a tool call's arguments, serialised with sorted keys.
ARGS_CLIP = 200

#: Backstop on stream length.  A tau2 episode is tens of events, so this is generous; it
#: exists so that a pathological transcript cannot turn one record into a megabyte.
MAX_EVENTS = 400

__all__ = ["ARGS_CLIP", "MAX_EVENTS", "TEXT_CLIP", "canonical_events"]


def _collapse(value: Any) -> str:
    """One line, always: whitespace runs become single spaces."""

    return " ".join(str(value).split())


def _clip(text: str, limit: int) -> str:
    """Truncate visibly.  A silent cut reads as "that was all there was".

    The marker is ASCII on purpose: every value is rendered with ``ensure_ascii=True`` so the
    stream survives any encoding the prompt path chooses, and an escaped ellipsis would hide
    the very thing the marker exists to show.
    """

    if len(text) <= limit:
        return text
    return f"{text[:limit]}...(+{len(text) - limit})"


def _quoted(value: Any, limit: int) -> str:
    """A clipped, collapsed, JSON-quoted value: safe on a line, and readable back."""

    return json.dumps(_clip(_collapse(value), limit), ensure_ascii=True)


def _bare(value: Any) -> str:
    """A value for a key position: never empty, never containing whitespace."""

    collapsed = _collapse(value).replace(" ", "_")
    return collapsed or "?"


def _count(value: Any) -> str:
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else "?"


def _render_arguments(arguments: Any) -> str:
    """Tool arguments, sorted and clipped.  A non-mapping is rendered as empty, not dropped."""

    if not isinstance(arguments, Mapping):
        return "{}"
    try:
        rendered = json.dumps(arguments, sort_keys=True, ensure_ascii=True, default=str)
    except Exception:  # a value we cannot serialise is still an event
        return "?"
    return _clip(_collapse(rendered), ARGS_CLIP)


def _tool_result(message: Mapping[str, Any], names: Mapping[str, str], events: list[str]) -> None:
    name = names.get(str(message.get("id") or ""), "?")
    # The flag is not the whole story: ``banking_knowledge`` answers ``Error: Tool ... has not
    # been unlocked`` with ``error=False``, and a stream that called that ``ok=true`` would
    # describe a clean episode whose every action was refused.  The rule lives with the episode
    # protocol so the event channel and the error budget cannot disagree about it.
    from .episode import tool_result_errored

    # ``requestor`` is which side called the tool.  A user-side tool's *call* never appears in
    # the agent's message list -- the user simulator runs it internally -- so its name is
    # genuinely unknown here and is rendered as ``?`` rather than guessed.
    requestor = _bare(message.get("requestor") or "assistant")
    ok = not tool_result_errored(
        error=message.get("error", False), content=message.get("content")
    )
    content = _collapse(message.get("content") or "")
    events.append(
        f"tool.result tool={_bare(name)} by={requestor} ok={'true' if ok else 'false'}"
        f" chars={len(content)} text={_quoted(content, TEXT_CLIP)}"
    )


def _assistant(
    message: Mapping[str, Any],
    events: list[str],
    seen: Counter[str],
    names: dict[str, str],
) -> None:
    content = _collapse(message.get("content") or "")
    if content:
        events.append(f"agent.say text={_quoted(content, TEXT_CLIP)}")
    calls = message.get("tool_calls")
    if not isinstance(calls, (list, tuple)):
        return
    for call in calls:
        if not isinstance(call, Mapping):
            continue
        name = _bare(call.get("name") or "?")
        rendered = _render_arguments(call.get("arguments"))
        line = f"agent.call tool={name} args={rendered}"
        key = f"{name}\0{rendered}"
        seen[key] += 1
        if seen[key] > 1:
            # The same call with the same arguments, again.  Looping is one of the commonest
            # ways a tau2 episode fails, and in a raw transcript it is invisible.
            line += f" seen={seen[key]}"
        events.append(line)
        identifier = str(call.get("id") or "")
        if identifier:
            names[identifier] = name


def canonical_events(episode: Mapping[str, Any]) -> tuple[str, ...]:
    """The episode as typed events, oldest first.  Total: never raises, always returns lines."""

    if not isinstance(episode, Mapping):
        return (f"unreadable episode of type {type(episode).__name__}",)

    events: list[str] = [
        "start domain=" + _bare(episode.get("domain")) + " task=" + _bare(episode.get("task_id"))
    ]
    seen: Counter[str] = Counter()
    names: dict[str, str] = {}

    raw = episode.get("messages")
    messages = raw if isinstance(raw, (list, tuple)) else ()
    for message in messages:
        if not isinstance(message, Mapping):
            events.append(f"unreadable.message of type {type(message).__name__}")
            continue
        role = str(message.get("role") or "")
        try:
            if role == "assistant":
                _assistant(message, events, seen, names)
            elif role == "user":
                content = _collapse(message.get("content") or "")
                if content:
                    events.append(f"user.say text={_quoted(content, TEXT_CLIP)}")
            elif role == "tool":
                inner = message.get("tool_messages")
                if isinstance(inner, (list, tuple)) and inner:
                    for entry in inner:
                        if isinstance(entry, Mapping):
                            _tool_result(entry, names, events)
                else:
                    _tool_result(message, names, events)
            elif role:
                events.append(f"other.role role={_bare(role)}")
        except Exception as error:  # one unreadable message must not cost the episode
            events.append(f"unreadable.message role={_bare(role)} error={type(error).__name__}")

    events.append(
        f"end termination={_bare(episode.get('termination_reason'))}"
        f" steps={_count(episode.get('step_count'))}"
        f" errors={_count(episode.get('num_errors'))}"
        + (" harness_error=true" if episode.get("harness_error") else "")
    )

    if len(events) > MAX_EVENTS:
        # Keep both ends: the beginning holds what the user asked for, the end holds how it
        # finished.  What is elided is the middle, and the stream says how much.
        half = (MAX_EVENTS - 1) // 2
        dropped = len(events) - 2 * half
        events = events[:half] + [f"events.elided count={dropped}"] + events[len(events) - half :]
    return tuple(events)
