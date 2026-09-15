"""Fail-closed audit for a completed generic three-replicate batch."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping

from .adamem.adamem_experiment import AdaMemCondition
from .adamem.adamem_launcher import _require_accepted_phase


def _load(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"unreadable replicate batch evidence: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError("replicate batch evidence must be an object")
    return value


def audit_batch(batch_root: Path) -> dict[str, object]:
    batch_root = Path(batch_root).expanduser().resolve()
    batch, result = _load(batch_root / "batch_manifest.json"), _load(batch_root / "batch_result.json")
    condition = AdaMemCondition(batch.get("condition"))
    run_ids = batch.get("run_ids")
    if not isinstance(run_ids, list) or len(run_ids) != 3 or len(set(run_ids)) != 3:
        raise ValueError("replicate batch must contain exactly three unique IDs")
    outcomes = result.get("outcomes")
    if result.get("accepted") is not True or not isinstance(outcomes, Mapping) or set(outcomes) != set(run_ids):
        raise ValueError("replicate batch result is not accepted or complete")
    identities: list[dict[str, object]] = []
    for run_id in run_ids:
        root, manifest = batch_root / str(run_id), _load(batch_root / str(run_id) / "run_manifest.json")
        if manifest.get("condition") != condition.value or manifest.get("replicate") not in {1, 2, 3}:
            raise ValueError("replicate identity differs from batch")
        if condition is AdaMemCondition.MEM0_STATIC and (root / "static").is_dir():
            _require_accepted_phase(root / "static")
        else:
            _require_accepted_phase(root / "prefix"); _require_accepted_phase(root / "suffix")
        if condition is not AdaMemCondition.MEM0_STATIC and (root / "updater_usage.json").exists():
            usage = _load(root / "updater_usage.json")
            if usage.get("usage_complete") is not True or any(type(usage.get(key)) is not int or usage[key] < 0 for key in ("input_tokens", "output_tokens", "request_count")):
                raise ValueError("replicate updater usage is incomplete or malformed")
        identities.append(manifest)
    for field in ("state_directory", "trace_directory", "artifact_directory", "mem0_collection", "port_offset"):
        if len({item.get(field) for item in identities}) != 3:
            raise ValueError(f"replicate {field} is not isolated")
    return {"schema": "rsimem-replicate-batch-audit-v1", "accepted": True, "batch_id": batch.get("batch_id"), "condition": condition.value, "replicates": [{"run_id": item.get("run_id"), "replicate": item.get("replicate"), "outcome": outcomes[item.get("run_id")]} for item in identities]}


__all__ = ["audit_batch"]
