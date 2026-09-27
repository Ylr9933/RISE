"""The reframing, and the read-out it licenses.

The residual cannot separate the two readings even in principle, because a harness
mechanism is by construction inside the generative capacity of the model that produced
it. These tests pin what replaces it and, importantly, what each outcome does *not*
license.
"""
from __future__ import annotations

import pytest

from rise.measure.prior import LICENSES, WORLDS, read_outcome


def test_the_two_worlds_differ_in_exactly_one_thing():
    """A manipulation with two differences measures neither."""
    a, b = WORLDS
    assert a.generator_may_read_mechanism
    assert not b.generator_may_read_mechanism
    assert len({w.name for w in WORLDS}) == 2


def test_producing_it_while_withheld_means_it_was_already_in_the_prior():
    assert read_outcome(a_produced=True, b_produced=True) == "inside_prior"


def test_needing_the_reading_is_completion_by_definition():
    """If the generator can only produce the mechanism when it is shown it, the
    mechanism came from being shown it -- which is the definition of completion."""
    assert read_outcome(a_produced=True, b_produced=False) == "from_reading_completion"


def test_neither_reaching_it_is_the_informative_outcome():
    """And it is invisible to a score-curve reading: both worlds score low, and the
    difference is whether any proposal aimed at the gap."""
    assert read_outcome(a_produced=False, b_produced=False) == "outside_reach"
    assert "invisible" in LICENSES["outside_reach"]


def test_the_impossible_combination_is_flagged_rather_than_scored():
    """The withheld world produced it and the full-reading world did not. That cannot
    happen if the worlds differ only in the manipulation, so it is a void run rather
    than a fourth outcome."""
    assert read_outcome(a_produced=False, b_produced=True) == "inconsistent"
    assert "void" in LICENSES["inconsistent"]


def test_every_outcome_states_what_it_does_not_license():
    """The asymmetry is the content of the module: only one outcome bears on whether
    the machinery changed, and it is not the one a score curve can show."""
    for key in ("inside_prior", "from_reading_completion", "outside_reach",
                "inconsistent"):
        assert key in LICENSES
        assert LICENSES[key], f"{key}: no statement of what it licenses"


def test_the_inside_prior_outcome_is_not_a_self_improvement_claim():
    """A generator drawing on its own prior may be completing or improving, and this
    manipulation cannot tell which -- it only says where the mechanism came from."""
    assert "says nothing about whether it changed" in LICENSES["inside_prior"]


def test_the_manipulation_is_distinct_from_the_preregistered_design():
    """They are complementary, not alternative: this one probes prior membership and
    the registered design probes reachability. Conflating them would run one and claim
    the other."""
    from rise.probe.design import ARMS
    assert len(ARMS) == 2
    world_names = {w.name for w in WORLDS}
    arm_names = {a.name for a in ARMS}
    assert not (world_names & arm_names), (
        "the prior-probe worlds and the registered arms must not share names; they are "
        "different manipulations"
    )
