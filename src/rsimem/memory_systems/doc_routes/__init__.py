"""A memory that learns *where in the corpus* a kind of request had to look.

Built to test one hypothesis left standing by the lesson arms: the operator writes plausible
procedure and the score does not move, because procedure is not what is missing -- the agent
cannot find the documents.  Measured on `banking_knowledge`, every failure at ``bm25`` was
retrieval-bound (failures read 22% of the required documents, passes read 61%), while handing
the documents over outright scored 89%.  So this method keeps no prose at all.  It keeps
pointers:

* **in**, per episode: the customer's words, the search queries the agent ran, and the document
  *classes* those searches returned;
* **out**, before the next episode's first turn: for the closest-matching past request, the
  class names to search for -- rendered as search material, not as an answer.

What it deliberately does not do: read the task's ``required_documents`` (the host is never
given the task for exactly this reason), copy document text, or store a document id's ordinal.
The corpus is public and identical for every arm; what is being measured is whether experience
with it can be turned into better places to look.

This is a *method*, so it lives in the method slot and touches neither the host nor the
benchmark: it wraps the turn to inject, and it reads the finished episode to learn.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from rsimem.memory.contracts import MemoryEvent, MemoryEventKind, MemoryKind, MemoryObserver

from .store import (
    SHOWN_PER_CARD,
    RouteCard,
    RouteStore,
    centrality_rank,
    classes_in,
    request_terms,
    specificity_rank,
)


def shown_classes(card: RouteCard) -> tuple[str, ...]:
    """The classes from one card that reach the model."""

    return card.classes[:SHOWN_PER_CARD]

#: Search tools whose queries are worth remembering.  Named rather than sniffed: a query that
#: found documents is evidence, and a query that found nothing is noise.
SEARCH_TOOLS = frozenset({"KB_search", "search", "search_knowledge_base"})


class DocRouteMemory:
    """The method's state for one arm: the cards, the capture buffer, and the last injection."""

    def __init__(
        self,
        *,
        state_dir: Path,
        match_limit: int = 2,
        observer: MemoryObserver | None = None,
        mismatch: bool = False,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.store = RouteStore(self.state_dir / "routes.jsonl")
        self.outcomes_path = self.state_dir / "case_outcomes.jsonl"
        self.observer = observer
        self.match_limit = int(match_limit)
        #: For the control arm: hand the agent a *different* episode's card -- same mechanism,
        #: same number of searches, same length of result, wrong task.  Without it, an
        #: improvement from acting through the tool could be "more documents help" rather than
        #: "this memory's documents help", and the two are not the same claim.
        self.mismatch = bool(mismatch)
        self.current_case: str = ""
        #: Per case, what the turn wrapper saw: the customer's opening words, the tool output,
        #: and the queries issued.  Kept here rather than on the record because the record is a
        #: results artifact and stays free of task content.
        self.captured: dict[str, dict[str, Any]] = {}
        self.injected_cases: set[str] = set()
        #: One entry per injection, for the ledger and for `describe_arm` to read.
        self.injections: list[dict[str, Any]] = []

    # -- reading side ------------------------------------------------------------------

    def _emit(self, kind: MemoryEventKind, **kwargs: Any) -> None:
        if self.observer is None:
            return
        self.observer.record(
            MemoryEvent(kind=kind, memory_kind=MemoryKind.SEMANTIC, backend="doc-routes", **kwargs)
        )

    def matched(self, query: str) -> tuple[RouteCard, ...]:
        cards = self.store.match(terms=request_terms(query), limit=self.match_limit)
        if cards and self.mismatch:
            cards = self._different(cards)
        if not cards:
            # Nothing passed matches: a failed card still says which part of the corpus this
            # kind of request touches, which is better than sending the agent in blind.
            cards = self.store.match(
                terms=request_terms(query), limit=self.match_limit, passing_only=False
            )
        self._emit(
            MemoryEventKind.QUERY,
            query_chars=len(query or ""),
            attributes={"limit": self.match_limit, "namespace": "routes"},
        )
        self._emit(
            MemoryEventKind.RETRIEVED,
            artifact_ids=tuple(card.route_id for card in cards),
            attributes={
                "count": len(cards),
                "classes": [list(card.classes) for card in cards],
            },
        )
        return cards

    def hints_for(self, tool_name: str, arguments: Mapping[str, Any]) -> tuple[str, ...]:
        """What the host should search on the agent's behalf, for one tool call.

        The card's own past queries first, then its document classes as search strings -- class
        names are readable phrases (``doc_credit_cards_gold_rewards_card``), and in a keyword
        retriever they are queries.  This is the method's whole contribution to the acting side:
        it says *what to look for*, and the host decides whether and how to run it.
        """

        request = ""
        capture = self.captured.get(self.current_case)
        if capture:
            request = str(capture.get("request") or "")
        if not request:
            return ()
        cards = self.matched(request)
        if not cards:
            return ()
        hints: list[str] = []
        for card in cards:
            hints.extend(card.queries[:2])
            hints.extend(shown_classes(card))
        self._emit(
            MemoryEventKind.RETRIEVED,
            artifact_ids=tuple(card.route_id for card in cards),
            attributes={"surface": "tool_call", "tool": tool_name, "hints": len(hints)},
        )
        return tuple(dict.fromkeys(hint for hint in hints if hint))

    def _different(self, cards: Sequence[RouteCard]) -> tuple[RouteCard, ...]:
        """Cards from other episodes, matching the count -- the control arm's substitution.

        Deterministic and content-free: the store is taken in file order and the matched cards
        are replaced by the ones that follow, wrapping around.  Nothing about the request
        selects them, which is exactly the point.
        """

        stored = self.store.load()
        if len(stored) < 2:
            return ()
        by_id = {card.route_id: index for index, card in enumerate(stored)}
        replaced: list[RouteCard] = []
        for card in cards:
            index = by_id.get(card.route_id, 0)
            replaced.append(stored[(index + 1) % len(stored)])
        return tuple(replaced)

    def render(self, cards: Sequence[RouteCard]) -> str:
        """The injected block: where to look, phrased as search material.

        Class names are readable phrases (``doc_credit_cards_gold_rewards_card``), so they double
        as the queries worth running; the queries a past episode actually ran are included too,
        because "how this was found last time" is the part that transfers.
        """

        if not cards:
            return ""
        lines = ["<memory>", "How earlier requests like this one were answered:"]
        for card in cards:
            # The searches first.  They are the agent's own past actions in the query language
            # the tool takes, so they can be run as they stand, while a class name is only a
            # hint about vocabulary.  Classes follow, three of them, the central ones first.
            lines.append(f"- a request like {' '.join(card.terms[:4])!r} was served by searching:")
            for query in card.queries[:3]:
                lines.append(f"    {query!r}")
            lines.append(f"  (those reached {', '.join(shown_classes(card))})")
        lines.append(
            "These are places to look, not answers: read the documents and apply what they say."
        )
        lines.append("</memory>")
        return "\n".join(lines)

    # -- writing side ------------------------------------------------------------------

    def wrap_turn(self, turn):
        """Record what the turn shows, and inject the routes once per episode.

        Once, at the first turn: the routes are a starting point, and repeating them every turn
        would spend context restating what the agent has already been told.
        """

        def wrapped(user_message: str, history: Sequence[Mapping[str, Any]]):
            case = self.current_case
            capture = self.captured.setdefault(
                case, {"request": "", "queries": [], "classes": [], "class_hits": {}, "turns": 0}
            )
            if not capture["request"] and user_message:
                capture["request"] = str(user_message)
            if case not in self.injected_cases:
                self.injected_cases.add(case)
                cards = self.matched(capture["request"] or user_message or "")
                block = self.render(cards)
                if block:
                    self.injections.append(
                        {
                            "case_id": case,
                            "route_ids": [card.route_id for card in cards],
                            "classes": [list(card.classes) for card in cards],
                            "chars": len(block),
                        }
                    )
                    self._emit(
                        MemoryEventKind.INJECTED,
                        artifact_ids=tuple(card.route_id for card in cards),
                        content_chars=len(block),
                        attributes={
                            "count": len(cards),
                            "surface": "system_prompt",
                            # What actually went in, not only how much: an analysis asking
                            # "did the agent act on the route" needs the route.
                            "classes": [list(card.classes) for card in cards],
                        },
                    )
                    history = [*history, {"role": "system", "content": block}]
            produced = turn(user_message, history)
            self._observe_turn(capture, produced)
            return produced

        return wrapped

    def _observe_turn(self, capture: dict[str, Any], produced: Any) -> None:
        """Keep the queries and the document classes this turn produced."""

        for entry in produced or ():
            if not isinstance(entry, Mapping):
                continue
            for call in entry.get("tool_calls") or ():
                function = call.get("function") or {}
                if function.get("name") not in SEARCH_TOOLS:
                    continue
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except (TypeError, ValueError):
                    continue
                query = str((arguments or {}).get("query") or "").strip()
                if query and query not in capture["queries"]:
                    capture["queries"].append(query)
            if entry.get("role") != "tool":
                continue
            found = classes_in(str(entry.get("content") or ""))
            for name in found:
                if name not in capture["classes"]:
                    capture["classes"].append(name)
            # One hit per tool result, so a class several searches agreed on outranks one that a
            # single result happened to mention.
            for name in found:
                capture["class_hits"][name] = capture["class_hits"].get(name, 0) + 1

    def observe(self, *, case_id: str, reward: float | None) -> RouteCard | None:
        """One update: turn what the episode showed into a card, if it showed anything."""

        capture = self.captured.pop(case_id, None)
        with self.outcomes_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"case_id": case_id, "reward": reward}, ensure_ascii=True) + "\n")
        if not capture or not capture["classes"]:
            # An episode that never looked at a document teaches nothing about where to look.
            return None
        card = RouteCard(
            terms=request_terms(capture["request"]),
            classes=centrality_rank(capture.get("class_hits") or {}, tuple(capture["classes"])),
            queries=tuple(capture["queries"]),
            outcome="passed" if reward == 1.0 else "failed",
            source_case=case_id,
        )
        wrote = self.store.append(card)
        self._emit(
            MemoryEventKind.MUTATION_COMMITTED,
            artifact_ids=(card.route_id,),
            attributes={
                "source_case": case_id,
                "classes": len(card.classes),
                "queries": len(card.queries),
                "duplicate": not wrote,
            },
        )
        return card if wrote else None


def doc_route_contribution(
    *,
    state_dir: Path,
    match_limit: int = 2,
    observer_factory: Any = None,
    mismatch: bool = False,
    act_through_tools: bool = False,
):
    """The method as an arm contribution: a wrapper in, episode feedback consumed."""

    from rsimem.campaign.tau2_arm import MethodContribution

    from .store import DEFAULT_MATCH_LIMIT

    limit = int(match_limit or DEFAULT_MATCH_LIMIT)
    memory = DocRouteMemory(state_dir=state_dir, match_limit=limit, mismatch=mismatch)

    def wrap(turn, case_id):
        memory.current_case = case_id
        if observer_factory is not None:
            memory.observer = observer_factory(case_id)
        return memory.wrap_turn(turn)

    def observe(record) -> None:
        memory.observe(case_id=record.case_id, reward=record.reward)

    return MethodContribution(
        method_id=(
            f"doc_routes[match={limit}"
            + (",mismatch" if mismatch else "")
            + (",tools" if act_through_tools else "")
            + "]"
        ),
        wrap_turn=wrap,
        observe=observe,
        retrieval_hints=memory.hints_for if act_through_tools else None,
    )


__all__ = ["DocRouteMemory", "SEARCH_TOOLS", "doc_route_contribution"]
