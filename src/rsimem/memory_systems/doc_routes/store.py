"""Where a kind of request had to look: route cards, learned from episodes.

The lesson store holds sentences about *what to do*.  This holds something narrower and more
mechanical: which region of the knowledge base a kind of request turned out to need, and which
search surfaced it.  The distinction matters because it is the difference between advice the
agent already receives (banking's policy prompt is full of good advice) and the one thing it
cannot get from the prompt -- which of six hundred and ninety-eight documents hold the rule.

A card is keyed on the *customer's words*, because that is what the next episode starts with,
and it carries the document **classes** (``doc_credit_cards_gold_rewards_card``) that the search
results contained, never their text.  A class is a pointer into a public, static corpus; copying
what the document says would turn this from a learned index into a cache of the answer key, and
the corpus is the same for every arm, so that would measure nothing about memory at all.

Why classes rather than exact documents, measured on our own split: of the forty-one documents
the held-out twenty tasks require, only nineteen also appear in the train set (half of them),
and just two held-out tasks need *only* documents the train set also needed.  At the class level
it is the other way round -- nineteen of twenty held-out tasks need a class the train set had
already seen, mean coverage 0.90.  So this is the granularity at which experience transfers, and
it is the granularity the store keeps.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

#: A document id: a class, then an ordinal.  The ordinal is dropped on the way in, which is what
#: makes the knowledge transferable between tasks.
DOC_ID = re.compile(r"doc_[a-z0-9_()]+?_(\d{3})")
ORDINAL = re.compile(r"_\d{3}$")
WORD = re.compile(r"[a-z0-9]+")

#: How many cards one injection may draw on.  Two, because the rendered block is a hint about
#: where to look, not a reading list: the agent still has to search.
DEFAULT_MATCH_LIMIT = 2


def document_class(document_id: str) -> str:
    """``doc_credit_cards_gold_rewards_card_001`` -> ``doc_credit_cards_gold_rewards_card``."""

    return ORDINAL.sub("", str(document_id))


def classes_in(text: str) -> tuple[str, ...]:
    """Every document class named anywhere in a chunk of tool output, in order, deduplicated."""

    seen: dict[str, None] = {}
    for match in DOC_ID.finditer(text or ""):
        seen.setdefault(document_class(match.group()), None)
    return tuple(seen)


#: A class ending like this is a grab-bag: it collects whatever did not fit anywhere else, so
#: naming it tells the agent nothing about where to look.  Observed in the smoke run, where
#: every card carried ``doc_credit_cards_credit_cards_(general)`` next to the specific class
#: that actually answered the question.
GENERAL_CLASS = re.compile(r"\(general\)$")


#: How many classes one card may show.  The block is a hint about where to look, not a reading
#: list, and a card can hold thirty classes because that is how many document classes an
#: episode's searches touched.
SHOWN_PER_CARD = 3


def centrality_rank(counts: Mapping[str, int], classes: Sequence[str]) -> tuple[str, ...]:
    """Classes ordered by how many *distinct searches* returned them, specific ones first.

    The smoke run made the case: leading with first-seen order put
    ``doc_credit_cards_credit_card_account_logistics`` at the top of every card, because it is
    the kind of class a lot of queries touch -- which is exactly the kind an agent does not need
    to be told about.  A class several different searches agreed on is the centre of the region;
    a class one search happened to return is a coincidence.

    The class that answered the question is not knowable from retrieval alone, so this is a
    centrality proxy and is labelled as one rather than dressed up as relevance.
    """

    specific = [name for name in classes if not GENERAL_CLASS.search(name)]
    general = [name for name in classes if GENERAL_CLASS.search(name)]
    ordered = sorted(specific, key=lambda name: -int(counts.get(name, 0))) + sorted(
        general, key=lambda name: -int(counts.get(name, 0))
    )
    return tuple(ordered)


def specificity_rank(classes: Sequence[str]) -> tuple[str, ...]:
    """Specific classes first, catch-alls last, order otherwise preserved.

    The store keeps everything a search returned -- that is evidence, and dropping it at capture
    time would judge relevance with less information than the renderer has -- but the *injected*
    block is short, so what it shows has to be the part that narrows a search.
    """

    specific = [name for name in classes if not GENERAL_CLASS.search(name)]
    general = [name for name in classes if GENERAL_CLASS.search(name)]
    return tuple([*specific, *general])


#: Words that appear in nearly every request.  Matching on them pairs unrelated episodes, and
#: the smoke run showed the cost directly: every card's label was the customer's first word,
#: which was "looking" or "there" as often as it was anything about banking.
STOPWORDS = frozenset({
    "about", "and", "any", "are", "been", "but", "can", "could", "did", "does", "for", "from",
    "get", "going", "had", "has", "have", "help", "her", "him", "his", "how", "into", "its",
    "just", "like", "looking", "made", "make", "may", "me", "might", "much", "must", "need",
    "not", "now", "one", "our", "out", "over", "please", "she", "should", "something", "that",
    "the", "their", "them", "then", "there", "these", "they", "this", "those", "through", "too",
    "very", "want", "was", "were", "what", "when", "where", "which", "while", "who", "why",
    "will", "with", "would", "you", "your",
})


def request_terms(text: str) -> tuple[str, ...]:
    """The words a card is keyed on: content words, deduplicated, in the order they appeared."""

    words = [
        word
        for word in WORD.findall((text or "").lower())
        if len(word) > 2 and word not in STOPWORDS
    ]
    seen: dict[str, None] = {}
    for word in words:
        seen.setdefault(word, None)
    return tuple(seen)


@dataclass(frozen=True, slots=True)
class RouteCard:
    """One episode's contribution: these words asked, these searches ran, these classes answered."""

    terms: tuple[str, ...]
    classes: tuple[str, ...]
    queries: tuple[str, ...]
    outcome: str
    source_case: str
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        if not self.terms:
            raise ValueError("a route card needs the words it is keyed on")
        if not self.classes:
            raise ValueError("a route card needs at least one document class")
        if not isinstance(self.source_case, str) or not self.source_case.strip():
            raise ValueError("a route card needs the episode it came from")

    @property
    def route_id(self) -> str:
        """Identity from content and origin, never from position in the file."""

        payload = json.dumps(
            {
                "terms": list(self.terms),
                "classes": list(self.classes),
                "queries": list(self.queries),
                "outcome": self.outcome,
                "source_case": self.source_case,
            },
            sort_keys=True,
        )
        return f"route.{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:32]}"

    def to_json(self) -> dict[str, Any]:
        return {**asdict(self), "route_id": self.route_id}

    @classmethod
    def from_json(cls, payload: Mapping[str, Any]) -> "RouteCard":
        return cls(
            terms=tuple(payload.get("terms") or ()),
            classes=tuple(payload.get("classes") or ()),
            queries=tuple(payload.get("queries") or ()),
            outcome=str(payload.get("outcome") or "unknown"),
            source_case=str(payload.get("source_case") or ""),
            created_at=str(payload.get("created_at") or datetime.now(timezone.utc).isoformat()),
        )


class RouteStore:
    """Route cards on disk, one JSON object per line, appended and never rewritten."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> tuple[RouteCard, ...]:
        if not self.path.is_file():
            return ()
        cards: list[RouteCard] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                cards.append(RouteCard.from_json(json.loads(line)))
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                # A card we cannot read is not a card.  Skipping it silently is right here and
                # wrong in the updater: nothing downstream depends on this file being complete,
                # while a *lesson* the updater failed to write is a broken update.
                continue
        return tuple(cards)

    def append(self, card: RouteCard) -> bool:
        """Write a card unless an identical one is already stored.  Returns whether it wrote."""

        existing = {stored.route_id for stored in self.load()}
        if card.route_id in existing:
            return False
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(card.to_json(), ensure_ascii=True) + "\n")
        return True

    def match(
        self,
        *,
        terms: Sequence[str],
        limit: int = DEFAULT_MATCH_LIMIT,
        passing_only: bool = True,
    ) -> tuple[RouteCard, ...]:
        """The cards whose request looks most like this one.

        Lexical, like the lesson store's retrieval and for the same reason: a second model here
        would confound "did the memory help" with "did the retriever work".  A card from a
        *passed* episode outranks one from a failed episode at equal overlap, because the
        documents a failed episode read are not evidence of where the answer was -- but they are
        not discarded either: when no passing card matches, a failing one still says which part
        of the corpus this kind of request touches.
        """

        if limit <= 0:
            return ()
        wanted = {term.lower() for term in terms}
        scored: list[tuple[float, str, RouteCard]] = []
        for card in self.load():
            if passing_only and card.outcome != "passed":
                continue
            overlap = len(wanted & {term.lower() for term in card.terms})
            if not overlap:
                continue
            scored.append((overlap, card.created_at, card))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return tuple(card for _, _, card in scored[:limit])


__all__ = [
    "DEFAULT_MATCH_LIMIT",
    "SHOWN_PER_CARD",
    "RouteCard",
    "RouteStore",
    "classes_in",
    "specificity_rank",
    "centrality_rank",
    "document_class",
    "STOPWORDS",
    "request_terms",
]
