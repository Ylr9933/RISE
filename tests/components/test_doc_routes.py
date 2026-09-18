"""The route memory: pointers learned from episodes, and what it refuses to store.

The failure this method exists to answer is retrieval-shaped, so the tests are about the two
ways a "learned index" can quietly become something else: by keeping document *text* (a cache of
the corpus, which every arm can already read) or by keeping the task's own answer key (which the
host is never given, precisely so a method cannot).  Both are pinned here, along with the
matching rule that decides which past request a new one is compared against.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rsimem.memory_systems.doc_routes import DocRouteMemory, doc_route_contribution
from rsimem.memory_systems.doc_routes.store import (
    RouteCard,
    RouteStore,
    classes_in,
    document_class,
    request_terms,
)

SEARCH_RESULT = (
    "1. Gold Rewards Card: Benefits | ID: doc_credit_cards_gold_rewards_card_001 | Score: 12.5\n"
    "   Content: ## Earning rates\n   Groceries earn 3% ...\n"
    "2. Platinum Rewards Card | ID: doc_credit_cards_platinum_rewards_card_004 | Score: 9.1\n"
)


def _turn(produced):
    return lambda user_message, history: produced


def _search_turn(query: str, content: str = SEARCH_RESULT):
    """A turn function that issues one search and sees the results."""

    def entry(user_message, history):
        return [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"function": {"name": "KB_search", "arguments": f'{{"query": "{query}"}}'}}
                ],
            },
            {"role": "tool", "content": content},
        ]

    return entry


# -- what a card is ------------------------------------------------------------------


def test_a_document_id_loses_its_ordinal_so_the_knowledge_can_transfer() -> None:
    """The held-out split shares classes with the train split, not document ids.

    Measured on our own banking selection: only 19 of the 41 documents the held-out tasks need
    also appear in train, and just two held-out tasks need *only* those; at class level 19 of 20
    held-out tasks touch a class train had seen, coverage 0.90.  The store keeps the granularity
    that transfers.
    """

    assert document_class("doc_credit_cards_gold_rewards_card_001") == "doc_credit_cards_gold_rewards_card"
    assert classes_in(SEARCH_RESULT) == (
        "doc_credit_cards_gold_rewards_card",
        "doc_credit_cards_platinum_rewards_card",
    )


def test_a_card_needs_words_and_classes() -> None:
    """A card with neither cannot be matched against anything, so it is refused at construction."""

    with pytest.raises(ValueError, match="words it is keyed on"):
        RouteCard(terms=(), classes=("doc_a",), queries=(), outcome="passed", source_case="c")
    with pytest.raises(ValueError, match="at least one document class"):
        RouteCard(terms=("card",), classes=(), queries=(), outcome="passed", source_case="c")


def test_the_store_keeps_no_document_text() -> None:
    """The corpus is public and identical for every arm: copying it measures nothing."""

    card = RouteCard(
        terms=request_terms("best card for groceries"),
        classes=classes_in(SEARCH_RESULT),
        queries=("gold rewards card",),
        outcome="passed",
        source_case="case.1",
    )
    written = card.to_json()
    blob = str(written)
    assert "Groceries earn 3%" not in blob
    assert "Content:" not in blob
    assert written["classes"] == (
        "doc_credit_cards_gold_rewards_card",
        "doc_credit_cards_platinum_rewards_card",
    )


# -- what the memory does ------------------------------------------------------------


def test_an_episode_that_read_documents_leaves_a_card(tmp_path: Path) -> None:
    memory = DocRouteMemory(state_dir=tmp_path)
    memory.current_case = "case.1"
    wrapped = memory.wrap_turn(_search_turn("gold rewards card"))
    wrapped("I want the best card for groceries", [])

    card = memory.observe(case_id="case.1", reward=1.0)
    assert card is not None
    assert card.outcome == "passed"
    assert card.queries == ("gold rewards card",)
    assert "groceries" in card.terms
    assert memory.store.load() == (card,)


def test_an_episode_that_never_looked_at_a_document_teaches_nothing(tmp_path: Path) -> None:
    """Otherwise the store fills with cards whose "classes" are accidental."""

    memory = DocRouteMemory(state_dir=tmp_path)
    memory.current_case = "case.1"
    memory.wrap_turn(_turn([{"role": "assistant", "content": "I can answer that directly."}]))(
        "what is a credit card?", []
    )
    assert memory.observe(case_id="case.1", reward=1.0) is None
    assert memory.store.load() == ()


def test_a_matching_request_is_told_where_to_look_once_per_episode(tmp_path: Path) -> None:
    memory = DocRouteMemory(state_dir=tmp_path)
    memory.current_case = "case.1"
    memory.wrap_turn(_search_turn("gold rewards card"))("best card for groceries please", [])
    memory.observe(case_id="case.1", reward=1.0)

    memory.current_case = "case.2"
    seen: list[list[dict]] = []

    def turn(user_message, history):
        seen.append(list(history))
        return [{"role": "assistant", "content": "looking"}]

    wrapped = memory.wrap_turn(turn)
    wrapped("which card is best for my grocery shopping", [])
    wrapped("and for travel?", [])
    assert len(seen) == 2
    injected = [entry for entry in seen[0] if entry.get("role") == "system"]
    assert len(injected) == 1 and "doc_credit_cards_gold_rewards_card" in injected[0]["content"]
    # ...and not again: the second turn inherits the same history the host passed in.
    assert not [entry for entry in seen[1] if entry.get("role") == "system"]
    assert len(memory.injections) == 1


def test_a_passing_route_outranks_a_failing_one_and_a_failing_one_still_helps(tmp_path: Path) -> None:
    store = RouteStore(tmp_path / "routes.jsonl")
    failed = RouteCard(
        terms=("card", "groceries"), classes=("doc_failed_guess",),
        queries=(), outcome="failed", source_case="c1",
    )
    passed = RouteCard(
        terms=("card", "groceries"), classes=("doc_right_place",),
        queries=(), outcome="passed", source_case="c2",
    )
    store.append(failed)
    store.append(passed)
    assert [card.classes for card in store.match(terms=("card", "groceries"))] == [
        ("doc_right_place",)
    ]
    # With nothing that passed, the failed card still says which part of the corpus to try --
    # the caller reaches for it only as a fallback, and this is the list it draws from.
    both = store.match(terms=("card", "groceries"), passing_only=False)
    assert [card.classes for card in both] == [("doc_right_place",), ("doc_failed_guess",)]


def test_the_injected_block_says_where_to_look_and_not_what_it_says(tmp_path: Path) -> None:
    memory = DocRouteMemory(state_dir=tmp_path)
    memory.current_case = "case.1"
    memory.wrap_turn(_search_turn("gold rewards card"))("best card for groceries", [])
    memory.observe(case_id="case.1", reward=1.0)

    block = memory.render(memory.matched("best card for groceries"))
    assert "doc_credit_cards_gold_rewards_card" in block
    assert "places to look, not answers" in block
    assert "Groceries earn 3%" not in block and "Content:" not in block


def test_the_contribution_wraps_the_turn_and_learns_from_the_record(tmp_path: Path) -> None:
    """The run layer's interface: same shape as every other method, no host involvement."""

    contribution = doc_route_contribution(state_dir=tmp_path)
    assert contribution.method_id.startswith("doc_routes[")

    class Record:
        case_id = "case.1"
        reward = 1.0

    wrapped = contribution.wrap_turn(_search_turn("platinum rewards card"), "case.1")
    wrapped("best card for groceries", [])
    contribution.observe(Record())
    assert len(contribution.__class__.__mro__) >= 1
    assert (tmp_path / "routes.jsonl").is_file()


def test_a_catch_all_class_is_kept_but_never_leads_the_injection() -> None:
    """`doc_x_(general)` collects whatever did not fit; naming it narrows no search.

    The smoke run on three banking tasks put `doc_credit_cards_credit_cards_(general)` on every
    card, next to the specific class that actually answered the question.
    """

    from rsimem.memory_systems.doc_routes.store import specificity_rank

    ranked = specificity_rank(
        ("doc_credit_cards_credit_cards_(general)", "doc_credit_cards_gold_rewards_card")
    )
    assert ranked[0] == "doc_credit_cards_gold_rewards_card"
    assert set(ranked) == {
        "doc_credit_cards_credit_cards_(general)",
        "doc_credit_cards_gold_rewards_card",
    }


def test_matching_is_keyed_on_content_words_only() -> None:
    """Two requests share "the", "for" and "looking" without being about the same thing.

    The smoke run made the cost visible: every card's label was the customer's first word, which
    was "looking" or "there" as often as it was anything about banking.
    """

    assert request_terms("I'm looking for the best card, can you help me?") == (
        "best",
        "card",
    )
    assert request_terms("What about my gold rewards card?") == ("gold", "rewards", "card")


def test_the_injection_leads_with_searches_the_agent_can_run(tmp_path: Path) -> None:
    """A query is in the language the tool takes; a class name is only a hint about vocabulary.

    The first version led with class names ordered by first sight, which put the broadest class
    on top of every card -- observed on four real banking episodes, where
    `doc_credit_cards_credit_card_account_logistics` headed all of them.
    """

    memory = DocRouteMemory(state_dir=tmp_path)
    memory.current_case = "case.1"
    memory.wrap_turn(_search_turn("gold rewards card"))("best card for groceries", [])
    memory.observe(case_id="case.1", reward=1.0)

    block = memory.render(memory.matched("best card for groceries"))
    assert block.index("gold rewards card") < block.index("doc_credit_cards_gold_rewards_card")
    assert "was served by searching" in block


def test_a_class_several_searches_agreed_on_leads(tmp_path: Path) -> None:
    """Centrality, not first sight: a class one search returned is a coincidence."""

    from rsimem.memory_systems.doc_routes.store import centrality_rank

    ranked = centrality_rank(
        {"doc_a": 1, "doc_b": 4, "doc_c_(general)": 9},
        ("doc_a", "doc_b", "doc_c_(general)"),
    )
    assert ranked == ("doc_b", "doc_a", "doc_c_(general)")


def test_the_hook_offers_searches_and_classes_for_the_host_to_run(tmp_path: Path) -> None:
    """The method says *what to look for*; the host decides whether and how to run it."""

    memory = DocRouteMemory(state_dir=tmp_path)
    memory.current_case = "case.1"
    memory.wrap_turn(_search_turn("gold rewards card"))("best card for groceries", [])
    memory.observe(case_id="case.1", reward=1.0)

    memory.current_case = "case.2"
    memory.wrap_turn(_turn([{"role": "assistant", "content": "ok"}]))("best card for my groceries", [])
    hints = memory.hints_for("KB_search", {"query": "anything"})
    assert "gold rewards card" in hints
    assert any(hint.startswith("doc_") for hint in hints)


def test_the_control_hook_offers_another_episodes_routes(tmp_path: Path) -> None:
    """Same mechanism, same number of searches, wrong task -- so a gain can be attributed.

    Without this arm, an improvement from acting through the tool could be "more documents
    help" rather than "this memory's documents help", which is not the same claim.
    """

    from rsimem.memory_systems.doc_routes.store import request_terms

    store = RouteStore(tmp_path / "routes.jsonl")
    store.append(RouteCard(terms=request_terms("grocery card"), classes=("doc_grocery",),
                           queries=("gold rewards card",), outcome="passed", source_case="c1"))
    store.append(RouteCard(terms=request_terms("travel card"), classes=("doc_travel",),
                           queries=("platinum travel card",), outcome="passed", source_case="c2"))

    honest = DocRouteMemory(state_dir=tmp_path, match_limit=1)
    control = DocRouteMemory(state_dir=tmp_path, match_limit=1, mismatch=True)
    for memory, case in ((honest, "h1"), (control, "h2")):
        memory.current_case = case
        memory.captured[case] = {
            "request": "grocery card question", "classes": [], "class_hits": {},
            "queries": [], "turns": 0,
        }

    assert honest.hints_for("KB_search", {})[0] == "gold rewards card"
    assert control.hints_for("KB_search", {})[0] == "platinum travel card"
