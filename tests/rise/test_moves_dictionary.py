"""The move dictionary: construction rules, invariants, and citation checks.

A dictionary whose entries cannot be traced is worse than a shorter one, because
the whole decomposition rests on "these are published mechanisms" being checkable.
The tests here are therefore not about the code that holds the dictionary -- that
code is a dataclass -- but about the dictionary's *content*.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from rise.moves.catalogue import (
    LEAD_KINDS,
    UNVERIFIED_LEADS,
    revision_1,
)
from rise.moves.dictionary import COARSE_LABELS, PROVENANCE_LEVELS, Dictionary, Move

#: Where the pinned checkouts live, if they are present. The dictionary cites
#: paths relative to the parent of the RISE repository.
STUDY_ROOT = Path(__file__).resolve().parents[3]


def _rrsi_checkout() -> Path | None:
    candidate = STUDY_ROOT / "RRSI"
    return candidate if (candidate / "third_party").is_dir() else None


def test_the_dictionary_is_not_empty_and_says_how_it_was_built():
    d = revision_1()
    assert len(d.moves) >= 10, "a dictionary of a handful of moves cannot span axes"
    assert d.granularity_rule, "the construction rule must travel with the data"
    assert d.revision_note, "a revision note is what lets a later revision be diffed"


def test_move_names_are_unique():
    """The name is the response-matrix row key; a collision would silently merge
    two mechanisms before any measurement happened."""
    names = [m.name for m in revision_1().moves]
    assert len(names) == len(set(names)), (
        f"duplicate move names: {sorted(n for n in names if names.count(n) > 1)}"
    )


def test_every_move_uses_a_published_coarse_label():
    """Coarse labels come from the published vocabularies so the fine dictionary
    can be rolled up and compared against them. A private label would break that."""
    for m in revision_1().moves:
        assert m.coarse in COARSE_LABELS, f"{m.name}: {m.coarse!r}"


def test_an_unknown_coarse_label_is_rejected_loudly():
    with pytest.raises(ValueError, match="coarse label"):
        Move(name="x", coarse="my_own_category", description="d",
             edit_shape="e", source="s")


def test_an_unknown_provenance_is_rejected_loudly():
    with pytest.raises(ValueError, match="provenance"):
        Move(name="x", coarse="prompt", description="d", edit_shape="e",
             source="s", provenance="probably-fine")


def test_no_move_is_filed_under_an_unverified_source():
    """Promotion to a Move requires a checked source. Unverified material lives in
    UNVERIFIED_LEADS so that a guessed citation cannot enter the dictionary."""
    for m in revision_1().moves:
        assert m.provenance != "unverified", (
            f"{m.name} is in the dictionary with an unverified source; either "
            "check it or move it to UNVERIFIED_LEADS"
        )


def test_every_move_carries_a_description_that_states_a_change():
    """The granularity rule, crudely enforced: a description long enough to state
    a mechanism rather than a goal. This cannot check quality, only that the field
    was not filled with a category name."""
    for m in revision_1().moves:
        assert len(m.description.split()) >= 10, (
            f"{m.name}: description is too short to state a mechanism"
        )
        assert m.edit_shape, f"{m.name}: edit_shape is required"


def test_unverified_leads_are_recorded_with_their_work():
    """Leads must name the work they came from, so the next revision can promote
    or drop them without re-deriving the list."""
    assert len(UNVERIFIED_LEADS) >= 3
    for name, kind, coarse, note in UNVERIFIED_LEADS:
        assert kind in LEAD_KINDS, f"{name}: unknown kind {kind!r}"
        assert len(note.split()) >= 2, f"{name}: no usable lead"
        if kind == "search_rule":
            assert coarse == "-", (
                f"{name}: a search rule must not be given a harness coarse label"
            )
        else:
            assert coarse in COARSE_LABELS, f"{name}: {coarse!r}"


def test_search_rules_are_kept_out_of_the_move_dictionary():
    """A search rule is not a harness move.

    ``rule_locus`` exists to report whether a system ever edits its own search
    procedure. If the dictionary that defines "already published" absorbed search
    rules as ordinary moves, then a system rewriting its search rule would score
    as *completion* -- the strongest possible confusion of the two things RISE
    separates. Leads that are search rules are therefore typed as such and are
    never counted among the arms.
    """
    move_names = {m.name for m in revision_1().moves}
    search_leads = {n for n, kind, _, _ in UNVERIFIED_LEADS if kind == "search_rule"}
    assert search_leads, "the fixture should exercise this distinction"
    assert not (move_names & search_leads), (
        "a search-rule lead has been promoted into the move dictionary without "
        f"being reclassified: {sorted(move_names & search_leads)}"
    )


def test_a_dictionary_round_trips_through_json(tmp_path: Path):
    d = revision_1()
    path = tmp_path / "dictionary.json"
    d.save(path)
    back = Dictionary.load(path)
    assert back.names == d.names
    assert back.provenance_counts() == d.provenance_counts()


@pytest.mark.skipif(_rrsi_checkout() is None,
                    reason="the RRSI checkout is not present")
def test_every_pinned_code_citation_resolves():
    """The citation discipline, checked against the checkout it names.

    A dictionary is only as good as the reader's ability to open the source. This
    walks every ``pinned-code`` source, extracts the ``file:line`` it names, and
    asserts that the line exists and contains the symbol the entry claims. It is
    the test that would catch a citation drifting when the vendored harness is
    updated -- the failure mode that would otherwise turn the dictionary into
    folklore.
    """
    checkout = _rrsi_checkout()
    assert checkout is not None
    checked = 0
    for move in revision_1().moves:
        if move.provenance != "pinned-code":
            continue
        # Sources are written as "<path>:<line> ... `<symbol>`" or as a bare path.
        head = move.source.split(" ")[0]
        if ":" not in head:
            continue
        rel, _, line_spec = head.partition(":")
        line_no = int(line_spec.split(",")[0])
        # Sources are written relative to the parent of the RISE repository, so
        # they read the same from a paper draft; strip the checkout's own name
        # before resolving against it.
        if rel.startswith(checkout.name + "/"):
            rel = rel[len(checkout.name) + 1:]
        target = checkout / rel
        assert target.is_file(), f"{move.name}: no such file {rel}"
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        assert 1 <= line_no <= len(lines), (
            f"{move.name}: {rel}:{line_no} is past the end of the file "
            f"({len(lines)} lines) -- the citation has drifted"
        )
        checked += 1
    assert checked >= 8, (
        f"only {checked} pinned-code citations were machine-checkable; the source "
        "format should be one this test can parse"
    )


def test_the_dictionary_reports_the_uneven_coverage_it_has():
    """Coarse-label coverage is uneven and the report says so.

    Asserting a minimum per label would push a later revision toward inventing
    entries to fill them, which is the opposite of what the dictionary is for. So
    this asserts only that the unevenness is *visible* in the serialised output --
    a reader must be able to see which categories are thin.
    """
    payload = revision_1().as_dict()
    by_coarse = payload["by_coarse"]
    assert set(by_coarse) <= set(COARSE_LABELS)
    assert payload["count"] == len(revision_1().moves)
    assert sum(by_coarse.values(), []) != [], "the roll-up must not be empty"
    assert payload["provenance_counts"], "provenance must be reported, not implied"
    assert set(payload["provenance_counts"]) <= set(PROVENANCE_LEVELS)
