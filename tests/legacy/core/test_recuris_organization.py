"""Recuris' card writing as ORGANIZATION evidence: identifiers only, never the sketch.

A plan fix carries `sketch` ("what the card will teach, 2-4 sentences") and a cluster
carries `symptom`, both prose.  No key-based guard would flag either name, so the module
whitelists the fields it reads and these tests prove the prose cannot reach the evidence
plane.  The rest mirror Recuris' own plan schema: its `E` actions, its evidence tasks, its
`ledger_key` triple.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rsimem.memory.component_policy import (
    ComponentObservationRuntime,
    MemoryComponent,
    MemoryKind,
    reference_component_capabilities,
)
from rsimem.memory_systems.recuris import (
    RecurisCardWrite,
    RecurisOrganizationChange,
    RecurisOrganizationError,
    organization_changes,
    organization_envelope,
    organization_events,
    organization_observations,
    organization_runtime,
    read_plan,
)

_SKETCH = "Teach the agent to re-verify the order id before promising a refund."
_SYMPTOM = "The agent promises a refund for an order it never verified."


def _cluster(
    cluster_id: str = "c1",
    component: str = "E",
    tasks: list | None = None,
    fixes: list | None = None,
) -> dict:
    return {
        "cluster_id": cluster_id,
        "component": component,
        "evidence_tasks": ["t1", "t2"] if tasks is None else tasks,
        "symptom": _SYMPTOM,
        "fixes": fixes
        if fixes is not None
        else [
            {
                "action": "add_card",
                "em_type": "action_result",
                "card_id": "verify_order_before_refund",
                "sketch": _SKETCH,
                "trigger_tool": "return_delivered_order_items",
            }
        ],
    }


def _plan(*clusters: dict, round_number: int = 3) -> dict:
    return {"round": round_number, "clusters": list(clusters)}


# -- the mapping ---------------------------------------------------------------


def test_an_e_cluster_becomes_a_card_write(tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan(_cluster())), encoding="utf-8")
    changes = organization_changes(read_plan(path))
    assert len(changes) == 1
    change = changes[0]
    assert change.cluster_id == "c1"
    assert change.source_ids == ("t1", "t2")
    assert change.candidate_artifact_ids == ("verify_order_before_refund",)
    assert change.writes[0].action == "add_card"
    assert change.writes[0].em_type == "action_result"
    assert change.writes[0].trigger_tool == "return_delivered_order_items"


def test_the_contract_fields_are_exactly_the_two_the_thin_layer_requires() -> None:
    change = RecurisOrganizationChange(
        cluster_id="c1",
        source_ids=("t1",),
        writes=(RecurisCardWrite("add_card", "card.a"),),
    )
    assert set(change.input_value("t1")) == {"source_ids", "candidate_artifact_ids"}
    assert change.input_value("t1")["source_ids"] == ["t1"]
    assert change.input_value("t1")["candidate_artifact_ids"] == ["card.a"]


def test_non_card_components_are_left_to_their_own_components() -> None:
    """`rho` and `C` are retrieval/exposure and use; they are not card writes."""

    plan = _plan(
        _cluster("c1", component="E"),
        _cluster(
            "c2",
            component="RHO",
            fixes=[{"action": "set_delivery", "deliverer": "state_reminder"}],
        ),
    )
    changes = organization_changes(plan)
    assert [change.cluster_id for change in changes] == ["c1"]


def test_a_plan_with_no_card_cluster_is_refused_rather_than_recorded_as_empty() -> None:
    plan = _plan(_cluster("c1", component="C", fixes=[{"action": "set_gate", "value": {}}]))
    with pytest.raises(RecurisOrganizationError, match="no E cluster"):
        organization_events(plan, run_id="run.recuris")
    with pytest.raises(RecurisOrganizationError, match="no E cluster"):
        organization_observations(plan, run_id="run.recuris")


# -- content safety: the part a key blacklist cannot do ------------------------

def test_the_sketch_and_symptom_cannot_reach_the_evidence() -> None:
    plan = _plan(_cluster())
    serialized = json.dumps(
        [dict(event.attributes) for event in organization_events(plan, run_id="run.recuris")],
        ensure_ascii=False,
    )
    assert _SKETCH not in serialized
    assert _SYMPTOM not in serialized
    # Nor through the observations, which keep digests rather than the values.
    observations = organization_observations(plan, run_id="run.recuris")
    digests = json.dumps(
        [
            {"evidence_id": item.evidence_id, "input": item.input_digest, "output": item.output_digest}
            for item in observations
        ]
    )
    assert _SKETCH not in digests and _SYMPTOM not in digests
    assert all(len(item.input_digest) == 64 for item in observations)


def test_a_fix_field_outside_the_whitelist_is_dropped_by_construction() -> None:
    plan = _plan(
        _cluster(
            fixes=[
                {
                    "action": "add_card",
                    "card_id": "card.a",
                    "sketch": _SKETCH,
                    "cfg": {"free": "text"},
                    "comment": _SYMPTOM,
                }
            ]
        )
    )
    change = organization_changes(plan)[0]
    payload = change.writes[0].to_payload()
    assert set(payload) == {
        "action",
        "card_id",
        "em_type",
        "trigger_event",
        "trigger_tool",
    }
    assert "cfg" not in payload and "comment" not in payload


# -- refusals mirroring Recuris' own plan schema -------------------------------


def test_an_action_outside_recuris_own_e_actions_is_refused() -> None:
    plan = _plan(_cluster(fixes=[{"action": "set_delivery", "card_id": "card.a"}]))
    with pytest.raises(RecurisOrganizationError, match="not a legal E action"):
        organization_changes(plan)


def test_a_card_write_without_a_card_id_is_refused() -> None:
    """Without an id the artifact a fix produces cannot be attributed at all."""

    plan = _plan(_cluster(fixes=[{"action": "add_card", "sketch": _SKETCH}]))
    with pytest.raises(RecurisOrganizationError, match="must name its card"):
        organization_changes(plan)


def test_a_cluster_without_evidence_tasks_is_refused() -> None:
    plan = _plan(_cluster(tasks=[]))
    with pytest.raises(RecurisOrganizationError, match="cites no evidence task"):
        organization_changes(plan)


def test_a_cluster_without_fixes_is_refused() -> None:
    plan = _plan(_cluster(fixes=[]))
    with pytest.raises(RecurisOrganizationError, match="declares no fix"):
        organization_changes(plan)


def test_a_malformed_plan_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RecurisOrganizationError, match="absent"):
        read_plan(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(RecurisOrganizationError, match="cannot read"):
        read_plan(bad)
    listing = tmp_path / "list.json"
    listing.write_text("[1]", encoding="utf-8")
    with pytest.raises(RecurisOrganizationError, match="root must be an object"):
        read_plan(listing)
    no_round = tmp_path / "round.json"
    no_round.write_text(json.dumps({"clusters": []}), encoding="utf-8")
    with pytest.raises(RecurisOrganizationError, match="integer round"):
        read_plan(no_round)
    no_clusters = tmp_path / "clusters.json"
    no_clusters.write_text(json.dumps({"round": 1}), encoding="utf-8")
    with pytest.raises(RecurisOrganizationError, match="cluster list"):
        read_plan(no_clusters)


# -- the memory-runtime plane and the thin-layer plane -------------------------


def test_the_events_are_one_per_cited_task_and_carry_both_edge_kinds() -> None:
    plan = _plan(_cluster())
    events = organization_events(plan, run_id="run.recuris")
    assert len(events) == 2  # one per evidence task
    assert [event.kind.value for event in events] == ["mutation_requested"] * 2
    first = events[0].attributes
    assert first["source_ids"] == ["t1"]
    assert first["candidate_artifact_ids"] == ["verify_order_before_refund"]
    assert first["cluster_id"] == "c1"
    assert first["episode_id"] == "round-3"
    assert events[0].artifact_ids == ("verify_order_before_refund",)


def test_the_capability_declares_evidence_without_driving_the_method() -> None:
    registry = reference_component_capabilities()
    capability = registry.get(
        backend_id="recuris-skill-memory-v1",
        method_id="recuris",
        component=MemoryComponent.ORGANIZATION,
        memory_kind=MemoryKind.SEMANTIC,
    )
    assert capability is not None
    assert capability.evidence_hook is True
    assert capability.policy_hook is False
    assert capability.reason_code == "recuris_organization_policy_hook_unavailable"


def test_the_envelope_is_observation_only_and_accepted_by_the_runtime() -> None:
    envelope = organization_envelope()
    assert envelope.component is MemoryComponent.ORGANIZATION
    assert envelope.policy_hook is False
    assert isinstance(organization_runtime(), ComponentObservationRuntime)


def test_the_observations_satisfy_the_thin_evidence_contract() -> None:
    plan = _plan(_cluster())
    observations = organization_observations(plan, run_id="run.recuris")
    assert len(observations) == 2
    assert all(item.operation.value == "consolidate" for item in observations)
    assert all(item.status.value == "executed" for item in observations)
    # Identity fields are digested, so the evidence is content-free by construction.
    assert all(item.input_digest and item.output_digest for item in observations)
    assert all(item.evidence_id.startswith("component-observation.") for item in observations)


def test_a_missing_required_contract_field_is_refused_by_the_runtime() -> None:
    """The thin layer's own gate, exercised rather than assumed."""

    runtime = organization_runtime()
    with pytest.raises(ValueError, match="lacks required identity fields"):
        runtime.observe(
            run_id="run.recuris",
            episode_id="round-3",
            task_id="t1",
            operation="consolidate",
            status="executed",
            input_value={"source_ids": ["t1"]},  # no candidate_artifact_ids
        )


def test_an_illegal_operation_for_the_component_is_refused() -> None:
    runtime = organization_runtime()
    with pytest.raises(ValueError, match="fail-closed"):
        runtime.observe(
            run_id="run.recuris",
            episode_id="round-3",
            task_id="t1",
            operation="query",  # a retrieval operation, not an organization one
            status="executed",
            input_value={"source_ids": ["t1"], "candidate_artifact_ids": ["card.a"]},
        )
