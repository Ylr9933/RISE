"""The four claims, kept apart so the word cannot carry more than the evidence.

The failure this prevents is specific: a paper demonstrates mutation, reports it as
"recursive self-improvement", and nothing in the reporting catches the gap. Naming the
claims apart is what makes the gap visible.
"""
from __future__ import annotations

import pytest

from rise.measure.claims import CLAIMS, by_key, classify, ladder


def test_the_four_claims_are_ordered_by_strength_and_nested():
    """Each requires what the one below requires plus one thing, which is what makes
    the list a classification rather than a pile."""
    assert [c.key for c in CLAIMS] == [
        "mutation", "attribution", "self_attribution", "process"]
    # Each higher claim's text must name the claim below it. Checking the *key*
    # rather than the lower claim's requirement text: an earlier version compared the
    # requirement strings and failed on correct data, because `mutation.requires` is a
    # sentence about diffs and appears nowhere in the next entry.
    for lower, higher in zip(CLAIMS, CLAIMS[1:]):
        # Normalise hyphens: the keys are snake_case and the prose is not, so a
        # literal comparison failed on correct data for the third time in this suite.
        normalized = higher.requires.replace("-", "_")
        assert lower.key in normalized, (
            f"{higher.key} does not build on {lower.key}"
        )


def test_every_claim_names_its_evidence_and_its_negation():
    """A claim whose negation is unstated cannot be falsified, and would read as
    established by default."""
    for c in CLAIMS:
        assert c.evidence, f"{c.key}: no evidence named"
        assert c.falsified_by, f"{c.key}: no falsification condition"
        assert c.cost, f"{c.key}: no cost, so a reader cannot see what is owed"


def test_the_costs_are_ordered_too():
    """The claims get more expensive to establish, which is why most work stops at the
    first and why stopping there is not laziness."""
    assert "free" in CLAIMS[0].cost
    assert "run" in CLAIMS[-1].cost or "design" in CLAIMS[-1].cost


def test_editing_itself_earns_only_the_weakest_claim():
    """The common case, and the one the field reports as the strongest."""
    assert classify(edits_itself=True).key == "mutation"


def test_a_gain_without_a_cause_earns_only_attribution():
    assert classify(edits_itself=True, edit_caused_gain=True).key == "attribution"


def test_a_gain_that_came_from_reading_stops_at_attribution():
    """Completion by construction: the system produced the mechanism only because it
    was allowed to read it, so the gain is real and caused by its edit and still not
    evidence that the mechanism came from the system's own prior.

    The first version of this test asserted ``self_attribution`` while its own name
    said "not the strongest claim", and the two disagreed with each other. The function
    was right -- ``gain_from_own_prior=False`` stops one rung lower -- so the assertion
    was what moved."""
    assert classify(edits_itself=True, edit_caused_gain=True,
                    gain_from_own_prior=False).key == "attribution"


def test_only_all_four_evidence_items_reach_the_strongest_claim():
    assert classify(edits_itself=True, edit_caused_gain=True,
                    gain_from_own_prior=True, search_improved=True).key == "process"


def test_untested_is_not_refuted_but_also_does_not_license_the_claim_above():
    """Passing None means the evidence was not produced. The classification stops
    there rather than assuming either way -- an untested claim is not a refuted one,
    and it is certainly not a demonstrated one."""
    untested = classify(edits_itself=True, edit_caused_gain=None)
    assert untested.key == "mutation"
    refuted = classify(edits_itself=True, edit_caused_gain=False)
    assert refuted.key == "mutation"
    # Same placement, and the caller has the boolean to tell them apart.
    assert untested.key == refuted.key


def test_no_self_modification_at_all_is_not_a_claim():
    """A system that does not edit itself has not made a weaker version of the claim;
    it has made a different one, and returning 'mutation' would overstate it."""
    with pytest.raises(ValueError, match="none of the four"):
        classify(edits_itself=False)


def test_an_unknown_claim_key_raises():
    with pytest.raises(KeyError):
        by_key("recursive_self_improvement")


def test_the_ladder_renders_for_a_methods_table():
    rows = ladder()
    assert len(rows) == 4
    for row in rows:
        assert set(row) == {"key", "statement", "requires", "evidence",
                            "falsified_by", "cost"}
