"""The proposal-efficacy signature: does the search improve, or only the harness?

The discriminator exists because a rising score curve is consistent with both
readings. These tests pin the two synthetic worlds that the score curve cannot tell
apart, and check that the analysis keeps them apart.
"""
from __future__ import annotations

import pytest

from rise.measure.efficacy import Proposal, analyse, from_history


def _completion_world(rounds: int = 10, trials: int = 178) -> list[Proposal]:
    """Gains that shrink as the easy fixes get used up; the search never improves.

    A fixed recipe applied to a harness with a finite set of gaps: each round finds
    a real improvement, and each finds less than the last because the obvious things
    were done first.
    """
    out, score = [], 50.0
    for t in range(rounds):
        score += max(0.0, 3.0 - 0.35 * t)
        out.append(Proposal(round_index=t, score=score, trials=trials,
                            accepted=True, component="prompt"))
    return out


def _improving_search_world(rounds: int = 10, trials: int = 178) -> list[Proposal]:
    """Gains that grow because the search itself is getting better."""
    out, score = [], 50.0
    for t in range(rounds):
        score += 0.4 * t
        out.append(Proposal(round_index=t, score=score, trials=trials,
                            accepted=True, component="prompt"))
    return out


def test_both_worlds_show_a_rising_score_curve():
    """The reason the discriminator is needed at all.

    Completion and search-improvement both produce a rising score, so the paper's
    usual figure cannot separate them. If this ever stopped being true the rest of
    the module would be unnecessary.
    """
    a = analyse(_completion_world())
    b = analyse(_improving_search_world())
    assert a.score_rises and b.score_rises
    assert a.score_slope > 0 and b.score_slope > 0


def test_the_two_worlds_get_different_signatures():
    """The discriminator's whole claim, on worlds where the answer is known."""
    assert analyse(_completion_world()).signature == "completion_like"
    assert analyse(_improving_search_world()).signature == "search_improves"


def test_efficacy_is_per_trial_so_the_same_gain_costs_differently():
    """The same absolute gains must read as a weaker search when they cost more.

    Asserted on the efficacy *magnitude*, not on the slope. The slope is against the
    round index, so scaling every round's cost by the same factor leaves the shape
    unchanged -- an earlier version of this test compared slopes and passed for the
    wrong reason. What per-trial normalisation is for is comparing methods that spend
    differently, and that shows up in the level.
    """
    def world(trials: int) -> list[Proposal]:
        return [Proposal(round_index=t, score=60.0 + t, trials=trials, accepted=True)
                for t in range(6)]

    cheap, dear = world(20), world(2000)
    a, b = analyse(cheap), analyse(dear)
    assert sum(a.efficacy) > sum(b.efficacy) * 50, (
        "a hundred-fold cost for the same gain must read as a hundred-fold weaker"
    )
    # Shape is cost-invariant, which is the property that makes the normalisation
    # safe: it changes the level, not the verdict.
    assert a.signature == b.signature
    assert any("varies between rounds" in c for c in analyse(cheap + dear).caveats)


def test_a_round_that_cost_nothing_does_not_dominate():
    """Zero trials yields zero efficacy rather than infinity."""
    p = Proposal(round_index=0, score=100.0, trials=0, accepted=True)
    assert p.efficacy(previous_score=0.0) == 0.0


def test_improving_search_without_gain_is_its_own_signature():
    """A search that gets better while the score does not is not a failure of the
    discriminator; it is a case worth naming, because it says the ceiling is
    elsewhere."""
    proposals = [Proposal(round_index=t, score=50.0 + (t % 2), trials=100,
                          accepted=True) for t in range(8)]
    traj = analyse(proposals)
    assert traj.signature in ("flat", "search_improves_without_gain")


def test_too_few_rounds_is_reported_as_such_not_as_flat():
    """Three rounds cannot show a trend, and calling that 'flat' would read as
    evidence of completion. The honest answer is that it is unreadable."""
    few = [Proposal(round_index=t, score=50.0 + t, trials=100, accepted=True)
           for t in range(3)]
    traj = analyse(few)
    assert traj.signature == "insufficient_rounds"
    assert any("at least five" in c for c in traj.caveats)


def test_all_rejections_invalidates_the_reading():
    """If nothing was accepted, efficacy describes rejections, not search quality."""
    rejected = [Proposal(round_index=t, score=50.0, trials=100, accepted=False)
                for t in range(6)]
    traj = analyse(rejected)
    assert any("no proposal was accepted" in c for c in traj.caveats)


def test_an_empty_history_is_not_a_flat_signature():
    traj = analyse([])
    assert traj.rounds == 0
    assert traj.signature == "insufficient_rounds"
    assert traj.caveats


def test_history_reading_is_tolerant_and_reports_what_it_could_not_read():
    """Histories in the wild record different subsets; a partly readable log is still
    evidence, so a missing field is a gap rather than an exception."""
    records = [
        {"t": 0, "S": 0.4, "n_trials": 20, "accepted": True},
        {"t": 1, "S": 0.5, "n_trials": 20, "accepted": False},
        {"t": 2, "score": 0.6},                      # different schema
        {"t": "not an int", "S": 0.7},               # unreadable, skipped
    ]
    proposals = from_history(records)
    assert len(proposals) == 3
    assert proposals[0].trials == 20
    assert proposals[2].trials == 0
