"""The ladder: cheap rungs first, and each settles as much as it can.

The property under test is that a rung which settles the question makes the ones above
it unnecessary -- spending a run to learn what a file already said is the failure the
ordering exists to prevent.
"""
from __future__ import annotations

from rise.measure.compounding import (
    COMPLETION_WORLD,
    IMPROVEMENT_WORLD,
    RunRecord,
    analyse as analyse_compounding,
)
from rise.measure.headroom import HARNESSX_TABLE4, Observation, fit
from rise.measure.ladder import Outcome, Rung, evaluate
from rise.measure.discriminators import Surface, Layer
from rise.measure.efficacy import Proposal, analyse as analyse_efficacy


def _surface(reaches_generator: bool) -> Surface:
    editable = ((Layer.PRODUCT, Layer.GENERATOR) if reaches_generator
                else (Layer.PRODUCT,))
    return Surface(name="fixture", editable=editable)


def _completion_world(n: int = 10):
    out, s = [], 50.0
    for t in range(n):
        s += max(0.0, 3.0 - 0.35 * t)
        out.append(Proposal(t, s, 178, True))
    return analyse_efficacy(out)


def _search_world(n: int = 10):
    out, s = [], 50.0
    for t in range(n):
        s += 0.4 * t
        out.append(Proposal(t, s, 178, True))
    return analyse_efficacy(out)


def _perfect_headroom(n: int = 6):
    return fit([Observation("X", f"S{i}", "m", b, 100.0, "fixture")
                for i, b in enumerate(range(10, 10 + 10 * n, 10))])


def test_a_narrow_surface_is_refuted_at_the_first_rung():
    """Structure settles it, so no run is spent -- and the verdict says which rung
    stopped it, because that is what makes the cost of the claim visible."""
    v = evaluate(surface=_surface(False), headroom=_perfect_headroom(),
                 efficacy=_search_world())
    assert v.outcome is Outcome.REFUTED
    assert v.stopped_at is Rung.REACHABILITY
    assert v.refuted


def test_a_wide_surface_is_not_refuted_but_is_not_vindicated_either():
    """Reaching the generator makes improvement *possible*, not established, and the
    ladder must not confuse the two."""
    v = evaluate(surface=_surface(True), headroom=_perfect_headroom(),
                 efficacy=_completion_world())
    assert not v.refuted
    assert v.outcome is Outcome.COMPLETION_SUFFICIENT
    assert v.stopped_at is Rung.HEADROOM


def test_a_strong_headroom_fit_stops_at_the_second_rung():
    v = evaluate(headroom=_perfect_headroom(), efficacy=_search_world())
    assert v.outcome is Outcome.COMPLETION_SUFFICIENT
    assert v.stopped_at is Rung.HEADROOM
    assert v.next_rung is Rung.EFFICACY


def test_only_the_third_rung_can_produce_an_unexplained_verdict():
    """And 'unexplained' is not 'self-improvement'. The type name is chosen so the
    weaker claim cannot be read as the stronger one in a summary table."""
    v = evaluate(surface=_surface(True), efficacy=_search_world())
    assert v.outcome is Outcome.UNEXPLAINED
    assert v.stopped_at is Rung.EFFICACY
    assert "self-improvement" not in v.reasoning.lower().replace(
        "not evidence of self-improvement", "")


def test_a_flat_search_with_a_rising_score_reads_as_completion():
    v = evaluate(surface=_surface(True), efficacy=_completion_world())
    assert v.outcome is Outcome.COMPLETION_SUFFICIENT
    assert "does not improve" in v.reasoning


def test_a_source_exhausted_verdict_refutes_at_the_third_rung():
    """Carry-over is a *necessary* condition, so its absence settles the question
    without analysing any efficacy trajectory -- which is what puts compounding below
    efficacy in the ladder and is the whole reason it is worth measuring."""
    r = analyse_compounding(*COMPLETION_WORLD.arms())
    v = evaluate(surface=_surface(True), compounding=r, efficacy=_search_world())
    assert v.outcome is Outcome.REFUTED
    assert v.stopped_at is Rung.COMPOUNDING


def test_carry_over_does_not_settle_anything_because_it_is_not_sufficient():
    """A carry-over verdict is evidence and not a conclusion: a method can carry a
    longer list of memorised tricks. The ladder must therefore continue to efficacy
    rather than stopping at a positive."""
    r = analyse_compounding(*IMPROVEMENT_WORLD.arms())
    v = evaluate(surface=_surface(True), compounding=r, efficacy=_search_world())
    assert v.stopped_at is Rung.EFFICACY
    assert v.outcome is Outcome.UNEXPLAINED


def test_compounding_evidence_travels_with_an_efficacy_verdict():
    """A verdict reached at the last rung should still show what the cheaper rungs
    found, or a reader cannot tell whether they were run."""
    r = analyse_compounding(*IMPROVEMENT_WORLD.arms())
    v = evaluate(surface=_surface(True), compounding=r, efficacy=_search_world())
    assert v.as_dict()["evidence"]["compounding"]["verdict"] == "carries_over"


def test_a_void_compounding_comparison_is_unreadable_not_a_refutation():
    """No gain in the full-budget run means there is no source to exhaust. Reporting
    that as 'no carry-over' would turn a void experiment into a finding."""
    void = analyse_compounding(
        RunRecord("full", 50.0, 50.0, 1000),
        RunRecord("inherited", 50.0, 50.0, 1000, carried_state=True),
        RunRecord("fresh", 50.0, 50.0, 1000))
    v = evaluate(surface=_surface(True), compounding=void)
    assert v.outcome is Outcome.UNREADABLE
    assert "void rather than negative" in v.reasoning


def test_missing_evidence_is_unreadable_not_unexplained():
    """The distinction that keeps the ladder honest: no evidence is not the same as
    evidence that did not fit, and reporting them alike would turn every unimplemented
    measurement into a finding."""
    v = evaluate()
    assert v.outcome is Outcome.UNREADABLE
    assert v.stopped_at is None
    assert v.next_rung is Rung.REACHABILITY
    assert "absence of evidence" in v.reasoning


def test_partial_evidence_names_the_rung_that_is_missing():
    v = evaluate(surface=_surface(True))
    assert v.outcome is Outcome.UNREADABLE
    assert v.next_rung is Rung.HEADROOM
    assert "headroom" in v.reasoning


def test_a_two_point_headroom_sample_does_not_earn_a_verdict():
    """Two points cannot give a slope, so the rung passes through rather than
    reporting a fit it does not have."""
    thin = fit([Observation("X", "S", "a", 20.0, 40.0, "f"),
                Observation("X", "S", "b", 80.0, 90.0, "f")])
    v = evaluate(headroom=thin, efficacy=_search_world())
    assert v.stopped_at is Rung.EFFICACY


def test_a_short_efficacy_series_does_not_earn_a_verdict():
    short = analyse_efficacy([Proposal(t, 50.0 + t, 100, True) for t in range(3)])
    v = evaluate(surface=_surface(True), efficacy=short)
    assert v.outcome is Outcome.UNREADABLE


def test_the_verdict_carries_its_evidence():
    """A verdict without the numbers behind it cannot be argued with, only believed."""
    v = evaluate(headroom=_perfect_headroom())
    assert v.as_dict()["evidence"]["r_squared"] > 0.9
    assert v.as_dict()["stopped_at"] == "headroom"


def test_the_known_systems_mostly_die_at_the_first_rung():
    """The ladder's payoff on the recorded field, as an assertion rather than a claim
    in prose."""
    from rise.measure.discriminators import KNOWN_SURFACES
    verdicts = {s.name: evaluate(surface=s) for s in KNOWN_SURFACES}
    refuted = [n for n, v in verdicts.items() if v.refuted]
    assert len(refuted) == 5, f"expected five structural refutations, got {refuted}"
    assert "RRSI" in refuted and "HarnessX" in refuted
