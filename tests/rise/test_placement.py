"""Placement: where the recorded field sits and what the rest would cost.

Two numbers come out of this that no single paper can produce -- how much of the field
is settled by reading its code, and what the remainder would cost to settle. The second
is the useful one: it turns "we cannot know" into a plan, and it makes visible where the
field's evidence uniformly stops.
"""
from __future__ import annotations

from rise.measure.placement import RUNG_COST, census, place
from rise.measure.ladder import Rung


def test_most_of_the_recorded_field_is_settled_by_reading_code():
    """The headline, and it is a statement about what the field has built rather than
    about any one author: five of six reach a verdict at the rung that costs nothing."""
    c = census()
    assert set(c.settled_without_experiment) == {
        "RRSI", "Meta-Harness", "AHE", "TTHE", "HarnessX"}
    assert c.needing_runs == ["HyperAgents"]


def test_a_refuted_system_names_the_rung_that_refuted_it():
    """A verdict without the rung is a grade; with the rung it is an argument, and the
    rung also tells the reader what the claim would have cost to establish."""
    p = place("RRSI")
    assert p.verdict == "refuted"
    assert p.stopped_at == "reachability"
    assert p.cost == "read the code"


def test_the_system_that_needs_runs_says_what_runs():
    """HyperAgents reaches its own generator, so structure does not settle it and the
    placement must name the evidence rather than leaving a blank."""
    p = place("HyperAgents")
    assert p.verdict != "refuted"
    assert p.would_need
    assert "two runs" in p.would_need


def test_no_system_is_placed_at_the_strongest_claim():
    """If any recorded system could be *shown* to be self-improving from what exists,
    the ladder would say so. None can, and asserting it keeps a future edit from
    quietly promoting one."""
    c = census()
    for p in c.placements:
        assert p.verdict in ("refuted", "unreadable", "completion_sufficient",
                             "unexplained"), p.verdict
        assert (p.stopped_at, p.settles) != ("efficacy", "settles the case outright") \
            or p.verdict == "unexplained"


def test_every_rung_has_a_cost_and_a_scope():
    """The cost column is derived from the rung rather than typed per row, which is how
    a table drifts when it is maintained by hand."""
    for rung in Rung:
        assert rung in RUNG_COST
        cost, settles = RUNG_COST[rung]
        assert cost and settles


def test_a_refutation_incurs_no_run():
    """The point of the ordering: a system that can be settled by reading is settled
    without spending anything, and the table says so in the cost column."""
    for p in census().placements:
        if p.verdict == "refuted" and p.stopped_at == "reachability":
            assert p.cost == "read the code"
            assert p.would_need == ""


def test_the_table_renders_with_one_row_per_placed_system():
    c = census()
    table = c.as_table()
    lines = [l for l in table.splitlines() if l and not l.startswith("-")]
    assert len(lines) == len(c.placements) + 1  # header
    for p in c.placements:
        assert p.name in table


def test_only_systems_with_both_records_are_placed():
    """A surface without a generator profile, or the reverse, cannot be placed -- and
    including it with a default would invent a reading."""
    c = census()
    names = {p.name for p in c.placements}
    assert "HarnessGrad-style two-mode platform" not in names, (
        "the reference point has a surface but no generator profile; placing it would "
        "mean grading a system that was never run"
    )
