"""Fail-closed audit for one completed HermesNative smoke batch."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping


def _load(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"audit file must be an object: {path}")
    return value


def _assert_complete_usage(run_root: Path, *, is_static: bool) -> None:
    directories = (run_root / "static",) if is_static else (
        run_root / "prefix", run_root / "suffix",
    )
    paths = [path / "sequence_results.json" for path in directories]
    if any(not path.is_file() for path in paths):
        raise ValueError("HermesNative phase usage artifact is missing")
    for path in paths:
        episodes = _load(path).get("episodes")
        if not isinstance(episodes, list) or not episodes:
            raise ValueError("HermesNative phase has no episode usage")
        for episode in episodes:
            usage = episode.get("token_usage") if isinstance(episode, Mapping) else None
            if not isinstance(usage, Mapping) or usage.get("model_usage_complete") is not True:
                raise ValueError("HermesNative phase usage is incomplete")


def audit_native_batch(batch_root: Path, *, expected_condition: str) -> dict[str, object]:
    batch_root = Path(batch_root).expanduser().resolve()
    batch = _load(batch_root / "batch_manifest.json")
    if batch.get("condition") != expected_condition:
        raise ValueError("HermesNative batch condition differs from requested audit")
    run_ids = batch.get("run_ids")
    if not isinstance(run_ids, list) or len(run_ids) != 3 or len(set(run_ids)) != 3:
        raise ValueError("HermesNative batch must contain exactly three replicates")
    result = _load(batch_root / "batch_result.json")
    if result.get("accepted") is not True:
        raise ValueError("HermesNative batch result is not accepted")
    outcomes = result.get("outcomes")
    if not isinstance(outcomes, Mapping) or set(outcomes) != set(run_ids):
        raise ValueError("HermesNative batch result does not cover all replicates")

    identities = []
    binding_count = 0
    for run_id in run_ids:
        run_root = batch_root / str(run_id)
        manifest = _load(run_root / "run_manifest.json")
        if manifest.get("condition") != expected_condition:
            raise ValueError("HermesNative replicate condition differs from batch")
        if manifest.get("method_id") != "hermes-native":
            raise ValueError("HermesNative method identity is missing")
        if manifest.get("mem0_backend") != "hermes-native-semantic-v1":
            raise ValueError("HermesNative backend identity is missing")
        receipt = _load(run_root / "policy_receipt.json")
        if expected_condition == "HermesNative + AdaMem":
            _assert_complete_usage(run_root, is_static=False)
            binding = _load(run_root / "policy_binding.json")
            if binding.get("component") != "extraction" or binding.get("memory_kind") != "semantic":
                raise ValueError("HermesNative B2 binding target drift")
            if binding.get("binding_source") == "not_applicable":
                if (
                    binding.get("adamem_policy_applied") is not False
                    or binding.get("reason_code") != "semantic_extraction_surface_unavailable"
                    or receipt.get("outcome") != "not_applicable"
                ):
                    raise ValueError("HermesNative B2 not-applicable receipt is invalid")
            elif binding.get("binding_source") == "hermes-native-adamem":
                receipts = tuple(run_root.rglob("hermes_native_adamem_binding.json"))
                if not receipts:
                    raise ValueError("HermesNative B2 replicate lacks a binding receipt")
                for receipt_path in receipts:
                    receipt_payload = _load(receipt_path)
                    if (
                        receipt_payload.get("component") != "extraction"
                        or receipt_payload.get("memory_kind") != "semantic"
                        or receipt_payload.get("writer") != "hermes_native_memory_tool"
                    ):
                        raise ValueError("HermesNative binding receipt target drift")
                binding_count += len(receipts)
            else:
                raise ValueError("HermesNative B2 binding source is invalid")
        elif receipt.get("outcome") != "static":
            raise ValueError("HermesNative B0 receipt is not static")
        if expected_condition == "HermesNative_static":
            _assert_complete_usage(run_root, is_static=True)
        identities.append(manifest)

    for field in ("state_directory", "trace_directory", "artifact_directory", "port_offset"):
        values = [item.get(field) for item in identities]
        if len(values) != len(set(values)):
            raise ValueError(f"HermesNative replicate {field} is not isolated")
    if expected_condition == "HermesNative + AdaMem":
        not_applicable = [
            _load(batch_root / str(run_id) / "policy_receipt.json").get("outcome")
            == "not_applicable"
            for run_id in run_ids
        ]
        if any(not_applicable) and not all(not_applicable):
            raise ValueError("HermesNative B2 applicability must not drift between replicates")
        if not any(not_applicable) and binding_count < 3:
            raise ValueError("HermesNative B2 lacks one binding receipt per replicate")
    return {
        "schema": "rsimem-hermes-native-adamem-batch-audit-v1",
        "accepted": True,
        "condition": expected_condition,
        "replicates": len(run_ids),
        "binding_receipts": binding_count,
        "outcomes": {
            str(run_id): outcomes[run_id] for run_id in run_ids
        },
    }


__all__ = ["audit_native_batch"]
