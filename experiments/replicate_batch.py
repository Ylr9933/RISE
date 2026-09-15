"""Generic fail-closed three-replicate experiment batch runner."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

import yaml

from .adamem.adamem_experiment import AdaMemComparisonManifest, AdaMemCondition, AdaMemRunSpec
from .adamem.adamem_launcher import run_trajectory


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=True, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def build_batch_manifest(
    *, source_sequence: Path, family_id: str, config: Path, registry: Path,
    base_model: str = "gpt-5.6-luna", meta_agent_model: str = "gpt-5.6-luna",
    token_budget: int = 4096, update_budget: int = 1, replicate_count: int = 3,
    temperature: float = 0.0,
) -> AdaMemComparisonManifest:
    """Construct the immutable B0/B2 comparison identity before execution."""
    if replicate_count != 3:
        raise ValueError("formal replicate batch requires exactly three replicates")
    source = yaml.safe_load(source_sequence.read_text(encoding="utf-8"))
    if not isinstance(source, Mapping):
        raise ValueError("replicate batch source sequence is invalid")
    return AdaMemComparisonManifest.create(
        family_id=family_id, train_sequence_id=source_sequence.stem + ".train",
        n_plus_one_sequence_id=source_sequence.stem + ".n_plus_one",
        fixture_digest=_digest(source_sequence), base_model=base_model,
        meta_agent_model=meta_agent_model, token_budget=token_budget,
        update_budget=update_budget, replicate_count=replicate_count, temperature=temperature,
    )


def run_replicate_batch(
    *, source_sequence: Path, family_id: str, condition: AdaMemCondition,
    output_root: Path, past_bin: Path, past_root: Path, config: Path, registry: Path,
    base_url: str, api_key: str | None, batch_id: str, cutover_label: str,
    base_model: str = "gpt-5.6-luna", meta_agent_model: str = "gpt-5.6-luna",
    replicate_count: int = 3, temperature: float = 0.0, dry_run: bool = False,
    max_workers: int = 3, code_revision: Mapping[str, object] | None = None,
    native_hermes: bool = False, condition_label: str | None = None,
) -> dict[str, object]:
    """Run one B0 or B2 condition with isolated, bounded replicates."""
    if type(max_workers) is not int or not 1 <= max_workers <= 3:
        raise ValueError("replicate batch concurrency must be between one and three")
    condition = AdaMemCondition(condition)
    manifest = build_batch_manifest(
        source_sequence=source_sequence, family_id=family_id, config=config, registry=registry,
        base_model=base_model, meta_agent_model=meta_agent_model,
        replicate_count=replicate_count, temperature=temperature,
    )
    batch_root, started_at = output_root / batch_id, datetime.now(timezone.utc).isoformat()
    runs = tuple(run for run in manifest.runs if run.condition is condition)
    label = condition_label or condition.value
    _write(batch_root / "batch_manifest.json", {
        "schema": "rsimem-replicate-batch-v1", "batch_id": batch_id, "condition": label,
        "manifest": manifest.payload(), "replicate_count": replicate_count,
        "max_workers": max_workers, "run_ids": [run.run_id for run in runs],
        "started_at": started_at, "condition_order": [label], "retry_reason": None,
    })

    def execute(run: AdaMemRunSpec):
        return run_trajectory(
            source_sequence=source_sequence, run=run, condition=condition,
            cutover_label=cutover_label, output_root=batch_root, past_bin=past_bin,
            past_root=past_root, config=config, registry=registry, base_model=base_model,
            meta_agent_model=meta_agent_model, base_url=base_url, api_key=api_key,
            update_budget=1, temperature=temperature,
            port_offset=20000 + (run.replicate - 1) * 100, dry_run=dry_run,
            code_revision=code_revision, native_hermes=native_hermes,
            condition_label=condition_label,
        )

    outcomes: dict[str, object] = {}
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="replicate") as pool:
        futures = {pool.submit(execute, run): run for run in runs}
        for future in as_completed(futures):
            run = futures[future]
            try:
                outcomes[run.run_id] = future.result().payload()
            except Exception as exc:
                outcomes[run.run_id] = {"status": "infrastructure_failure", "error_type": type(exc).__name__}
    accepted = len(outcomes) == len(runs) and all(
        isinstance(value, Mapping) and value.get("status") != "infrastructure_failure"
        for value in outcomes.values()
    )
    report = {
        "schema": "rsimem-replicate-batch-result-v1", "batch_id": batch_id,
        "condition": label, "accepted": accepted, "outcomes": outcomes,
        "started_at": started_at, "finished_at": datetime.now(timezone.utc).isoformat(),
        "condition_order": [condition.value],
        "provider_health": {"status": "healthy" if accepted else "degraded", "evidence": "complete_run_usage" if accepted else "infrastructure_failure"},
        "retry_reason": None, "code_revision": dict(code_revision or {}),
    }
    _write(batch_root / "batch_result.json", report)
    return report


__all__ = ["build_batch_manifest", "run_replicate_batch"]
