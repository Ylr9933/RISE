"""The submission report: place a system, then name what would move it.

The report answers one question in one direction -- given what you have, what may you
claim -- and the second answer is more useful than the first. These tests pin that the
placement follows the evidence rather than the system's reputation, and that a
structural ceiling is never presented as a missing number.
"""
from __future__ import annotations

from rise.measure.discriminators import Layer, Surface, by_name as surface_of
from rise.measure.generator import by_name as gen_of
from rise.measure.headroom import HARNESSX_TABLE4, fit
from rise.report.submission import Submission, analyse


def _wide(name: str = "s") -> Surface:
    return Surface(name=name, editable=(Layer.PRODUCT, Layer.GENERATOR))


def _narrow(name: str = "s") -> Surface:
    return Surface(name=name, editable=(Layer.PRODUCT,))


def test_rung_one_is_the_default_and_it_is_not_a_grade():
    """A submission that supplies only a paper and a checkout lands at mutation. That
    is where five of the six recorded systems in this field sit, and saying so in one
    command is the deliverable rather than a failure."""
    r = analyse(Submission(name="x", surface=surface_of("RRSI"),
                           generator=gen_of("RRSI"), edits_itself=True))
    assert r.placed_at == "mutation"
    assert "no measurement attributes" in r.placed_because


def test_structural_exclusion_is_reported_as_a_change_not_a_gap():
    """The distinction that keeps the report from sending someone to measure something
    that cannot help. A surface that stops short of the generator is not a missing
    number; it is a change to the system."""
    r = analyse(Submission(name="x", surface=surface_of("RRSI"), edits_itself=True))
    assert any("NOT an evidence gap" in m for m in r.missing)
    assert "make the generator editable" in r.cost_to_advance


def test_supplied_evidence_is_not_listed_as_missing():
    """An earlier version listed 'whether any edit touches the system's own files' as
    missing even when the submission supplied it. A report that counts satisfied
    requirements as gaps cannot be trusted about the real ones."""
    r = analyse(Submission(name="x", surface=_wide(), edits_itself=True))
    assert not any("whether any edit touches" in m for m in r.missing)
    assert any("leave-one-out" in m for m in r.missing)


def test_the_placement_follows_the_evidence_up_the_ladder():
    kw = dict(name="x", surface=_wide(), edits_itself=True)
    assert analyse(Submission(**kw)).placed_at == "mutation"
    assert analyse(Submission(**kw, edit_caused_gain=True)).placed_at == "attribution"
    assert analyse(Submission(**kw, edit_caused_gain=True,
                              gain_from_own_prior=True)).placed_at == "self_attribution"


def test_a_strong_headroom_fit_is_surfaced_as_supporting_completion():
    """The fit does not change the placement -- it is not evidence of any claim -- but
    it is reported, because it says completion is a sufficient reading of the gain."""
    alf = fit([o for o in HARNESSX_TABLE4 if o.suite == "ALFWorld"])
    r = analyse(Submission(name="x", surface=surface_of("HarnessX"), headroom=alf))
    assert any("completion is a sufficient reading" in c for c in r.caveats)
    assert r.structural["headroom r-squared"] > 0.9


def test_a_submission_with_no_self_modification_is_placed_at_none():
    r = analyse(Submission(name="x", edits_itself=False))
    assert r.placed_at == "none"
    assert "does not report self-modification" in r.placed_because


def test_missing_surface_is_reported_rather_than_assumed():
    r = analyse(Submission(name="x", edits_itself=True))
    assert any("no editable surface supplied" in c for c in r.caveats)
    assert r.placed_at == "mutation"


def test_the_render_leads_with_the_position_and_shows_the_cost():
    """A verdict without its price reads as a grade; with the price it reads as a
    position on a ladder."""
    r = analyse(Submission(name="demo", surface=_wide(), edits_itself=True))
    text = r.render()
    assert "strongest supported claim" in text
    assert "cost to advance" in text
    assert "demo" in text


def test_the_report_is_serialisable():
    r = analyse(Submission(name="x", surface=_wide(), edits_itself=True))
    d = r.as_dict()
    assert set(d) >= {"name", "placed_at", "placed_because", "missing",
                      "cost_to_advance", "structural", "caveats"}


def test_the_structural_reading_separates_adaptive_from_writable():
    """RRSI's case, and the reason the binary was too coarse: it reads its own history
    and cannot rewrite the rules it reads it by."""
    r = analyse(Submission(name="RRSI", surface=surface_of("RRSI"),
                           generator=gen_of("RRSI"), edits_itself=True))
    assert r.structural["adaptive (reads own history)"] is True
    assert r.structural["writable (may rewrite itself)"] is False
