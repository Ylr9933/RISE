"""The update-process channel: a window honestly reported, and absence refused.

This channel is the one our claim rests on -- a memory system can only improve its own
update operator if that operator's input contains its own earlier updates -- so the two
tests that matter most here are that a bounded window *says* it is bounded, and that a
consumer declaring the channel gets a refusal rather than an empty record.
"""

from __future__ import annotations

import json

import pytest

from rsimem.campaign.ledger import CampaignLedger, ResourceSample, UpdateAttempt
from rsimem.memory.update_process_memory import (
    DEFAULT_WINDOW,
    UpdateProcessAttempt,
    UpdateProcessHistory,
    UpdateProcessRequirement,
    UpdateProcessStarved,
    build_update_process_memory,
)

_KEY = ("ORGANIZATION", "add_card", "cluster.1")


def _attempt(
    *,
    key: tuple[str, str, str] = _KEY,
    decision: str = "accepted",
    delta: float | None = None,
    parent: str = "M0",
    candidate: str | None = "M1",
    cost: ResourceSample | None = None,
) -> UpdateAttempt:
    return UpdateAttempt(
        attempt_key=key,
        signature={"system": "fixture", "component": key[0]},
        parent_policy_version=parent,
        candidate_policy_version=candidate,
        decision=decision,  # type: ignore[arg-type]
        decision_evidence={"net": 1.5, "n_improved": 3.0},
        run_id="run.update-process",
        episode_id="round-1",
        evidence_plane="benchmark_audit",
        cost=cost or ResourceSample(),
        observed_delta=delta,
    )


def _ledger(tmp_path, *attempts: UpdateAttempt) -> CampaignLedger:
    ledger = CampaignLedger(tmp_path / "campaign.jsonl")
    for attempt in attempts:
        ledger.record(attempt)
    return ledger


# -- the record ----------------------------------------------------------------


def test_an_empty_ledger_builds_an_empty_record(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path))
    assert history.is_empty and history.total_attempts == 0
    assert history.truncated is False


def test_the_record_carries_the_decisions_and_the_gate_numbers(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path, _attempt(delta=2.0)))
    row = history.attempts[0]
    assert row.attempt_key == _KEY and row.decision == "accepted"
    assert dict(row.decision_evidence) == {"net": 1.5, "n_improved": 3.0}
    assert row.observed_delta == 2.0 and row.resolved is True
    assert dict(history.decisions()) == {"accepted": 1}
    assert history.resolved_attempts() == (row,)


def test_an_unresolved_attempt_is_not_a_zero_effect(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path, _attempt(delta=None)))
    assert history.attempts[0].observed_delta is None
    assert history.attempts[0].resolved is False
    assert history.resolved_attempts() == ()
    assert history.to_payload()["resolved_count"] == 0


def test_the_blocked_set_is_everything_not_accepted(tmp_path) -> None:
    history = build_update_process_memory(
        _ledger(
            tmp_path,
            _attempt(key=("ORGANIZATION", "add_card", "c1"), decision="accepted"),
            _attempt(
                key=("RETRIEVAL", "raise_top_k", "c2"),
                decision="rejected",
                candidate=None,
            ),
            _attempt(key=("USE", "set_checker", "c3"), decision="abstained", candidate=None),
        )
    )
    assert history.blocked_keys == (
        ("RETRIEVAL", "raise_top_k", "c2"),
        ("USE", "set_checker", "c3"),
    )


def test_the_cost_of_each_attempt_travels_with_it(tmp_path) -> None:
    history = build_update_process_memory(
        _ledger(
            tmp_path,
            _attempt(cost=ResourceSample(input_tokens=11, wall_seconds=1.5)),
        )
    )
    assert history.attempts[0].to_payload()["cost"] == {
        "input_tokens": 11,
        "output_tokens": None,
        "wall_seconds": 1.5,
        "provider_calls": None,
    }


# -- a window is reported as a window -----------------------------------------


def test_a_truncated_window_says_so_and_keeps_the_most_recent(tmp_path) -> None:
    attempts = [
        _attempt(
            key=("ORGANIZATION", f"action{i}", "c"),
            parent=f"M{i}",
            candidate=f"M{i + 1}",
        )
        for i in range(5)
    ]
    history = build_update_process_memory(_ledger(tmp_path, *attempts), window=2)
    assert len(history.attempts) == 2
    assert history.total_attempts == 5
    assert history.truncated is True
    assert [row.attempt_key[1] for row in history.attempts] == ["action3", "action4"]
    payload = history.to_payload()
    assert payload["truncated"] is True and payload["total_attempts"] == 5
    assert payload["window"] == 2


def test_an_exactly_sized_record_is_not_reported_as_truncated(tmp_path) -> None:
    history = build_update_process_memory(
        _ledger(tmp_path, _attempt(), _attempt(key=("USE", "b", "c"))), window=2
    )
    assert history.truncated is False and history.to_payload()["window"] == 2


def test_the_default_window_matches_the_record_this_replaces() -> None:
    assert DEFAULT_WINDOW == 12


# -- fail-closed ---------------------------------------------------------------


def test_an_empty_record_is_starved_for_every_requirement(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path))
    for requirement in UpdateProcessRequirement:
        with pytest.raises(UpdateProcessStarved) as excinfo:
            history.require({requirement})
        assert requirement.value in excinfo.value.missing
        assert "no update attempts" in str(excinfo.value)


def test_requiring_nothing_never_raises(tmp_path) -> None:
    assert build_update_process_memory(_ledger(tmp_path)).require(()) is not None


def test_resolutions_are_starved_when_nothing_was_measured(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path, _attempt(delta=None)))
    with pytest.raises(UpdateProcessStarved) as excinfo:
        history.require({UpdateProcessRequirement.RESOLUTIONS})
    assert excinfo.value.missing == (UpdateProcessRequirement.RESOLUTIONS.value,)


def test_blocked_is_starved_when_every_attempt_was_accepted(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path, _attempt(delta=1.0)))
    assert history.require({UpdateProcessRequirement.DECISIONS}) is history
    with pytest.raises(UpdateProcessStarved, match="blocked"):
        history.require({UpdateProcessRequirement.BLOCKED})


def test_a_partially_satisfied_declaration_names_only_what_is_missing(tmp_path) -> None:
    history = build_update_process_memory(
        _ledger(tmp_path, _attempt(decision="rejected", candidate=None, delta=None))
    )
    assert history.require(
        {UpdateProcessRequirement.DECISIONS, UpdateProcessRequirement.BLOCKED}
    ) is history
    with pytest.raises(UpdateProcessStarved) as excinfo:
        history.require(
            {
                UpdateProcessRequirement.DECISIONS,
                UpdateProcessRequirement.BLOCKED,
                UpdateProcessRequirement.RESOLUTIONS,
            }
        )
    assert excinfo.value.missing == (UpdateProcessRequirement.RESOLUTIONS.value,)


# -- shape and content safety --------------------------------------------------


def test_the_channel_payload_uses_the_existing_channel_shape(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path, _attempt()))
    payload = history.channel_payload()
    assert set(payload) == {"update_process_memory"}
    assert payload["update_process_memory"]["record"] == "update_process_memory"


def test_payload_round_trips_and_refuses_undeclared_fields(tmp_path) -> None:
    history = build_update_process_memory(_ledger(tmp_path, _attempt(delta=1.0)))
    payload = history.to_payload()
    assert UpdateProcessHistory.from_payload(payload).to_payload() == payload
    with pytest.raises(ValueError):
        UpdateProcessHistory.from_payload({**payload, "policy_text": "leaked"})
    row = history.attempts[0].to_payload()
    with pytest.raises(ValueError):
        UpdateProcessAttempt.from_payload({**row, "card_body": "leaked"})
    assert json.loads(json.dumps(payload)) == payload


def test_the_record_is_content_free_by_construction(tmp_path) -> None:
    """No policy text, and no free-form metadata can enter: the keys are closed."""

    history = build_update_process_memory(_ledger(tmp_path, _attempt(delta=1.0)))
    assert set(history.to_payload()) == {
        "schema_version", "record", "window", "total_attempts", "truncated",
        "blocked_keys", "decisions", "resolved_count", "attempts",
    }


def test_a_boolean_is_not_evidence(tmp_path) -> None:
    with pytest.raises(TypeError, match="not boolean"):
        UpdateProcessAttempt(
            attempt_id="a",
            attempt_key=_KEY,
            decision="accepted",
            parent_policy_version="M0",
            decision_evidence={"accepted": True},  # type: ignore[dict-item]
        )


def test_an_invalid_attempt_is_refused() -> None:
    with pytest.raises(ValueError, match="triple"):
        UpdateProcessAttempt(
            attempt_id="a",
            attempt_key=("only", "two"),  # type: ignore[arg-type]
            decision="accepted",
            parent_policy_version="M0",
        )
    with pytest.raises(ValueError, match="decision"):
        UpdateProcessAttempt(
            attempt_id="a", attempt_key=_KEY, decision="maybe", parent_policy_version="M0"
        )
    with pytest.raises(ValueError, match="identity"):
        UpdateProcessAttempt(
            attempt_id="", attempt_key=_KEY, decision="accepted", parent_policy_version="M0"
        )


def test_the_total_cannot_be_smaller_than_what_was_kept() -> None:
    history = UpdateProcessHistory(attempts=(), total_attempts=1, window=1)
    assert history.truncated is True
    row = UpdateProcessAttempt(
        attempt_id="a", attempt_key=_KEY, decision="accepted", parent_policy_version="M0"
    )
    with pytest.raises(ValueError, match="fewer than"):
        UpdateProcessHistory(attempts=(row,), total_attempts=0, window=12)


def test_the_window_must_be_positive(tmp_path) -> None:
    with pytest.raises(ValueError, match="positive"):
        build_update_process_memory(_ledger(tmp_path), window=0)


def test_it_reads_a_campaign_ledger_only(tmp_path) -> None:
    with pytest.raises(TypeError, match="CampaignLedger"):
        build_update_process_memory(["not", "a", "ledger"])


def test_a_resolution_backfills_into_the_record(tmp_path) -> None:
    """The record tracks the ledger: resolving later is visible on the next read."""

    ledger = _ledger(tmp_path, _attempt(delta=None))
    before = build_update_process_memory(ledger)
    assert before.resolved_attempts() == ()
    ledger.resolve(_KEY, 3.5)
    after = build_update_process_memory(ledger)
    assert after.attempts[0].observed_delta == 3.5
    assert after.require({UpdateProcessRequirement.RESOLUTIONS}) is after


def test_a_long_key_identifies_a_different_attempt() -> None:
    """Two different fix sets for one component must not share a row."""

    one = UpdateProcessAttempt(
        attempt_id="a", attempt_key=("E", "add_card", "c"), decision="rejected",
        parent_policy_version="M0",
    )
    two = UpdateProcessAttempt(
        attempt_id="b", attempt_key=("E", "add_card+edit_card", "c"), decision="rejected",
        parent_policy_version="M0",
    )
    history = UpdateProcessHistory(attempts=(one, two), total_attempts=2)
    assert len(history.blocked_keys) == 2
