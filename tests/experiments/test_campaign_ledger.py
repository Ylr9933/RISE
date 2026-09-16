"""The campaign ledger records the update process, and refuses task material."""

from __future__ import annotations

import json

import pytest

from rsimem.campaign.ledger import CampaignLedger, ResourceSample, UpdateAttempt


def _attempt(**over: object) -> UpdateAttempt:
    base: dict[str, object] = dict(
        attempt_key=("extraction", "replace-rule", "ava-preference"),
        signature={"surface": "memory", "baseline_bucket": "low"},
        parent_policy_version="policy.parent",
        candidate_policy_version="policy.child",
        decision="accepted",
        decision_evidence={"outcome_delta": 0.12, "lcb": 0.01},
        run_id="run-1",
        episode_id="ep-1",
        evidence_plane="pure_process",
        cost=ResourceSample(input_tokens=1200, output_tokens=80, wall_seconds=9.5, provider_calls=1),
    )
    base.update(over)
    return UpdateAttempt(**base)  # type: ignore[arg-type]


def test_round_trips_and_replays(tmp_path) -> None:
    ledger = CampaignLedger(tmp_path / "ledger.jsonl")
    first = _attempt()
    ledger.record(first)
    ledger.record(_attempt(attempt_key=("extraction", "add-rule", "b"),
                           decision="rejected", candidate_policy_version=None))
    attempts = ledger.attempts()
    assert [a.decision for a in attempts] == ["accepted", "rejected"]
    assert attempts[0].attempt_id == first.attempt_id
    assert attempts[0].cost == first.cost


def test_file_is_one_json_object_per_line(tmp_path) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = CampaignLedger(path)
    ledger.record(_attempt())
    ledger.record(_attempt(attempt_key=("extraction", "add-rule", "b"), decision="abstained",
                           candidate_policy_version=None))
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert all(json.loads(line)["kind"] == "attempt" for line in lines)


def test_blocked_keys_are_everything_not_accepted(tmp_path) -> None:
    ledger = CampaignLedger(tmp_path / "l.jsonl")
    accepted = ("extraction", "replace-rule", "ava-preference")
    rejected = ("extraction", "add-rule", "b")
    abstained = ("retrieval", "retune-k", "c")
    ledger.record(_attempt())
    ledger.record(_attempt(attempt_key=rejected, decision="rejected", candidate_policy_version=None))
    ledger.record(_attempt(attempt_key=abstained, decision="abstained", candidate_policy_version=None))
    blocked = ledger.blocked_attempt_keys()
    assert rejected in blocked and abstained in blocked and accepted not in blocked


def test_recent_returns_the_tail(tmp_path) -> None:
    ledger = CampaignLedger(tmp_path / "l.jsonl")
    for i in range(5):
        ledger.record(_attempt(attempt_key=("extraction", "add-rule", f"t{i}")))
    assert [a.attempt_key[2] for a in ledger.recent(2)] == ["t3", "t4"]
    with pytest.raises(ValueError, match="positive count"):
        ledger.recent(0)


def test_resolution_backfills_and_unresolved_stay_absent(tmp_path) -> None:
    ledger = CampaignLedger(tmp_path / "l.jsonl")
    resolved = ("extraction", "replace-rule", "ava-preference")
    pending = ("extraction", "add-rule", "b")
    sig = {"surface": "memory", "baseline_bucket": "low"}
    ledger.record(_attempt())
    ledger.record(_attempt(attempt_key=pending, signature=sig,
                           candidate_policy_version=None, decision="rejected"))
    ledger.resolve(resolved, 0.25)
    deltas = ledger.observed_deltas_for(sig)
    assert deltas == (0.25,)
    # the unresolved attempt must not read as a measured zero
    assert all(a.observed_delta is not None for a in ledger.attempts() if a.attempt_key == resolved)
    assert [a.observed_delta for a in ledger.attempts() if a.attempt_key == pending] == [None]


def test_task_material_is_refused_closed(tmp_path) -> None:
    ledger = CampaignLedger(tmp_path / "l.jsonl")
    for bad in ({"task_score": 1.0}, {"nested": {"gold_answer": "x"}}):
        with pytest.raises(ValueError, match="forbidden field"):
            ledger.record(_attempt(signature=bad, decision="abstained", candidate_policy_version=None))
    assert not (tmp_path / "l.jsonl").exists()


def test_accepted_attempt_must_name_its_candidate(tmp_path) -> None:
    with pytest.raises(ValueError, match="must name the candidate"):
        _attempt(candidate_policy_version=None)


def test_unmeasured_cost_is_not_zero() -> None:
    sample = ResourceSample()
    assert sample.measured is False
    assert sample.payload()["input_tokens"] is None
    assert ResourceSample(input_tokens=0).measured is True


def test_attempt_key_shape_is_enforced() -> None:
    with pytest.raises(ValueError, match="triple"):
        _attempt(attempt_key=("only", "two"))
    with pytest.raises(ValueError, match="triple"):
        _attempt(attempt_key=("a", "b", ""))
