"""Audit the immutable execution boundary around component policies."""

from __future__ import annotations

from typing import Mapping


_IMMUTABLE_RUN_FIELDS = frozenset({
    "base_model", "meta_agent_model", "temperature", "update_budget",
    "source_sequence_digest", "config_digest", "registry_digest", "surface_policy",
})
_FORBIDDEN_POLICY_FIELDS = frozenset({
    "task_prompt", "grader", "judge", "answer", "gold_answer", "score",
    "future_episode", "future_evaluation", "base_model", "temperature",
})


def audit_component_boundary(
    *, baseline_manifest: Mapping[str, object], candidate_manifest: Mapping[str, object],
    policy_payload: Mapping[str, object], allowed_policy_fields: frozenset[str],
) -> tuple[str, ...]:
    """Return all boundary violations; callers fail closed on a non-empty tuple."""

    issues = []
    for field in _IMMUTABLE_RUN_FIELDS:
        if baseline_manifest.get(field) != candidate_manifest.get(field):
            issues.append("immutable_run_identity_drift:" + field)
    forbidden = _FORBIDDEN_POLICY_FIELDS.intersection(policy_payload)
    if forbidden:
        issues.extend("forbidden_policy_field:" + field for field in sorted(forbidden))
    unexpected = set(policy_payload).difference(allowed_policy_fields)
    if unexpected:
        issues.extend("unauthorized_policy_field:" + field for field in sorted(unexpected))
    return tuple(issues)


def require_clean_component_boundary(**kwargs: object) -> None:
    issues = audit_component_boundary(**kwargs)  # type: ignore[arg-type]
    if issues:
        raise ValueError("component boundary audit failed: " + ",".join(issues))


__all__ = ["audit_component_boundary", "require_clean_component_boundary"]
