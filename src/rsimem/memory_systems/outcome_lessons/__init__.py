"""A memory of lessons distilled from task outcomes: the method, and how it is contributed.

The method keeps one artifact -- a list of short lessons -- and does three things with it:

* **injects** the lessons that look relevant into the turn, so a later episode can benefit
  from an earlier one;
* **updates** the artifact after an episode, from whatever subset of the feedback channels
  its run declared;
* **records its own updates**, so that a later update can be shown what it decided and what
  that decision was worth.

The third is the point.  An updater that never sees its own history can only accumulate; an
updater that sees it can change how it updates.  ``channels`` is therefore the method's one
scientific parameter, and the ablation is a run configuration rather than a code change.

Nothing here imports a host or a benchmark: the method is handed a turn and an episode
outcome, and hands back a turn.  That is the whole interface, which is what lets it run
under any host that can produce a turn.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from rsimem.memory.contracts import MemoryEvent, MemoryEventKind, MemoryKind, MemoryObserver

from .store import Lesson, LessonStore
from .updater import (
    LessonWriter,
    UpdateRecord,
    UpdaterView,
    validate_channels,
)

#: The channels a run gets if it declares none: the outcome, and nothing about how it was
#: reached.  Chosen as a default because it is the cheapest honest starting point -- it
#: cannot see its own history, so it is the L0 end of the axis.
DEFAULT_CHANNELS: tuple[str, ...] = ("terminal_outcome",)

#: How much of an episode's conversation the ``trajectory`` channel carries.  A cap rather
#: than the whole thing because an updater prompt that grows without bound eventually stops
#: being a prompt; and a cap that *reports itself* rather than silently truncating, because
#: an updater shown a partial episode must be able to tell that it is partial.
MAX_TRANSCRIPT_MESSAGES = 40
MAX_MESSAGE_CHARS = 1200


@dataclass(frozen=True, slots=True)
class InjectedMemory:
    """What was put in front of the model for one turn, so its use can be traced back."""

    case_id: str
    lesson_ids: tuple[str, ...]
    chars: int


class OutcomeLessonMemory:
    """The method's state for one arm: the store, the writer, and the update history."""

    def __init__(
        self,
        *,
        state_dir: Path,
        writer: LessonWriter,
        channels: Sequence[str] = DEFAULT_CHANNELS,
        inject_limit: int = 5,
        lesson_limit: int = 3,
        observer: MemoryObserver | None = None,
    ) -> None:
        self.channels = validate_channels(channels)
        #: Where the lifecycle goes.  Lessons are episodic experience turned into reusable
        #: statements, so they are recorded as semantic memory -- and content-free: an id, a
        #: length and a decision, never the lesson text.
        self.observer = observer
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.store = LessonStore(self.state_dir / "lessons.jsonl")
        self.history_path = self.state_dir / "updates.jsonl"
        # Credit is appended, never rewritten: an update record says what was decided, and a
        # credit record says what that decision turned out to be worth.  Rewriting the first
        # would destroy the very history the L1 arm exists to read.
        self.credit_path = self.state_dir / "credits.jsonl"
        #: Lessons the method stopped trusting, and the episodes it judged them on.
        self.retirements_path = self.state_dir / "retirements.jsonl"
        #: What each episode scored, as the method was told at update time.  Kept because
        #: judging a lesson later requires knowing how the episodes it reached turned out.
        self.outcomes_path = self.state_dir / "case_outcomes.jsonl"
        self.writer = writer
        self.inject_limit = int(inject_limit)
        self.lesson_limit = int(lesson_limit)
        self.injections: list[InjectedMemory] = []
        #: The conversation, per case, as the turn wrapper sees it.  It lives here rather
        #: than on the record because the record is a results artifact and stays free of
        #: task content: the method may read what happened, the evidence file may not.
        self.transcripts: dict[str, list[dict[str, Any]]] = {}
        #: Which episode the next turn belongs to.  The host sets it before wrapping; a
        #: method used without a host still has to work, so it starts as the empty case
        #: rather than not existing.
        self.current_case: str = ""

    # -- reading side ------------------------------------------------------------------

    def _emit(self, kind: MemoryEventKind, **kwargs: Any) -> None:
        if self.observer is None:
            return
        self.observer.record(
            MemoryEvent(
                kind=kind,
                memory_kind=MemoryKind.SEMANTIC,
                backend="outcome-lessons",
                **kwargs,
            )
        )

    #: The channels an operator needs before it can judge its own lessons.  Without both,
    #: the method has no record of where a lesson went or what happened there, and an
    #: attempt at retirement would be guessing -- so it does not attempt it.
    CHANNELS_FOR_RETIREMENT = frozenset({"provenance_joins", "update_process_memory"})

    def can_retire(self) -> bool:
        return self.CHANNELS_FOR_RETIREMENT <= self.channels

    def retired_lesson_ids(self) -> frozenset[str]:
        if not self.retirements_path.is_file():
            return frozenset()
        return frozenset(
            json.loads(line)["lesson_id"]
            for line in self.retirements_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )

    def case_reward(self, case_id: str) -> float | None:
        """What an episode scored, as far as the method was told."""

        if not self.outcomes_path.is_file():
            return None
        for line in self.outcomes_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                payload = json.loads(line)
                if payload.get("case_id") == case_id:
                    return payload.get("reward")
        return None

    def retire_ineffective(self, *, min_injections: int = 3) -> tuple[str, ...]:
        """Stop retrieving lessons whose episodes have all gone badly.

        This is the operator that exists *because* the updater can see its own history: it
        needs to know which lessons were injected where (``provenance_joins``) and what
        those episodes came to (``update_process_memory``).  A run declaring neither cannot
        do it and does not pretend to -- which is the difference between a method that
        accumulates and one whose operator can change, made into a run configuration.

        Deliberately conservative: a lesson is retired only after it has been injected
        ``min_injections`` times and every one of those episodes failed.  A single failure
        says more about the episode than about the lesson.
        """

        if not self.can_retire():
            return ()
        already = self.retired_lesson_ids()
        injected: dict[str, list[str]] = {}
        for item in self.injections:
            for lesson_id in item.lesson_ids:
                injected.setdefault(lesson_id, []).append(item.case_id)
        retired: list[str] = []
        with self.retirements_path.open("a", encoding="utf-8") as handle:
            for lesson_id, cases in sorted(injected.items()):
                if lesson_id in already or len(cases) < min_injections:
                    continue
                outcomes = [self.case_reward(case) for case in cases]
                known = [reward for reward in outcomes if reward is not None]
                if len(known) < min_injections or any(reward == 1.0 for reward in known):
                    continue
                handle.write(
                    json.dumps(
                        {
                            "lesson_id": lesson_id,
                            "injections": len(cases),
                            "failed_episodes": len(known),
                            "reason": "injected repeatedly with no success",
                        },
                        ensure_ascii=True,
                    )
                    + "\n"
                )
                retired.append(lesson_id)
        if retired:
            self._emit(
                MemoryEventKind.MUTATION_COMMITTED,
                artifact_ids=tuple(retired),
                attributes={
                    "operation": "retire",
                    "reason": "injected repeatedly with no success",
                    "min_injections": min_injections,
                },
            )
        return tuple(retired)

    def injectable(self, *, query: str, tools: Sequence[str] = ()) -> tuple[Lesson, ...]:
        """Retrieve for one turn, emitting what was asked and what came back."""

        candidates = [
            lesson for lesson in self.store.load()
            if lesson.lesson_id not in self.retired_lesson_ids()
        ]
        self._emit(
            MemoryEventKind.QUERY,
            query_chars=len(query),
            attributes={"limit": self.inject_limit, "namespace": "lessons", "tools": list(tools)},
        )
        retired = self.retired_lesson_ids()
        hits = tuple(
            lesson for lesson in self.store.retrieve(
                query=query, tools=tools, limit=self.inject_limit + len(retired)
            )
            if lesson.lesson_id not in retired
        )[: self.inject_limit]
        self._emit(
            MemoryEventKind.RETRIEVED,
            artifact_ids=tuple(lesson.lesson_id for lesson in hits),
            content_chars=sum(len(lesson.text) for lesson in hits),
            attributes={
                "count": len(hits),
                "candidate_count": len(candidates),
                "candidate_artifact_ids": [lesson.lesson_id for lesson in candidates],
                "selected_artifact_ids": [lesson.lesson_id for lesson in hits],
            },
        )
        return hits

    def render(self, lessons: Sequence[Lesson]) -> str:
        """The block that reaches the model.  Empty when there is nothing to say."""

        if not lessons:
            return ""
        lines = ["<memory>", "Lessons from earlier tasks:"]
        lines.extend(f"- {lesson.text}" for lesson in lessons)
        lines.append("</memory>")
        return "\n".join(lines)

    def wrap_turn(self, turn):
        """Wrap a host turn: retrieve by the user's message, inject, then pass through.

        The injection goes in as a system message immediately before the user's, which is
        the position every provider we use accepts and which cannot be mistaken for
        something the customer said.
        """

        def wrapped(user_message: str, history: Sequence[Mapping[str, Any]]):
            lessons = self.injectable(query=user_message or "")
            block = self.render(lessons)
            if block:
                self.injections.append(
                    InjectedMemory(
                        case_id=self.current_case,
                        lesson_ids=tuple(lesson.lesson_id for lesson in lessons),
                        chars=len(block),
                    )
                )
                history = [*history, {"role": "system", "content": block}]
                self._emit(
                    MemoryEventKind.INJECTED,
                    artifact_ids=tuple(lesson.lesson_id for lesson in lessons),
                    content_chars=len(block),
                    attributes={
                        "count": len(lessons),
                        "surface": "system_prompt",
                        "injection_position": "before_user_turn",
                    },
                )
            produced = turn(user_message, history)
            self._record_turn(user_message, produced)
            return produced

        return wrapped

    def _record_turn(self, user_message: str, produced: Any) -> None:
        """Keep this turn's exchange, so an updater can be shown what actually happened.

        Captured here rather than read off the episode result because the result is a
        results artifact: what the agent said is exactly what a lesson needs and exactly
        what must not end up in a file anyone might share.
        """

        transcript = self.transcripts.setdefault(self.current_case, [])
        if user_message:
            transcript.append({"role": "user", "content": _clip(user_message)})
        for entry in produced or ():
            if not isinstance(entry, Mapping):
                continue
            role = entry.get("role")
            if role == "assistant":
                calls = [
                    {
                        "name": (call.get("function") or {}).get("name"),
                        "arguments": _clip(str((call.get("function") or {}).get("arguments"))),
                    }
                    for call in (entry.get("tool_calls") or [])
                ]
                if entry.get("content") or calls:
                    transcript.append(
                        {"role": "assistant", "content": _clip(str(entry.get("content") or "")),
                         "tool_calls": calls}
                    )
            elif role == "tool":
                transcript.append({"role": "tool", "content": _clip(str(entry.get("content") or ""))})

    # -- writing side ------------------------------------------------------------------

    def transcript_view(self, case_id: str) -> dict[str, Any]:
        """The episode's conversation, capped, and saying whether it was capped."""

        transcript = list(self.transcripts.get(case_id, ()))
        total = len(transcript)
        kept = transcript[-MAX_TRANSCRIPT_MESSAGES:]
        return {
            "messages": kept,
            "messages_total": total,
            "truncated": total > len(kept),
        }

    def view_for(
        self,
        *,
        case_id: str,
        outcome: Mapping[str, Any],
        trajectory: Mapping[str, Any] | None = None,
        canonical_events: Sequence[str] = (),
        resource_telemetry: Mapping[str, Any] | None = None,
    ) -> UpdaterView:
        """Assemble the updater's view, filling in only the declared channels."""

        return UpdaterView(
            case_id=case_id,
            channels=self.channels,
            outcome=outcome,
            trajectory=trajectory,
            canonical_events=tuple(canonical_events),
            provenance=tuple(
                {"case_id": item.case_id, "lesson_ids": list(item.lesson_ids), "chars": item.chars}
                for item in self.injections
                if item.case_id == case_id
            ),
            update_history=self.update_history(),
            resource_telemetry=resource_telemetry,
        )

    def _credits(self) -> dict[int, float]:
        if not self.credit_path.is_file():
            return {}
        credited: dict[int, float] = {}
        for line in self.credit_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                payload = json.loads(line)
                credited[int(payload["update_index"])] = float(payload["reward"])
        return credited

    def update_history(self) -> tuple[UpdateRecord, ...]:
        """Every update, with what it was worth joined in where that is known.

        This is the record ``update_process_memory`` exposes.  Without the join it would say
        only what the updater did; with it, the updater can see that its last decision was
        followed by a failure -- which is the difference between a method that accumulates
        and one whose operator can change.
        """

        if not self.history_path.is_file():
            return ()
        credited = self._credits()
        return tuple(
            UpdateRecord(
                update_index=int(payload["update_index"]),
                case_id=str(payload["case_id"]),
                outcome=str(payload["outcome"]),
                written=tuple(payload.get("written") or ()),
                followed_by_reward=credited.get(int(payload["update_index"])),
            )
            for payload in (
                json.loads(line)
                for line in self.history_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            )
        )

    def _credit_previous_update(self, *, case_id: str, reward: Any) -> int | None:
        """Record what the last update was worth, if its lessons reached this episode.

        Only when they were actually injected: crediting an update for an episode it never
        influenced would teach the updater from a comparison it never ran.
        """

        history = self.update_history()
        if not history or reward is None:
            return None
        injected_here = {
            lesson_id
            for item in self.injections
            if item.case_id == case_id
            for lesson_id in item.lesson_ids
        }
        if not injected_here:
            return None
        last = history[-1]
        if not injected_here & set(last.written):
            return None
        if last.followed_by_reward is not None:
            return None
        with self.credit_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {"update_index": last.update_index, "case_id": case_id, "reward": float(reward)},
                    ensure_ascii=True,
                )
                + "\n"
            )
        return last.update_index

    def observe(
        self,
        *,
        case_id: str,
        outcome: Mapping[str, Any],
        trajectory: Mapping[str, Any] | None = None,
        canonical_events: Sequence[str] = (),
        resource_telemetry: Mapping[str, Any] | None = None,
    ) -> tuple[Lesson, ...]:
        """One update: read the view, ask the writer, store what comes back."""

        with self.outcomes_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {"case_id": case_id, "reward": outcome.get("reward")}, ensure_ascii=True
                )
                + "\n"
            )
        self._credit_previous_update(case_id=case_id, reward=outcome.get("reward"))
        self.retire_ineffective()
        existing = self.store.load()
        if trajectory is not None and "trajectory" in self.channels:
            # The channel's name promises the episode, not a summary of it: without the
            # conversation an updater cannot see what the agent said wrong, which is the
            # lesson worth writing.
            trajectory = {**trajectory, **self.transcript_view(case_id)}
        view = self.view_for(
            case_id=case_id,
            outcome=outcome,
            trajectory=trajectory,
            canonical_events=canonical_events,
            resource_telemetry=resource_telemetry,
        )
        tokens_before = _writer_tokens(self.writer)
        try:
            texts = tuple(self.writer(view, existing))
        except Exception as error:
            self._emit(
                MemoryEventKind.MUTATION_REJECTED,
                reason_code=type(error).__name__,
                attributes={"source_case": case_id, "detail_chars": len(str(error))},
            )
            raise
        lessons = tuple(
            Lesson(
                text=text,
                source_case=case_id,
                outcome=str(outcome.get("result", "unknown")),
                tools=tuple(trajectory.get("tools", ()) if trajectory else ()),
                update_index=len(self.update_history()),
            )
            for text in texts
        )
        spent = _writer_tokens(self.writer)
        update_tokens = None if spent is None or tokens_before is None else spent - tokens_before
        added = self.store.append(lessons)
        self._emit(
            MemoryEventKind.MUTATION_COMMITTED,
            artifact_ids=tuple(lesson.lesson_id for lesson in added),
            content_chars=sum(len(lesson.text) for lesson in added),
            attributes={
                "update_index": len(self.update_history()),
                "source_case": case_id,
                "outcome": str(outcome.get("result", "unknown")),
                "proposed": len(texts),
                "written": len(added),
            },
        )
        with self.history_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    UpdateRecord(
                        update_index=len(self.update_history()),
                        case_id=case_id,
                        outcome=str(outcome.get("result", "unknown")),
                        written=tuple(lesson.lesson_id for lesson in added),
                        tokens=update_tokens,
                    ).to_json(),
                    ensure_ascii=True,
                )
                + "\n"
            )
        return added


def _writer_tokens(writer: Any) -> int | None:
    """Tokens the writer has spent so far, when it reports them at all."""

    usage = getattr(writer, "usage", None)
    if not usage:
        return None
    totals = [
        entry.get("total_tokens")
        for entry in usage
        if isinstance(entry.get("total_tokens"), int)
    ]
    return sum(totals) if totals else None


def _clip(text: str) -> str:
    if len(text) <= MAX_MESSAGE_CHARS:
        return text
    return text[:MAX_MESSAGE_CHARS] + f"...[+{len(text) - MAX_MESSAGE_CHARS} chars]"


__all__ = [
    "DEFAULT_CHANNELS",
    "InjectedMemory",
    "OutcomeLessonMemory",
    "outcome_lesson_contribution",
]


def outcome_lesson_contribution(
    *,
    state_dir: Path,
    writer: LessonWriter,
    channels: Sequence[str] = DEFAULT_CHANNELS,
    inject_limit: int = 5,
    lesson_limit: int = 3,
    observer_factory: Any = None,
):
    """The method as an arm contribution: a wrapper in, feedback out.

    ``observer_factory(case_id)`` returns an observer for one episode, or ``None``.  A
    factory rather than one observer because the ledger's identity is per episode, and a
    factory rather than the method building one because the run layer is what knows the
    run, trace and variant names.
    """


    from rsimem.campaign.tau2_arm import MethodContribution

    memory = OutcomeLessonMemory(
        state_dir=state_dir,
        writer=writer,
        channels=channels,
        inject_limit=inject_limit,
        lesson_limit=lesson_limit,
    )

    def wrap(turn, case_id):
        memory.current_case = case_id
        if observer_factory is not None:
            memory.observer = observer_factory(case_id)
        return memory.wrap_turn(turn)

    def observe(record) -> None:
        memory.observe(
            case_id=record.case_id,
            outcome={
                "result": "passed" if record.reward == 1.0 else "failed",
                "reward": record.reward,
                "database_match": record.db_match,
                "termination": record.termination,
            },
            trajectory={
                "tools": list(getattr(record, "tools", ()) or ()),
                "steps": record.step_count,
                "errors": record.num_errors,
            },
            # The run layer's rendering of the episode, passed through untouched.  A channel
            # the method could rewrite would measure the method's rendering choices rather
            # than the information it was handed.
            canonical_events=tuple(getattr(record, "canonical_events", ()) or ()),
            resource_telemetry={
                "wall_seconds": record.wall_seconds,
                "tool_calls": record.tool_calls,
                "messages": record.messages,
            },
        )

    return MethodContribution(
        method_id=f"outcome_lessons[{'+'.join(sorted(validate_channels(channels)))}]",
        wrap_turn=wrap,
        observe=observe,
    )
