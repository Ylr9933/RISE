"""The MemQ projection refuses rather than producing a plausible-looking no-op.

Each test here corresponds to a way MemQ's `compute_bellman_td_and_accumulate`
reports success while doing nothing: ids its store cannot resolve are skipped
silently, a DAG under `gamma = 0` is inert, and an ungraded task has no reward to
propagate.  The shapes asserted below are the ones the MemQ source indexes.
"""

from __future__ import annotations

import json

import pytest

from rsimem.memory.use_attribution import MemoryUseEvidence, OutcomeEvidenceKind
from rsimem.memory_systems.memq import (
    MEMQ_DAG_CAPACITY,
    MemQDiscounts,
    MemQMemoryEdge,
    MemQProjectionError,
    MemQRewardUndefined,
    MemQStructureInert,
    MemQUnresolvableMemory,
    MemQUnresolvedNewMemory,
    memq_update_input,
    project_memid_pair,
    project_memory_edges,
)

_PARENT = "mem.preference.v1"
_CHILD = "mem.preference.v2"


def _evidence(**overrides: object) -> MemoryUseEvidence:
    values: dict[str, object] = {
        "artifact_ids": (_PARENT,),
        "retrieval_operation_id": "op.retrieve.v1",
        "retrieved_artifact_ids": (_PARENT,),
        "injection_operation_id": "op.inject.v1",
        "injected_artifact_ids": (_PARENT,),
        "downstream_operation_id": "op.downstream.v1",
        "used_artifact_ids": (_PARENT,),
        "outcome_operation_id": "op.outcome.v1",
        "outcome_kind": OutcomeEvidenceKind.TASK_COMPLETION,
        "outcome_success": True,
        "observation_cutoff": "2026-09-17T01:02:03Z",
        "provenance_id": "provenance.case.v1",
    }
    values.update(overrides)
    return MemoryUseEvidence.create(**values)


def _pair(evidence: MemoryUseEvidence, new_memory_id: str | None) -> dict[str, str | None]:
    return {evidence.evidence_id: new_memory_id}


def _edges(
    evidence: MemoryUseEvidence,
    new_memory_id: str | None,
    **kwargs: object,
) -> tuple[MemQMemoryEdge, ...]:
    kwargs.setdefault("discounts", MemQDiscounts(gamma=0.5, lambd=0.8))
    return project_memory_edges(
        (evidence,),
        memory_artifact_ids={_PARENT, _CHILD},
        new_memory_ids=_pair(evidence, new_memory_id),
        **kwargs,  # type: ignore[arg-type]
    )


# --- the projection itself ---------------------------------------------------


def test_an_edge_carries_memq_reward_parents_and_child() -> None:
    evidence = _evidence()
    edges = _edges(evidence, _CHILD)
    assert len(edges) == 1
    assert edges[0].to_memq_edge() == {
        "reward": 1.0,
        "retrieved_ids": [_PARENT],
        "new_mem_id": _CHILD,
    }


def test_failure_becomes_the_configured_failure_reward() -> None:
    evidence = _evidence(outcome_success=False)
    edges = _edges(evidence, _CHILD)
    assert edges[0].reward == -1.0
    assert edges[0].retrieved_ids == (_PARENT,)


def test_rewards_are_configurable_not_assumed() -> None:
    evidence = _evidence(outcome_success=False)
    edges = project_memory_edges(
        (evidence,),
        memory_artifact_ids={_PARENT, _CHILD},
        new_memory_ids=_pair(evidence, _CHILD),
        discounts=MemQDiscounts(gamma=0.5),
        success_reward=2.5,
        failure_reward=-0.5,
    )
    assert edges[0].reward == -0.5


def test_an_explicit_none_child_is_allowed_but_a_missing_one_is_not() -> None:
    evidence = _evidence()
    allowed = _edges(evidence, None)
    assert allowed[0].new_memory_id is None
    with pytest.raises(MemQUnresolvedNewMemory):
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={_PARENT},
            new_memory_ids={},
            discounts=MemQDiscounts(gamma=0.5),
        )


def test_a_first_task_with_no_parents_projects_an_empty_retrieval_list() -> None:
    evidence = _evidence(
        artifact_ids=(_CHILD,),
        retrieved_artifact_ids=(),
        injected_artifact_ids=(),
        used_artifact_ids=(),
        retrieval_operation_id=None,
        injection_operation_id=None,
        downstream_operation_id=None,
    )
    edges = _edges(evidence, _CHILD)
    assert edges[0].retrieved_ids == ()


# --- refusal 1: an inert DAG -------------------------------------------------


def test_gamma_zero_refuses_when_structure_is_required() -> None:
    evidence = _evidence()
    with pytest.raises(MemQStructureInert) as excinfo:
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={_PARENT, _CHILD},
            new_memory_ids=_pair(evidence, _CHILD),
            discounts=MemQDiscounts(gamma=0.0, lambd=0.8),
        )
    assert excinfo.value.gamma == 0.0
    assert "inert" in str(excinfo.value) or "cannot influence" in str(excinfo.value)


def test_lambda_zero_also_makes_the_bfs_inert() -> None:
    evidence = _evidence()
    with pytest.raises(MemQStructureInert):
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={_PARENT, _CHILD},
            new_memory_ids=_pair(evidence, _CHILD),
            discounts=MemQDiscounts(gamma=0.5, lambd=0.0),
        )


def test_gamma_zero_is_permitted_when_the_structure_is_not_required() -> None:
    """Single-step MemRL is a legitimate arm; it just is not the DAG arm."""

    evidence = _evidence()
    edges = project_memory_edges(
        (evidence,),
        memory_artifact_ids={_PARENT, _CHILD},
        new_memory_ids=_pair(evidence, _CHILD),
        discounts=MemQDiscounts(gamma=0.0),
        require_structure=False,
    )
    assert edges[0].to_memq_edge()["reward"] == 1.0
    # The retrieval projection survives; only the bootstrap/BFS half dies.
    assert edges[0].retrieved_ids == (_PARENT,)


def test_the_default_discount_configuration_is_the_inert_one() -> None:
    """The dataclass default is gamma=0.0, so the default must refuse."""

    assert MemQDiscounts().structural_bfs_is_active is False
    with pytest.raises(MemQStructureInert):
        _edges(_evidence(), _CHILD, discounts=MemQDiscounts())


# --- refusal 2: ids the store cannot resolve ---------------------------------


def test_a_parent_outside_the_store_is_refused_by_name() -> None:
    evidence = _evidence()
    with pytest.raises(MemQUnresolvableMemory) as excinfo:
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={_CHILD},  # the parent was never stored
            new_memory_ids=_pair(evidence, _CHILD),
            discounts=MemQDiscounts(gamma=0.5),
        )
    assert excinfo.value.unresolvable == (_PARENT,)


def test_an_operation_id_masquerading_as_a_memory_id_is_refused() -> None:
    """Our operation ids are not MemQ store keys, and must never leak through."""

    evidence = _evidence()
    with pytest.raises(MemQUnresolvableMemory):
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={"op.retrieve.v1"},  # plausible, still wrong
            new_memory_ids=_pair(evidence, _CHILD),
            discounts=MemQDiscounts(gamma=0.5),
        )


def test_an_unresolvable_new_memory_is_refused_too() -> None:
    evidence = _evidence()
    with pytest.raises(MemQUnresolvableMemory) as excinfo:
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={_PARENT},
            new_memory_ids=_pair(evidence, _CHILD),
            discounts=MemQDiscounts(gamma=0.5),
        )
    assert excinfo.value.unresolvable == (_CHILD,)


# --- refusal 3: an ungraded task ---------------------------------------------


def test_an_ungraded_task_has_no_reward_and_is_refused() -> None:
    evidence = _evidence(outcome_success=None)
    with pytest.raises(MemQRewardUndefined):
        _edges(evidence, _CHILD)


@pytest.mark.parametrize("reward_name", ["success_reward", "failure_reward"])
def test_non_finite_rewards_are_refused(reward_name: str) -> None:
    evidence = _evidence()
    with pytest.raises((TypeError, ValueError)):
        project_memory_edges(
            (evidence,),
            memory_artifact_ids={_PARENT, _CHILD},
            new_memory_ids=_pair(evidence, _CHILD),
            discounts=MemQDiscounts(gamma=0.5),
            **{reward_name: float("nan")},
        )


# --- the DAG ------------------------------------------------------------------


def test_memid_pair_extends_rather_than_replaces() -> None:
    """`memid_pair[key].extend(values)` is the behaviour we must reproduce."""

    first = _evidence()
    second = _evidence(
        artifact_ids=(_PARENT, "mem.second.v1"),
        retrieved_artifact_ids=(_PARENT, "mem.second.v1"),
        injected_artifact_ids=(_PARENT, "mem.second.v1"),
        used_artifact_ids=(_PARENT, "mem.second.v1"),
        provenance_id="provenance.case.second.v1",
    )
    edges = project_memory_edges(
        (first, second),
        memory_artifact_ids={_PARENT, "mem.second.v1", _CHILD},
        new_memory_ids={first.evidence_id: _CHILD, second.evidence_id: _CHILD},
        discounts=MemQDiscounts(gamma=0.5),
    )
    assert project_memid_pair(edges) == {_CHILD: (_PARENT, _PARENT, "mem.second.v1")}


def test_memid_pair_skips_tasks_that_created_nothing() -> None:
    evidence = _evidence()
    assert project_memid_pair(_edges(evidence, None)) == {}


def test_memid_pair_applies_the_capacity_fifo() -> None:
    edges = []
    for index in range(3):
        parent = f"mem.parent.{index}"
        evidence = _evidence(
            artifact_ids=(parent,),
            retrieved_artifact_ids=(parent,),
            injected_artifact_ids=(parent,),
            used_artifact_ids=(parent,),
            provenance_id=f"provenance.case.{index}",
        )
        edges.extend(
            project_memory_edges(
                (evidence,),
                memory_artifact_ids={parent, f"mem.child.{index}"},
                new_memory_ids={evidence.evidence_id: f"mem.child.{index}"},
                discounts=MemQDiscounts(gamma=0.5),
            )
        )
    pair = project_memid_pair(edges, capacity=2)
    assert len(pair) == 2
    assert list(pair) == ["mem.child.1", "mem.child.2"]
    assert MEMQ_DAG_CAPACITY == 10_000


# --- discount arithmetic, copied from MemQ's own stop rule --------------------


def test_effective_depth_matches_the_discount_floor_rule() -> None:
    """`if discount < 1e-12: continue` puts a ceiling under the configured depth."""

    assert MemQDiscounts(gamma=0.5, lambd=0.8).effective_depth() == 7
    # 0.4**depth reaches 1e-12 only around depth 30, so the configured cap binds.
    assert MemQDiscounts(gamma=0.9, lambd=0.9, structural_max_depth=40).effective_depth() == 40
    # A small decay factor stops far earlier than the configured depth.
    assert MemQDiscounts(gamma=0.05, lambd=0.05, structural_max_depth=7).effective_depth() == 4
    assert MemQDiscounts(gamma=0.0, lambd=0.8).effective_depth() == 0


def test_discounts_reject_negative_and_non_finite_values() -> None:
    with pytest.raises(ValueError):
        MemQDiscounts(gamma=-0.1)
    with pytest.raises(ValueError):
        MemQDiscounts(lambd=float("inf"))
    with pytest.raises(ValueError):
        MemQDiscounts(structural_max_depth=0)


# --- the drop-in payload ------------------------------------------------------


def test_update_input_has_the_shapes_memq_indexes_and_is_content_free() -> None:
    evidence = _evidence()
    payload = memq_update_input(
        _edges(evidence, _CHILD), discounts=MemQDiscounts(gamma=0.5, lambd=0.8)
    )
    assert set(payload["edges"][0]) == {"reward", "retrieved_ids", "new_mem_id"}
    assert payload["memid_pair"] == {_CHILD: [_PARENT]}
    assert payload["dag_is_live"] is True
    assert payload["bootstrap_is_live"] is True
    assert payload["effective_depth"] == 7
    assert json.loads(json.dumps(payload)) == payload


def test_update_input_reports_an_inert_dag_instead_of_hiding_it() -> None:
    evidence = _evidence()
    edges = project_memory_edges(
        (evidence,),
        memory_artifact_ids={_PARENT, _CHILD},
        new_memory_ids=_pair(evidence, _CHILD),
        discounts=MemQDiscounts(gamma=0.0),
        require_structure=False,
    )
    payload = memq_update_input(edges, discounts=MemQDiscounts(gamma=0.0))
    assert payload["dag_is_live"] is False
    assert payload["bootstrap_is_live"] is False
    assert payload["effective_depth"] == 0


def test_edge_ids_are_deterministic_and_content_addressed() -> None:
    evidence = _evidence()
    first = _edges(evidence, _CHILD)[0]
    second = _edges(evidence, _CHILD)[0]
    assert first.edge_id == second.edge_id
    other = _edges(_evidence(outcome_success=False), _CHILD)[0]
    assert other.edge_id != first.edge_id


def test_projection_refuses_foreign_evidence_objects() -> None:
    with pytest.raises(TypeError):
        project_memory_edges(
            ({"not": "evidence"},),  # type: ignore[arg-type]
            memory_artifact_ids=set(),
            new_memory_ids={},
            discounts=MemQDiscounts(gamma=0.5),
        )
    assert issubclass(MemQStructureInert, MemQProjectionError)


def test_edge_payload_round_trips_and_refuses_undeclared_fields() -> None:
    edge = _edges(_evidence(), _CHILD)[0]
    payload = edge.to_payload()
    assert MemQMemoryEdge.from_payload(payload) == edge
    with pytest.raises(ValueError):
        MemQMemoryEdge.from_payload({**payload, "memory_content": "leaked"})
