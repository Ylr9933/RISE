"""The lessons themselves: an append-only store with provenance and lexical retrieval.

A method's memory is allowed to hold content -- that is what memory is -- so unlike the
evidence planes this store keeps the text of what it learned.  What it must not lose is
where each lesson came from: a lesson whose source episode is unknown cannot be checked,
retracted, or credited, and the whole point of the method is that its artifact improves
*visibly* rather than mysteriously.

The store is append-only and content-addressed.  Append-only because an update history is
the thing the updater may or may not be shown (that is the experimental switch), so it has
to exist as a record rather than as current state; content-addressed because the same
lesson written twice is one lesson, and a store that grows duplicates is a store whose
retrieval silently degrades.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

_WORD = re.compile(r"[a-z0-9_]+")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True, slots=True)
class Lesson:
    """One thing the method decided was worth remembering, and where it came from."""

    text: str
    source_case: str
    outcome: str
    tools: tuple[str, ...] = ()
    #: Which update produced it -- the ordinal of the update, so a later update can be told
    #: apart from an earlier one about the same episode.
    update_index: int = 0
    created_at: str = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("a lesson needs text")
        if not isinstance(self.source_case, str) or not self.source_case.strip():
            raise ValueError("a lesson needs the case it came from")
        object.__setattr__(self, "tools", tuple(str(tool) for tool in self.tools))
        if type(self.update_index) is not int or self.update_index < 0:
            raise ValueError("lesson update index must be a non-negative integer")

    @property
    def lesson_id(self) -> str:
        """Identity from the lesson's own content and origin -- never from its position."""

        payload = json.dumps(
            {"text": self.text.strip(), "source_case": self.source_case,
             "outcome": self.outcome, "tools": list(self.tools)},
            sort_keys=True,
        )
        return f"lesson.{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:32]}"

    def to_json(self) -> dict[str, Any]:
        return {**asdict(self), "lesson_id": self.lesson_id}

    @classmethod
    def from_json(cls, payload: Mapping[str, Any]) -> "Lesson":
        return cls(
            text=str(payload["text"]),
            source_case=str(payload["source_case"]),
            outcome=str(payload["outcome"]),
            tools=tuple(payload.get("tools") or ()),
            update_index=int(payload.get("update_index") or 0),
            created_at=str(payload.get("created_at") or _now()),
        )


class LessonStore:
    """Lessons on disk, one JSON object per line, never rewritten in place."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> tuple[Lesson, ...]:
        if not self.path.is_file():
            return ()
        lessons: list[Lesson] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                lessons.append(Lesson.from_json(json.loads(line)))
        return tuple(lessons)

    def append(
        self, lessons: Iterable[Lesson], *, near_duplicate_max: float | None = None
    ) -> tuple[Lesson, ...]:
        """Add lessons, skipping any already present.  Returns what was actually added."""

        known = {lesson.lesson_id for lesson in self.load()}
        added: list[Lesson] = []
        with self.path.open("a", encoding="utf-8") as handle:
            for lesson in lessons:
                if lesson.lesson_id in known:
                    continue
                known.add(lesson.lesson_id)
                handle.write(json.dumps(lesson.to_json(), ensure_ascii=True) + "\n")
                added.append(lesson)
        return tuple(added)

    def retrieve(self, *, query: str, tools: Sequence[str] = (), limit: int = 5) -> tuple[Lesson, ...]:
        """The lessons most likely to matter for this episode.

        Lexical overlap over the query and the tools, with recency breaking ties.  Not an
        embedding: the method exists to test what an updater does with information, and a
        retrieval component that needed a second model would confound that with its own
        failures.  ``limit`` of zero retrieves nothing, which is how the ablation "memory
        stored but never injected" is expressed.

        **Diversity by source episode.**  An updater asked the same question thirty times
        writes thirty paraphrases of the same handful of themes, so the top five by score are
        often five ways of saying one thing -- measured on a real arm: ninety lessons whose
        word-level overlap between obvious paraphrases is 0.2, far too low for any threshold
        to separate them.  Lexical deduplication was tried and withdrawn for that reason.
        Taking at most one lesson per source episode needs no similarity judgement at all:
        it uses provenance, which is exact, and two lessons from one episode are much more
        likely to be one insight than two.
        """

        if limit <= 0:
            return ()
        lessons = self.load()
        if not lessons:
            return ()
        query_words = set(_WORD.findall(query.lower()))
        wanted_tools = {tool.lower() for tool in tools}
        scored: list[tuple[float, str, Lesson]] = []
        for lesson in lessons:
            words = set(_WORD.findall(lesson.text.lower()))
            overlap = len(words & query_words)
            tool_overlap = len({tool.lower() for tool in lesson.tools} & wanted_tools)
            score = overlap + 2 * tool_overlap
            # A lesson from a failure is worth more than one from a pass at equal overlap:
            # the passes mostly restate what the agent already does.
            if lesson.outcome != "passed":
                score += 0.5
            scored.append((score, lesson.created_at, lesson))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        ranked = [lesson for score, _, lesson in scored if score > 0] or [
            lesson for _, _, lesson in scored
        ]

        chosen: list[Lesson] = []
        seen_sources: set[str] = set()
        for lesson in ranked:
            if lesson.source_case in seen_sources:
                continue
            chosen.append(lesson)
            seen_sources.add(lesson.source_case)
            if len(chosen) == limit:
                return tuple(chosen)
        # Fewer distinct episodes than asked for: the remaining slots go to the best of what
        # is left rather than being left empty.
        for lesson in ranked:
            if lesson not in chosen:
                chosen.append(lesson)
                if len(chosen) == limit:
                    break
        return tuple(chosen)


__all__ = ["Lesson", "LessonStore"]
