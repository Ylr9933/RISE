from __future__ import annotations

import pytest

from rsimem.campaign.acceptance import AcceptanceDecision, M1NoHeadroom, NoGate, UpdateEvidence

from experiments.analysis.acceptance_replay import ReplicateRecord, replay


def _record(family: str, replicate: int, *, signature: str = "skill",
            baseline: float = 0.5, delta: float = 0.1, updated: bool = True) -> ReplicateRecord:
    return ReplicateRecord(
        family_id=family, replicate=replicate, signature=signature,
        baseline_score=baseline, observed_delta=delta, updated=updated,
    )


def test_no_gate_reproduces_the_actual_total() -> None:
    records = [_record("F1", 1, delta=0.2), _record("F1", 2, delta=-0.1), _record("F2", 1, delta=0.0)]
    report = replay(records, NoGate(), tolerance=0.01)
    assert report.decisions["accepted"] == 3
    assert report.decisions["reverted"] == 0
    assert report.totals["change"] == 0.0
    assert report.totals["actual_total_delta"] == report.totals["counterfactual_total_delta"]


def test_non_updated_records_are_not_decided() -> None:
    records = [_record("F1", 1, delta=0.2), _record("F1", 2, delta=0.0, updated=False)]
    report = replay(records, NoGate())
    assert report.decisions["decided"] == 1


def test_m1_reverts_saturated_baselines_and_never_touches_a_beneficial_update() -> None:
    records = [
        _record("F1", 1, baseline=1.0, delta=-0.4),   # saturated and harmful -> caught
        _record("F1", 2, baseline=1.0, delta=0.0),    # saturated, no change -> reverted
        _record("F2", 1, baseline=0.5, delta=0.3),    # headroom -> kept
    ]
    report = replay(records, M1NoHeadroom(), tolerance=0.01)
    assert report.decisions["reverted"] == 2
    assert report.decisions["reverted_caught_harmful"] == 1
    assert report.decisions["reverted_false_kill"] == 0
    assert report.totals["actual_total_delta"] == pytest.approx(-0.1)
    assert report.totals["counterfactual_total_delta"] == pytest.approx(0.3)
    assert report.totals["change"] == pytest.approx(0.4)


def test_outcome_labels_follow_the_tolerance() -> None:
    records = [_record("F1", 1, delta=0.05), _record("F1", 2, delta=-0.05)]
    loose = replay(records, NoGate(), tolerance=0.1)
    assert loose.decisions["accepted_neutral"] == 2
    tight = replay(records, NoGate(), tolerance=0.01)
    assert tight.decisions["accepted_beneficial"] == 1
    assert tight.decisions["accepted_harmful"] == 1


class _SpyRule:
    """Records the evidence it was shown, then accepts everything."""

    name = "spy"
    uses_candidate_outcome = False

    def __init__(self) -> None:
        self.seen: list[UpdateEvidence] = []

    def decide(self, evidence: UpdateEvidence) -> AcceptanceDecision:
        self.seen.append(evidence)
        return AcceptanceDecision(True, self.name, "accepted")


def test_history_is_leave_one_out_so_a_rule_never_sees_its_own_outcome() -> None:
    records = [
        _record("F1", 1, signature="skill", delta=0.5),
        _record("F1", 2, signature="skill", delta=-0.3),
        _record("F1", 3, signature="skill", delta=0.1),
    ]
    spy = _SpyRule()
    replay(records, spy)
    assert len(spy.seen) == 3
    own_deltas = {0.5, -0.3, 0.1}
    for evidence in spy.seen:
        assert len(evidence.history) == 2
        # the history must be the other two deltas, never this record's own
        assert set(evidence.history) <= own_deltas
        assert len(set(evidence.history)) == 2


def test_history_does_not_cross_signatures() -> None:
    records = [
        _record("F1", 1, signature="skill", delta=0.5),
        _record("F2", 1, signature="memory", delta=0.2),
    ]
    spy = _SpyRule()
    replay(records, spy)
    assert all(evidence.history == () for evidence in spy.seen)


def test_per_signature_breakdown_is_reported() -> None:
    records = [
        _record("F1", 1, signature="skill", baseline=1.0, delta=-0.2),
        _record("F2", 1, signature="memory", baseline=0.3, delta=0.4),
    ]
    report = replay(records, M1NoHeadroom())
    assert set(report.per_signature) == {"skill", "memory"}
    assert report.per_signature["skill"]["reverted"] == 1
    assert report.per_signature["skill"]["change"] == 0.2
    assert report.per_signature["memory"]["reverted"] == 0
