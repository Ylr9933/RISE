"""What the updater is shown, and what it writes back.

This module is the experimental switch.  The question the method exists to ask is *what
information must a memory system see in order to improve itself?*, and the only honest way
to ask it is to make the updater's input a declared subset of the channel vocabulary and
vary that subset -- one channel at a time, add-one and leave-one-out.

The channel that matters for the recursion is ``update_process_memory``: the record of what
the updater itself decided earlier, and what happened afterwards.  An updater blind to it
can only pile up lessons; an updater that sees it can notice that its own last lesson did
not help.  That is the difference between a method that accumulates and one whose *operator*
changes, which is the L axis this repository is built to measure.

Two things are refused rather than tolerated.  A channel outside the vocabulary is a
programming error (the vocabulary is closed).  A channel inside it with no producer here is
*information starvation* and is reported as such, because an ablation that silently drops a
channel measures the absence of a producer rather than the absence of information.
"""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Sequence

from rsimem.memory.feedback_channels import FEEDBACK_CHANNELS

from .store import Lesson

#: What each channel contributes to the updater's view, and whether this method can produce
#: it at all.  A channel mapped to ``False`` is one the run layer could supply but this
#: method has no producer for; asking for it must say so instead of quietly doing nothing.
_PRODUCED: Mapping[str, bool] = {
    "terminal_outcome": True,      # pass/fail, reward, database match
    "trajectory": True,            # the tool sequence and the agent's final message
    # Produced by the run layer (``rsimem.benchmarks.tau2.events``) for every scored episode
    # and carried on the episode record, so any method declaring it is handed the same
    # stream.  It is a *rendering* of the trajectory, not extra information: a campaign
    # contrasting the two measures presentation, and must say so.
    # Caveat, deliberate and worth keeping visible: this table is per method, not per run
    # stack.  It is true of the tau2 arm, which produces the channel unconditionally.  A
    # different arm whose host cannot emit a canonical stream must not inherit this yes --
    # it has to refuse the channel for its own runs rather than receive an empty list.
    "canonical_events": True,
    "provenance_joins": True,      # which lessons were injected, and whether they were used
    "counterfactual_replay": False,  # nothing produces this yet
    "update_process_memory": True,  # the updater's own prior decisions and their outcomes
    "resource_telemetry": True,    # steps, tool calls, wall seconds
}


class StarvedChannel(ValueError):
    """A declared channel has no producer here, so an ablation over it would measure nothing."""


class LessonWriteError(RuntimeError):
    """The update could not be read, which is not the same as an update that wrote nothing.

    Kept apart deliberately.  An empty lesson list is a legitimate answer -- the episode
    taught nothing general -- while an unreadable reply is a broken update.  Collapsing the
    two is how a run whose updater never worked at all comes to look like a run whose
    updater had nothing to say, and the ablation then reports the first as the second.
    """


@dataclass(frozen=True, slots=True)
class UpdateRecord:
    """One thing the updater did, kept so it can later be shown to the updater itself."""

    update_index: int
    case_id: str
    outcome: str
    written: tuple[str, ...]
    #: Filled in once the episode that follows this update has been scored -- the feedback
    #: that turns "what I decided" into "what my decision was worth".
    followed_by_reward: float | None = None
    #: Tokens the update itself cost.  Kept per update because "what did this method spend
    #: to learn" is half of whether the learning was worth it.
    tokens: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "update_index": self.update_index,
            "case_id": self.case_id,
            "outcome": self.outcome,
            "written": list(self.written),
            "followed_by_reward": self.followed_by_reward,
            "tokens": self.tokens,
        }


@dataclass(frozen=True, slots=True)
class UpdaterView:
    """Exactly what the updater is allowed to see, assembled from declared channels."""

    case_id: str
    channels: frozenset[str]
    outcome: Mapping[str, Any] | None = None
    trajectory: Mapping[str, Any] | None = None
    canonical_events: tuple[str, ...] = ()
    provenance: tuple[Mapping[str, Any], ...] = ()
    update_history: tuple[UpdateRecord, ...] = ()
    resource_telemetry: Mapping[str, Any] | None = None

    def as_payload(self) -> dict[str, Any]:
        """The view as the updater receives it -- only what its channels cover."""

        payload: dict[str, Any] = {"case_id": self.case_id}
        if "terminal_outcome" in self.channels and self.outcome is not None:
            payload["outcome"] = dict(self.outcome)
        if "trajectory" in self.channels and self.trajectory is not None:
            payload["trajectory"] = dict(self.trajectory)
        if "canonical_events" in self.channels and self.canonical_events:
            payload["canonical_events"] = list(self.canonical_events)
        if "provenance_joins" in self.channels and self.provenance:
            payload["provenance"] = [dict(item) for item in self.provenance]
        if "update_process_memory" in self.channels and self.update_history:
            payload["own_update_history"] = [record.to_json() for record in self.update_history]
        if "resource_telemetry" in self.channels and self.resource_telemetry is not None:
            payload["resource_telemetry"] = dict(self.resource_telemetry)
        return payload


def validate_channels(channels: Sequence[str]) -> frozenset[str]:
    """Refuse an unknown channel, and refuse to ablate over a channel nobody produces."""

    declared = frozenset(str(channel) for channel in channels)
    unknown = sorted(declared - FEEDBACK_CHANNELS)
    if unknown:
        raise ValueError(
            "unknown feedback channels: " + ", ".join(unknown)
            + f"; the vocabulary is {sorted(FEEDBACK_CHANNELS)}"
        )
    starved = sorted(channel for channel in declared if not _PRODUCED.get(channel, False))
    if starved:
        raise StarvedChannel(
            "no producer for " + ", ".join(starved)
            + ": a run declaring these would measure the absence of a producer rather than "
            "the absence of information"
        )
    return declared


class LessonWriter(Protocol):  # pragma: no cover - structural typing only
    """Turns one view into zero or more lessons.  The model call lives behind this."""

    def __call__(self, view: UpdaterView, existing: Sequence[Lesson]) -> Sequence[str]: ...


@dataclass(frozen=True, slots=True)
class UpdaterPrompt:
    """The prompt an LLM writer sends, built from the view alone."""

    system: str
    user: str

    def digest(self) -> str:
        return hashlib.sha256((self.system + "\0" + self.user).encode("utf-8")).hexdigest()


_INSTRUCTIONS = """You maintain a short list of lessons for a customer-service agent.

You are shown what happened in one completed episode.  Write at most {limit} lessons that
would help on a *future, different* task: what to check earlier, which tool to reach for,
which mistake to avoid.  Each lesson must be one sentence, concrete, and about method --
never about this task's particular order, flight or customer.

Answer with JSON only: {{"lessons": ["...", "..."]}}.  An empty list is a valid answer when
the episode teaches nothing general."""


def build_prompt(view: UpdaterView, *, limit: int, existing: Sequence[Lesson] = ()) -> UpdaterPrompt:
    """The prompt for one update, including only what the declared channels allow.

    The existing lessons are always shown -- they are the artifact being edited, not
    evidence about the update process -- while ``own_update_history`` appears only when
    ``update_process_memory`` is declared.  That separation is the experiment.
    """

    payload = view.as_payload()
    if existing:
        payload["current_lessons"] = [lesson.text for lesson in existing]
    return UpdaterPrompt(
        system=_INSTRUCTIONS.format(limit=limit),
        user=json.dumps(payload, indent=2, ensure_ascii=True, sort_keys=True),
    )


@dataclass(frozen=True, slots=True)
class HttpLessonWriter:
    """An OpenAI-compatible writer.  Deliberately the only place that does network I/O."""

    base_url: str
    api_key: str
    model: str
    limit: int = 3
    timeout: float = 120.0
    temperature: float = 0.0
    #: DeepSeek's flash model reasons by default, and on a prompt carrying an episode's
    #: transcript the reasoning consumed the entire completion budget -- finishing with
    #: ``finish_reason=length`` and *no* content, which is how this method silently wrote
    #: zero lessons for four episodes.  Summarising an episode is not a reasoning task, so
    #: the default is off; a run that wants it on can say so and record it.
    reasoning_effort: str | None = "none"
    max_tokens: int = 1500
    last_prompt_digest: str | None = field(default=None, compare=False)
    #: Tokens this writer has spent, accumulated across calls.  The method's own cost is not
    #: part of the episode's, and a campaign that cannot see it will mis-price an arm whose
    #: updater runs once per episode.
    usage: list[dict[str, Any]] = field(default_factory=list, compare=False)

    def __call__(self, view: UpdaterView, existing: Sequence[Lesson]) -> Sequence[str]:
        prompt = build_prompt(view, limit=self.limit, existing=existing)
        object.__setattr__(self, "last_prompt_digest", prompt.digest())
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": prompt.system},
                {"role": "user", "content": prompt.user},
            ],
        }
        if self.reasoning_effort is not None:
            payload["reasoning_effort"] = self.reasoning_effort
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            reply = json.loads(response.read().decode("utf-8"))
        self.usage.append(dict(reply.get("usage") or {}))
        choice = reply["choices"][0]
        message = choice["message"]
        content = (message.get("content") or "").strip()
        if not content:
            raise LessonWriteError(
                "the updater returned no readable content "
                f"(finish_reason={choice.get('finish_reason')!r}, "
                f"reasoning_chars={len(message.get('reasoning_content') or '')}); "
                "this is a failed update, not an update that wrote nothing"
            )
        return _parse_lessons(content, limit=self.limit)


def _parse_lessons(content: str, *, limit: int) -> tuple[str, ...]:
    """Read the lessons out of a model reply, tolerating a fenced code block.

    An unreadable reply raises.  Tolerating it here is what let a broken updater look
    exactly like a silent one: the run recorded "no lessons written" for four episodes and
    nothing anywhere said the model had never answered.  Callers decide what to do with the
    failure; this function does not get to hide it.
    """

    text = content.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if "```" in text[3:] else text[3:]
        text = text.removeprefix("json").strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise LessonWriteError(
            f"the updater reply is not JSON ({error}); first 120 chars: {text[:120]!r}"
        ) from error
    lessons = payload.get("lessons") if isinstance(payload, Mapping) else None
    if not isinstance(lessons, list):
        raise LessonWriteError(
            f"the updater reply has no 'lessons' list; first 120 chars: {text[:120]!r}"
        )
    cleaned = []
    for item in lessons:
        if isinstance(item, str) and item.strip():
            cleaned.append(item.strip())
    return tuple(cleaned[:limit])


__all__ = [
    "HttpLessonWriter",
    "LessonWriteError",
    "LessonWriter",
    "StarvedChannel",
    "UpdateRecord",
    "UpdaterPrompt",
    "UpdaterView",
    "build_prompt",
    "validate_channels",
]
