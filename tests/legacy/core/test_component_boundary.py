from __future__ import annotations

import pytest

from rsimem.memory.component_boundary import (
    audit_component_boundary,
    require_clean_component_boundary,
)


def _manifest() -> dict[str, object]:
    return {
        "base_model": "gpt-5.6-terra", "meta_agent_model": "gpt-5.6-terra",
        "temperature": 0.0, "update_budget": 1, "source_sequence_digest": "source",
        "config_digest": "config", "registry_digest": "registry",
        "surface_policy": {"memory": True},
    }


def test_boundary_allows_only_declared_component_policy_fields() -> None:
    assert audit_component_boundary(
        baseline_manifest=_manifest(), candidate_manifest=_manifest(),
        policy_payload={"policy_version": "v1", "component": "extraction"},
        allowed_policy_fields=frozenset({"policy_version", "component"}),
    ) == ()


def test_boundary_rejects_model_prompt_grader_and_future_drift() -> None:
    candidate = _manifest(); candidate["base_model"] = "other"
    issues = audit_component_boundary(
        baseline_manifest=_manifest(), candidate_manifest=candidate,
        policy_payload={"policy_version": "v1", "grader": "hidden", "future_episode": "n+1"},
        allowed_policy_fields=frozenset({"policy_version"}),
    )
    assert "immutable_run_identity_drift:base_model" in issues
    assert "forbidden_policy_field:grader" in issues
    with pytest.raises(ValueError, match="component boundary audit failed"):
        require_clean_component_boundary(
            baseline_manifest=_manifest(), candidate_manifest=candidate,
            policy_payload={"base_model": "other"}, allowed_policy_fields=frozenset(),
        )
