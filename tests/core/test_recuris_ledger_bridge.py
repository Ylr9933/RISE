"""A Recuris campaign's rounds become RSIMem update attempts, or they are refused.

The refusals mirror Recuris' own ledger discipline: it writes one atomic file per event
and treats the JSONL as a derived view it can rebuild, checking the filename against the
sha256 of the event id and refusing duplicate events.  A reader that accepted a torn or
mislabelled record would let the next round's diagnosis build on it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from rsimem.campaign.ledger import CampaignLedger
from rsimem.memory_systems.recuris import (
    RecurisChange,
    RecurisLedgerIncomplete,
    RecurisRound,
    read_ledger_events,
    read_ledger_jsonl,
    record_campaign,
    resolve_against_outcomes,
)


def _record(
    round_number: int,
    outcome: str = "accepted",
    *,
    net: float | None = 1.5,
    ci: tuple[float, float] = (0.4, 2.6),
    plan: list | None = None,
    extra_verdict: dict | None = None,
    event_id: str | None = None,
) -> dict:
    verdict: dict = {"accept": outcome == "accepted"}
    if net is not None:
        verdict["net"] = net
        verdict["n_improved"] = 3
        verdict["n_regressed"] = 0
        verdict["ci"] = list(ci)
        verdict["reason"] = "net improvement, CI excludes 0"
    if extra_verdict:
        verdict.update(extra_verdict)
    return {
        "ts": "2026-09-17T00:00:00+00:00",
        "event_id": event_id or f"round:{round_number}:{outcome}",
        "round": round_number,
        "phase": "gate",
        "outcome": outcome,
        "verdict": verdict,
        "plan_bundle_sha256": "a" * 64,
        "plan_summary": plan
        if plan is not None
        else [
            {
                "cluster": f"cluster.{round_number}",
                "component": "ORGANIZATION",
                "tasks": ["t1", "t2"],
                "fixes": ["add_card"],
            }
        ],
        "ceilings": {"bootstrap_ci_low": 0.1},
    }


def _write_events(tmp_path: Path, *records: dict) -> Path:
    run_dir = tmp_path / "run"
    events = run_dir / "ledger_events"
    events.mkdir(parents=True)
    for record in records:
        digest = hashlib.sha256(record["event_id"].encode("utf-8")).hexdigest()
        (events / f"{digest}.json").write_text(
            json.dumps(record), encoding="utf-8"
        )
    return run_dir


# -- the mapping ---------------------------------------------------------------


def test_a_gated_round_becomes_one_attempt_per_planned_change(tmp_path: Path) -> None:
    run_dir = _write_events(tmp_path, _record(1))
    rounds = read_ledger_events(run_dir)
    assert len(rounds) == 1
    round_ = rounds[0]
    assert round_.version == "M1"
    assert round_.parent_version == "M0"
    assert round_.decision == "accepted"
    attempts = round_.to_attempts(run_id="run.recuris")
    assert len(attempts) == 1
    attempt = attempts[0]
    assert attempt.attempt_key == ("ORGANIZATION", "add_card", "cluster.1")
    assert attempt.parent_policy_version == "M0"
    assert attempt.candidate_policy_version == "M1"
    assert attempt.run_id == "run.recuris"
    assert attempt.episode_id == "round-1"
    assert attempt.evidence_plane == "benchmark_audit"


def test_several_clusters_are_several_bannable_attempts(tmp_path: Path) -> None:
    plan = [
        {"cluster": "c1", "component": "ORGANIZATION", "tasks": ["t1"], "fixes": ["add_card"]},
        {"cluster": "c2", "component": "RETRIEVAL", "tasks": ["t2"], "fixes": ["raise_top_k"]},
    ]
    round_ = read_ledger_events(_write_events(tmp_path, _record(2, plan=plan)))[0]
    keys = {attempt.attempt_key for attempt in round_.to_attempts(run_id="r")}
    assert keys == {("ORGANIZATION", "add_card", "c1"), ("RETRIEVAL", "raise_top_k", "c2")}


def test_a_rejected_round_names_no_candidate_version(tmp_path: Path) -> None:
    round_ = read_ledger_events(_write_events(tmp_path, _record(3, "rejected")))[0]
    assert round_.decision == "rejected"
    assert round_.to_attempts(run_id="r")[0].candidate_policy_version is None


def test_a_converged_round_is_an_abstention(tmp_path: Path) -> None:
    """It genuinely changed nothing, which is a decision and not an omission."""

    round_ = read_ledger_events(_write_events(tmp_path, _record(4, "converged")))[0]
    assert round_.decision == "abstained"
    assert round_.to_attempts(run_id="r")[0].candidate_policy_version is None


def test_the_gate_numbers_are_the_decision_evidence(tmp_path: Path) -> None:
    round_ = read_ledger_events(_write_events(tmp_path, _record(1)))[0]
    evidence = dict(round_.decision_evidence())
    assert evidence["net"] == 1.5
    assert evidence["n_improved"] == 3.0
    assert evidence["n_regressed"] == 0.0
    # A two-element CI is flattened rather than dropped...
    assert evidence["ci_low"] == 0.4 and evidence["ci_high"] == 2.6
    # ...nested ceiling numbers are namespaced...
    assert evidence["ceilings.bootstrap_ci_low"] == 0.1
    # ...and a boolean is not a quantity, nor is the gate's prose reason.
    assert "accept" not in evidence
    assert "reason" not in evidence


def test_the_signature_groups_by_component_not_by_round(tmp_path: Path) -> None:
    """Calibration pools comparable attempts, so a per-round signature would defeat it."""

    rounds = read_ledger_events(
        _write_events(tmp_path, _record(1), _record(2))
    )
    signatures = {
        json.dumps(dict(round_.to_attempts(run_id="r")[0].signature), sort_keys=True)
        for round_ in rounds
    }
    assert len(signatures) == 1
    assert dict(rounds[0].to_attempts(run_id="r")[0].signature)["component"] == "ORGANIZATION"


def test_a_two_fix_change_is_not_the_same_key_as_one_of_them(tmp_path: Path) -> None:
    """Otherwise a different fix set could reuse the first one's ban key."""

    single = RecurisChange("ORGANIZATION", "c", ("add_card",), ())
    both = RecurisChange("ORGANIZATION", "c", ("add_card", "raise_top_k"), ())
    assert single.attempt_key != both.attempt_key


def test_a_change_with_no_fixes_gets_an_explicit_noop_action() -> None:
    assert RecurisChange("ORGANIZATION", "c", (), ()).action == "noop"


# -- recording into the campaign ledger ---------------------------------------


def test_recording_writes_attempts_into_the_campaign_ledger(tmp_path: Path) -> None:
    rounds = read_ledger_events(_write_events(tmp_path, _record(1), _record(2)))
    ledger = CampaignLedger(tmp_path / "campaign.jsonl")
    ids = record_campaign(rounds, ledger=ledger, run_id="run.recuris")
    assert len(ids) == 2
    attempts = ledger.attempts()
    assert [attempt.parent_policy_version for attempt in attempts] == ["M0", "M1"]
    assert {attempt.decision for attempt in attempts} == {"accepted"}
    # An accepted attempt is not a repeat-ban; a rejected one is.
    assert ledger.blocked_attempt_keys() == frozenset()


def test_a_rejected_attempt_is_banned_and_survives_a_reload(tmp_path: Path) -> None:
    rounds = read_ledger_events(_write_events(tmp_path, _record(1, "rejected")))
    path = tmp_path / "campaign.jsonl"
    record_campaign(rounds, ledger=CampaignLedger(path), run_id="run.recuris")
    reopened = CampaignLedger(path)
    assert reopened.blocked_attempt_keys() == {
        ("ORGANIZATION", "add_card", "cluster.1")
    }


def test_the_rounds_paired_net_backfills_the_observed_delta(tmp_path: Path) -> None:
    """Recuris already measured the paired difference; discarding it would be waste."""

    rounds = read_ledger_events(_write_events(tmp_path, _record(1, net=2.5)))
    ledger = CampaignLedger(tmp_path / "campaign.jsonl")
    record_campaign(rounds, ledger=ledger, run_id="run.recuris")
    resolve_against_outcomes(rounds, ledger=ledger, run_id="run.recuris")
    attempt = ledger.attempts()[0]
    assert attempt.observed_delta == 2.5


def test_a_verdict_with_no_numbers_is_refused_even_with_ceilings(
    tmp_path: Path,
) -> None:
    """Ceilings are the configuration, not the decision's own quantities."""

    rounds = read_ledger_events(_write_events(tmp_path, _record(1, net=None)))
    assert "ceilings.bootstrap_ci_low" in rounds[0].decision_evidence()
    assert rounds[0].verdict_evidence() == {}
    with pytest.raises(RecurisLedgerIncomplete, match="no numeric gate evidence"):
        record_campaign(rounds, ledger=CampaignLedger(tmp_path / "l.jsonl"), run_id="r")


def test_a_measured_round_without_a_net_stays_unresolved(tmp_path: Path) -> None:
    """A missing measurement is not a measured no-effect."""

    record = _record(1)
    record["verdict"].pop("net")  # quantities remain (n_improved/ci), but no net
    rounds = read_ledger_events(_write_events(tmp_path, record))
    ledger = CampaignLedger(tmp_path / "campaign.jsonl")
    record_campaign(rounds, ledger=ledger, run_id="run.recuris")
    assert resolve_against_outcomes(rounds, ledger=ledger, run_id="run.recuris") == ()
    assert ledger.attempts()[0].observed_delta is None


def test_a_round_with_a_net_but_no_resolvable_key_stays_unresolved(tmp_path: Path) -> None:
    rounds = read_ledger_events(
        _write_events(tmp_path, _record(1, plan=[]))
    )
    # No planned change: refused, because an accepted round that planned nothing is
    # not a change record.
    with pytest.raises(RecurisLedgerIncomplete, match="planned no change"):
        record_campaign(rounds, ledger=CampaignLedger(tmp_path / "l.jsonl"), run_id="r")


# -- the refusals --------------------------------------------------------------


def test_a_missing_events_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecurisLedgerIncomplete, match="directory is absent"):
        read_ledger_events(tmp_path)


def test_a_filename_that_disagrees_with_the_event_identity_is_refused(
    tmp_path: Path,
) -> None:
    """Recuris checks the same thing when it loads its own atomic events."""

    run_dir = _write_events(tmp_path, _record(1))
    events = run_dir / "ledger_events"
    (events / "deadbeef.json").write_text(
        json.dumps(_record(2)), encoding="utf-8"
    )
    with pytest.raises(RecurisLedgerIncomplete, match="filename disagrees"):
        read_ledger_events(run_dir)


def test_an_event_identity_that_disagrees_with_its_content_is_refused(
    tmp_path: Path,
) -> None:
    record = _record(1, event_id="round:9:accepted")  # says 9, content says 1
    digest = hashlib.sha256(record["event_id"].encode("utf-8")).hexdigest()
    run_dir = tmp_path / "run"
    events = run_dir / "ledger_events"
    events.mkdir(parents=True)
    (events / f"{digest}.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(RecurisLedgerIncomplete, match="identity disagrees"):
        read_ledger_events(run_dir)


def test_an_unrecognised_outcome_is_refused_rather_than_assumed(tmp_path: Path) -> None:
    record = _record(1)
    record["outcome"] = "maybe"
    record["event_id"] = "round:1:maybe"
    digest = hashlib.sha256(record["event_id"].encode("utf-8")).hexdigest()
    run_dir = tmp_path / "run"
    events = run_dir / "ledger_events"
    events.mkdir(parents=True)
    (events / f"{digest}.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(RecurisLedgerIncomplete, match="outcome"):
        read_ledger_events(run_dir)


def test_a_private_dev_matrix_in_the_verdict_is_refused(tmp_path: Path) -> None:
    """Recuris strips these before writing; if one appears, the plane is compromised."""

    record = _record(1, extra_verdict={"cand_dev_matrix": {"t1": [1, 0]}})
    # Refused when the record is read, not later: the record itself is unacceptable.
    with pytest.raises(RecurisLedgerIncomplete, match="private dev fields"):
        read_ledger_events(_write_events(tmp_path, record))


def test_a_record_without_its_required_fields_is_refused(tmp_path: Path) -> None:
    for missing in ("round", "verdict", "plan_bundle_sha256", "ts"):
        record = _record(1)
        del record[missing]
        digest = hashlib.sha256(record["event_id"].encode("utf-8")).hexdigest()
        run_dir = tmp_path / missing
        events = run_dir / "ledger_events"
        events.mkdir(parents=True)
        (events / f"{digest}.json").write_text(json.dumps(record), encoding="utf-8")
        with pytest.raises(RecurisLedgerIncomplete):
            read_ledger_events(run_dir)


def test_the_derived_jsonl_reader_accepts_what_the_events_reader_accepts(
    tmp_path: Path,
) -> None:
    run_dir = _write_events(tmp_path, _record(1), _record(2))
    events = read_ledger_events(run_dir)
    derived = tmp_path / "ledger.jsonl"
    derived.write_text(
        "\n".join(
            json.dumps(_record(number)) for number in (1, 2)
        )
        + "\n",
        encoding="utf-8",
    )
    assert read_ledger_jsonl(derived) == events
    assert read_ledger_jsonl(derived)[0].round_number == 1


def test_a_malformed_derived_line_is_refused(tmp_path: Path) -> None:
    derived = tmp_path / "ledger.jsonl"
    derived.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(RecurisLedgerIncomplete, match="malformed"):
        read_ledger_jsonl(derived)
    with pytest.raises(RecurisLedgerIncomplete, match="absent"):
        read_ledger_jsonl(tmp_path / "missing.jsonl")


def test_recording_requires_a_real_campaign_ledger() -> None:
    with pytest.raises(TypeError, match="CampaignLedger"):
        record_campaign((), ledger={"not": "a ledger"}, run_id="r")  # type: ignore[arg-type]


def test_the_recorded_attempt_id_is_stable_across_reads(tmp_path: Path) -> None:
    """A ledger whose ids moved between reads could not be joined to resolutions."""

    run_dir = _write_events(tmp_path, _record(1))
    first = read_ledger_events(run_dir)[0].to_attempts(run_id="r")[0].attempt_id
    second = read_ledger_events(run_dir)[0].to_attempts(run_id="r")[0].attempt_id
    assert first == second
