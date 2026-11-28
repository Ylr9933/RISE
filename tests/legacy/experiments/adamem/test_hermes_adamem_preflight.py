from __future__ import annotations

import json

import pytest

from experiments.adamem.hermes_native_smoke_audit import audit_native_batch
from experiments.adamem.hermes_adamem_preflight import build_preflight, render_report


def test_preflight_accepts_the_separate_native_hook_not_the_legacy_bridge() -> None:
    report = build_preflight()
    assert report["provider_free"] is True
    assert report["accepted"] is True
    assert report["native_capability"]["policy_hook"] is True
    assert report["current_binding"]["runtime_adapter_hook_detected"] is True
    assert report["current_binding"]["agent_review_hook_detected"] is True
    assert report["current_binding"]["immutable_policy_transport_detected"] is True
    assert "不调用 provider" in render_report(report)


def test_native_batch_audit_requires_binding_and_complete_usage(tmp_path) -> None:
    run_ids = ["run.one", "run.two", "run.three"]
    (tmp_path / "batch_manifest.json").write_text(json.dumps({
        "condition": "HermesNative + AdaMem", "run_ids": run_ids,
    }))
    (tmp_path / "batch_result.json").write_text(json.dumps({
        "accepted": True, "outcomes": {run_id: {"outcome": "updated"} for run_id in run_ids},
    }))
    for index, run_id in enumerate(run_ids, start=1):
        root = tmp_path / run_id
        root.mkdir()
        (root / "run_manifest.json").write_text(json.dumps({
            "condition": "HermesNative + AdaMem", "method_id": "hermes-native",
            "mem0_backend": "hermes-native-semantic-v1", "state_directory": f"state-{index}",
            "trace_directory": f"trace-{index}", "artifact_directory": f"artifacts-{index}",
            "port_offset": 20000 + index,
        }))
        (root / "policy_receipt.json").write_text(json.dumps({"outcome": "updated"}))
        (root / "policy_binding.json").write_text(json.dumps({
            "binding_source": "hermes-native-adamem", "component": "extraction",
            "memory_kind": "semantic",
        }))
        (root / "hermes_native_adamem_binding.json").write_text(json.dumps({
            "component": "extraction", "memory_kind": "semantic",
            "writer": "hermes_native_memory_tool",
        }))
        for phase in ("prefix", "suffix"):
            phase_root = root / phase
            phase_root.mkdir()
            (phase_root / "sequence_results.json").write_text(json.dumps({
                "episodes": [{"token_usage": {"model_usage_complete": True}}],
            }))
    report = audit_native_batch(tmp_path, expected_condition="HermesNative + AdaMem")
    assert report["accepted"] is True
    assert report["binding_receipts"] == 3


def test_native_batch_audit_rejects_declared_metadata_abstention(tmp_path) -> None:
    """A declared-metadata abstention is an output-side intervention, not a valid outcome."""
    run_ids = ["run.one", "run.two", "run.three"]
    (tmp_path / "batch_manifest.json").write_text(json.dumps({
        "condition": "HermesNative + AdaMem", "run_ids": run_ids,
    }))
    (tmp_path / "batch_result.json").write_text(json.dumps({
        "accepted": True, "outcomes": {run_id: {"outcome": "not_applicable"} for run_id in run_ids},
    }))
    for index, run_id in enumerate(run_ids, start=1):
        root = tmp_path / run_id
        root.mkdir()
        (root / "run_manifest.json").write_text(json.dumps({
            "condition": "HermesNative + AdaMem", "method_id": "hermes-native",
            "mem0_backend": "hermes-native-semantic-v1", "state_directory": f"state-{index}",
            "trace_directory": f"trace-{index}", "artifact_directory": f"artifacts-{index}",
            "port_offset": 20000 + index,
        }))
        (root / "policy_receipt.json").write_text(json.dumps({"outcome": "not_applicable"}))
        (root / "policy_binding.json").write_text(json.dumps({
            "binding_source": "not_applicable", "component": "extraction",
            "memory_kind": "semantic", "adamem_policy_applied": False,
            "reason_code": "semantic_extraction_surface_unavailable",
        }))
        for phase in ("prefix", "suffix"):
            phase_root = root / phase
            phase_root.mkdir()
            (phase_root / "sequence_results.json").write_text(json.dumps({
                "episodes": [{"token_usage": {"model_usage_complete": True}}],
            }))
    with pytest.raises(ValueError, match="benchmark-declared task metadata"):
        audit_native_batch(tmp_path, expected_condition="HermesNative + AdaMem")
