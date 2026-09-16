"""The identity bodies must be provably the status quo, and the rest fail closed.

The hook is only safe to wire if "no policy declared" reproduces the unwired run
byte for byte, so that is the first thing pinned here.
"""

from __future__ import annotations

import pytest

from rsimem.memory.selection_policy import (
    IDENTITY_EXPOSURE_POLICY,
    IDENTITY_RETRIEVAL_POLICY,
    ExposurePolicyBody,
    RetrievalPolicyBody,
    apply_char_budget,
    truncate_candidates,
)


def test_identity_bodies_are_identity() -> None:
    assert IDENTITY_RETRIEVAL_POLICY.is_identity is True
    assert IDENTITY_EXPOSURE_POLICY.is_identity is True
    assert RetrievalPolicyBody(top_k_semantic=3).is_identity is False
    assert ExposurePolicyBody(max_context_chars=10).is_identity is False


def test_identity_search_returns_the_input_unchanged() -> None:
    candidates = ("a", "b", "c", "d")
    assert truncate_candidates(candidates, top_k=None) == candidates
    assert apply_char_budget([("a", 1), ("b", 2)], max_chars=None) == ("a", "b")


def test_top_k_truncates_without_reordering() -> None:
    candidates = ("a", "b", "c", "d")
    assert truncate_candidates(candidates, top_k=2) == ("a", "b")
    assert truncate_candidates(candidates, top_k=99) == candidates


def test_score_floor_needs_scores_and_filters() -> None:
    ids = ("a", "b", "c")
    scores = {"a": 0.9, "b": 0.4, "c": 0.6}
    assert truncate_candidates(ids, top_k=None, min_score=0.5, scores=scores) == ("a", "c")
    with pytest.raises(ValueError, match="needs scores"):
        truncate_candidates(ids, top_k=None, min_score=0.5)


def test_top_k_must_be_a_positive_int() -> None:
    for bad in (0, -1, 1.5, "3"):
        with pytest.raises(ValueError, match="positive integer"):
            truncate_candidates(("a",), top_k=bad)  # type: ignore[arg-type]


def test_char_budget_skips_an_entry_larger_than_the_budget() -> None:
    entries = [("big", 10), ("small", 3), ("other", 2)]
    assert apply_char_budget(entries, max_chars=5) == ("small", "other")
    # a budget the first entry can blow past is not a budget
    assert apply_char_budget(entries, max_chars=1) == ()
    with pytest.raises(ValueError, match="non-negative integers"):
        apply_char_budget([("a", -1)], max_chars=5)


def test_retrieval_body_validates_its_numbers() -> None:
    with pytest.raises(ValueError, match="positive integer"):
        RetrievalPolicyBody(top_k_semantic=0)
    with pytest.raises(ValueError, match=r"within \[0, 1\]"):
        RetrievalPolicyBody(min_episodic_score=1.5)
    with pytest.raises(ValueError, match="finite and non-negative"):
        RetrievalPolicyBody(fusion_weights={"bm25": -1.0})
    with pytest.raises(ValueError, match="finite and non-negative"):
        RetrievalPolicyBody(fusion_weights={"bm25": float("inf")})


def test_bodies_refuse_task_material() -> None:
    with pytest.raises(ValueError, match="forbidden field"):
        RetrievalPolicyBody(fusion_weights={"gold_answer": 1.0})
    with pytest.raises(ValueError, match="forbidden field"):
        ExposurePolicyBody(per_source_quota={"task_score": 2})


def test_exposure_body_validates_quotas_and_order() -> None:
    with pytest.raises(ValueError, match="non-negative integer"):
        ExposurePolicyBody(per_source_quota={"semantic": -1})
    assert ExposurePolicyBody(per_source_quota={"semantic": 0}).per_source_quota == {"semantic": 0}
    with pytest.raises(ValueError, match="must not repeat"):
        ExposurePolicyBody(render_order=("semantic", "semantic"))
    with pytest.raises(ValueError, match="non-empty sequence"):
        ExposurePolicyBody(render_order=())


def test_payloads_are_json_shaped() -> None:
    assert IDENTITY_RETRIEVAL_POLICY.payload() == {
        "top_k_semantic": None, "top_k_episodic": None, "min_episodic_score": None,
        "fusion_weights": None, "policy_version": "retrieval-policy.none",
    }
    body = ExposurePolicyBody(max_context_chars=100, render_order=("semantic",))
    assert body.payload()["render_order"] == ["semantic"]
