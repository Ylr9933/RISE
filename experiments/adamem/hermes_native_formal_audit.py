"""Matched B0/B2 audit for one HermesNative formal family."""

from __future__ import annotations

import json
from pathlib import Path

from .adamem_launcher import compare_run_manifests
from .hermes_native_smoke_audit import (
    audit_native_attempt_resolution,
    audit_native_batch,
)


def audit_matched_native_family(*, family_id: str, b0_root: Path, b2_root: Path) -> dict[str, object]:
    """Require matched isolated replicas without importing Mem0-only audits."""
    b0 = audit_native_batch(b0_root, expected_condition="HermesNative_static")
    b2 = audit_native_batch(b2_root, expected_condition="HermesNative + AdaMem")
    b0_rows, b2_rows = b0["outcomes"], b2["outcomes"]
    if not isinstance(b0_rows, dict) or not isinstance(b2_rows, dict):
        raise ValueError("native batch outcome identity is malformed")
    b0_manifest = json.loads((b0_root / "batch_manifest.json").read_text(encoding="utf-8"))
    b2_manifest = json.loads((b2_root / "batch_manifest.json").read_text(encoding="utf-8"))
    b0_ids, b2_ids = b0_manifest.get("run_ids"), b2_manifest.get("run_ids")
    if not isinstance(b0_ids, list) or not isinstance(b2_ids, list) or len(b0_ids) != 3 or len(b2_ids) != 3:
        raise ValueError("native matched batch replicas are malformed")
    for left_id, right_id in zip(b0_ids, b2_ids):
        left = b0_root / str(left_id) / "run_manifest.json"
        right = b2_root / str(right_id) / "run_manifest.json"
        differences = compare_run_manifests(left, right)
        required = {"run_id", "condition", "feedback_view", "state_directory", "trace_directory", "artifact_directory", "mem0_collection"}
        if not required.issubset(differences):
            raise ValueError("native matched family lacks an expected isolated identity difference")
    return {"schema": "rsimem-hermes-native-adamem-matched-audit-v1", "accepted": True, "family_id": family_id, "b0": b0, "b2": b2}


def audit_matched_native_attempt_resolution(
    *, family_id: str, b0_resolution: Path, b2_resolution: Path,
) -> dict[str, object]:
    """Match selected retry attempts by logical replicate, not path coincidence."""
    b0 = audit_native_attempt_resolution(
        b0_resolution, expected_condition="HermesNative_static",
    )
    b2 = audit_native_attempt_resolution(
        b2_resolution, expected_condition="HermesNative + AdaMem",
    )
    left = json.loads(Path(b0_resolution).read_text(encoding="utf-8"))
    right = json.loads(Path(b2_resolution).read_text(encoding="utf-8"))
    left_rows, right_rows = left.get("selected_replicates"), right.get("selected_replicates")
    if not isinstance(left_rows, list) or not isinstance(right_rows, list):
        raise ValueError("native retry resolution is malformed")
    for left_row, right_row in zip(left_rows, right_rows):
        if not isinstance(left_row, dict) or not isinstance(right_row, dict):
            raise ValueError("native retry selection is malformed")
        if left_row.get("logical_replicate") != right_row.get("logical_replicate"):
            raise ValueError("native retry selections are not replicate matched")
        left_manifest = Path(str(left_row["attempt_root"])) / str(left_row["run_id"]) / "run_manifest.json"
        right_manifest = Path(str(right_row["attempt_root"])) / str(right_row["run_id"]) / "run_manifest.json"
        differences = compare_run_manifests(left_manifest, right_manifest)
        required = {
            "run_id", "condition", "feedback_view", "state_directory",
            "trace_directory", "artifact_directory", "mem0_collection",
        }
        if not required.issubset(differences):
            raise ValueError("native retry matched pair lacks isolated identity differences")
    return {
        "schema": "rsimem-hermes-native-adamem-matched-attempt-audit-v1",
        "accepted": True,
        "family_id": family_id,
        "b0": b0,
        "b2": b2,
    }


__all__ = [
    "audit_matched_native_attempt_resolution", "audit_matched_native_family",
]
