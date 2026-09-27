"""The finer generator conditions: adaptive, writable, generative.

The coarse discriminator returns a binary and the binary is too coarse. RRSI adapts to
its own search history and cannot change the rules it adapts by, which is a third case
that "structurally excluded" would misreport. These tests pin the three conditions
apart and pin the reading of each recorded system to the source it came from.
"""
from __future__ import annotations

import pytest

from rise.measure.generator import PROFILES, Condition, GeneratorProfile, by_name, census


def test_the_three_conditions_are_independent():
    """Each is a separate property of the generator, and a profile can have any
    subset. Conflating them would collapse the case that motivated the module."""
    assert len(set(Condition)) == 3
    partial = GeneratorProfile(name="x", conditions=(Condition.ADAPTIVE,))
    assert partial.can_compound
    assert not partial.can_change_form
    assert partial.verdict == "adaptive_only"


def test_rrsi_is_adaptive_and_not_writable():
    """The case the coarse discriminator cannot describe, asserted so it cannot be
    quietly rounded down to 'excluded'.

    RRSI computes a stall flag from earlier rounds and excludes already-tried
    components from exploration, so its search responds to its own history. What it
    cannot do is change the table governing that response, because the table is
    outside its editable surface. Reporting it as structurally incapable of
    self-improvement overstates the evidence; reporting it as capable understates it.
    """
    rrsi = by_name("RRSI")
    assert rrsi.can_compound, "RRSI reads its own search history"
    assert not rrsi.can_change_form, "RRSI cannot rewrite its search rules"
    assert rrsi.verdict == "partially_capable"


def test_hyperagents_is_the_only_structurally_capable_system():
    capable = [p.name for p in PROFILES if p.verdict == "structurally_capable"]
    assert capable == ["HyperAgents"], capable


def test_no_system_meets_all_three_without_a_stated_limitation():
    """HyperAgents meets the three conditions this module models and still reports a
    fixed evaluation protocol. That is not a contradiction -- it is a layer the module
    does not score -- and the profile says so rather than leaving the reader to notice."""
    h = by_name("HyperAgents")
    assert h.conditions == (Condition.ADAPTIVE, Condition.WRITABLE,
                            Condition.GENERATIVE)
    assert "evaluation" in h.note.lower() or "Limitations" in h.source


def test_every_profile_names_where_its_reading_came_from():
    """These are claims about code or about a paper's own words. An entry without a
    source would be an unsourced grade, and a wrong entry mis-grades every downstream
    verdict."""
    for p in PROFILES:
        assert p.source, f"{p.name}: no source"
        assert len(p.source.split()) >= 8, f"{p.name}: source is too thin to check"


def test_the_census_surfaces_the_adaptive_only_class():
    c = census()
    assert c["adaptive_only"] == ["RRSI"]
    assert c["writable"] == ["HyperAgents"]
    assert len(c["fixed"]) == 4


def test_withholding_a_condition_is_preferred_to_assuming_it():
    """Meta-Harness's proposer can read prior artifacts, and whether it conditions on
    its own *search* history rather than on task outcomes is not fixed by the paper.
    The profile withholds ADAPTIVE rather than inferring it, because inferring a
    capability from a phrase is how a structural census stops being structural."""
    mh = by_name("Meta-Harness")
    assert mh.can_generate_novel
    assert not mh.can_compound
    assert "withheld" in mh.note or "not stated" in mh.note


def test_an_unknown_profile_raises_rather_than_returning_a_default():
    with pytest.raises(KeyError):
        by_name("no such system")


def test_the_coarse_and_fine_censuses_agree_where_they_overlap():
    """A system the fine profile calls writable must not be one the coarse census
    excludes, or the two modules contradict each other in the same report."""
    from rise.measure.discriminators import by_name as coarse
    for p in PROFILES:
        surface = None
        try:
            surface = coarse(p.name)
        except KeyError:
            continue
        if p.can_change_form:
            assert surface.admits_generative_edit, (
                f"{p.name}: the generator profile says writable, the surface census "
                "says the generator is out of reach"
            )
