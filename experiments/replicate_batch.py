"""Generic fail-closed three-replicate experiment batch runner."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from .adamem.adamem_experiment import (
    AdaMemComparisonManifest,
    AdaMemCondition,
    AdaMemRunSpec,
    feedback_view_for_condition,
)
from .adamem.adamem_launcher import _observed_code_revision, run_trajectory
from .adamem.adamem_runtime import _channel_digest
from rsimem.memory_systems.adamem.adapter import AdaMemFeedbackView, resolve_feedback_channels


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=True, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def _read(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"replicate attempt evidence is unreadable: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"replicate attempt evidence must be an object: {path}")
    return value


def build_batch_manifest(
    *, source_sequence: Path, family_id: str, config: Path, registry: Path,
    base_model: str = "gpt-5.6-terra", meta_agent_model: str = "gpt-5.6-terra",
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
    base_model: str = "gpt-5.6-terra", meta_agent_model: str = "gpt-5.6-terra",
    replicate_count: int = 3, temperature: float = 0.0, dry_run: bool = False,
    max_workers: int = 3, code_revision: Mapping[str, object] | None = None,
    native_hermes: bool = False, condition_label: str | None = None,
    feedback_channels: Iterable[str] | None = None,
    observed_code_revision: Mapping[str, object] | None = None,
    suffix_policy: str = "updated",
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
    declared_view = feedback_view_for_condition(condition)
    selected_channels = tuple(sorted(resolve_feedback_channels(
        feedback_view=AdaMemFeedbackView.CUSTOM, channels=feedback_channels,
    ))) if feedback_channels is not None else tuple(sorted(
        resolve_feedback_channels(feedback_view=declared_view)
    )) if declared_view is not None else ()
    explicit_channels = selected_channels if feedback_channels is not None else None
    observed_revision = dict(observed_code_revision or _observed_code_revision())
    batch_root, started_at = output_root / batch_id, datetime.now(timezone.utc).isoformat()
    runs = tuple(run for run in manifest.runs if run.condition is condition)
    label = condition_label or condition.value
    _write(batch_root / "batch_manifest.json", {
        "schema": "rsimem-replicate-batch-v1", "batch_id": batch_id, "condition": label,
        "manifest": manifest.payload(), "replicate_count": replicate_count,
        "max_workers": max_workers, "run_ids": [run.run_id for run in runs],
        "started_at": started_at, "condition_order": [label], "retry_reason": None,
        "feedback_channels": list(selected_channels),
        "feedback_channel_digest": _channel_digest(selected_channels),
        "observed_code_revision": observed_revision,
        # Which policy governed the suffix.  Recorded because two arms differing only
        # here are the operator comparison, and a batch that does not say which it ran
        # cannot be paired afterwards.
        "suffix_policy": suffix_policy,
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
            feedback_channels=explicit_channels,
            observed_code_revision=observed_revision,
            suffix_policy=suffix_policy,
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
        "feedback_channels": list(selected_channels),
        "observed_code_revision": observed_revision,
    }
    _write(batch_root / "batch_result.json", report)
    return report


def run_replicate_attempt(
    *, source_sequence: Path, family_id: str, condition: AdaMemCondition,
    output_root: Path, past_bin: Path, past_root: Path, config: Path, registry: Path,
    base_url: str, api_key: str | None, attempt_id: str, logical_batch_id: str,
    logical_replicate: int, attempt_index: int, cutover_label: str,
    base_model: str = "gpt-5.6-terra", meta_agent_model: str = "gpt-5.6-terra",
    temperature: float = 0.0, dry_run: bool = False,
    code_revision: Mapping[str, object] | None = None, native_hermes: bool = False,
    condition_label: str | None = None, retry_of: Path | None = None,
    feedback_channels: Iterable[str] | None = None,
    observed_code_revision: Mapping[str, object] | None = None,
    suffix_policy: str = "updated",
) -> dict[str, object]:
    """Run one isolated logical replicate without overwriting prior attempts.

    Formal evidence may select an accepted retry attempt for one logical
    replicate, but the failed attempt stays immutable provenance.
    """
    if logical_replicate not in {1, 2, 3}:
        raise ValueError("logical replicate must be between one and three")
    if attempt_index not in {0, 1}:
        raise ValueError("replicate retry permits only attempt zero or one")
    if (attempt_index == 0) != (retry_of is None):
        raise ValueError("retry provenance must match replicate attempt index")
    condition = AdaMemCondition(condition)
    manifest = build_batch_manifest(
        source_sequence=source_sequence, family_id=family_id, config=config, registry=registry,
        base_model=base_model, meta_agent_model=meta_agent_model, temperature=temperature,
    )
    run = next(
        item for item in manifest.runs
        if item.condition is condition and item.replicate == logical_replicate
    )
    root = output_root / attempt_id
    label = condition_label or condition.value
    declared_view = feedback_view_for_condition(condition)
    selected_channels = tuple(sorted(resolve_feedback_channels(
        feedback_view=AdaMemFeedbackView.CUSTOM, channels=feedback_channels,
    ))) if feedback_channels is not None else tuple(sorted(
        resolve_feedback_channels(feedback_view=declared_view)
    )) if declared_view is not None else ()
    explicit_channels = selected_channels if feedback_channels is not None else None
    observed_revision = dict(observed_code_revision or _observed_code_revision())
    attempt_manifest = {
        "schema": "rsimem-replicate-attempt-v1",
        "attempt_id": attempt_id,
        "logical_batch_id": logical_batch_id,
        "logical_replicate": logical_replicate,
        "attempt_index": attempt_index,
        "retry_of": str(retry_of.resolve()) if retry_of is not None else None,
        "condition": label,
        "run_id": run.run_id,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "code_revision": dict(code_revision or {}),
        "feedback_channels": list(selected_channels),
        "observed_code_revision": observed_revision,
    }
    _write(root / "attempt_manifest.json", attempt_manifest)
    try:
        receipt = run_trajectory(
            source_sequence=source_sequence, run=run, condition=condition,
            cutover_label=cutover_label, output_root=root, past_bin=past_bin,
            past_root=past_root, config=config, registry=registry, base_model=base_model,
            meta_agent_model=meta_agent_model, base_url=base_url, api_key=api_key,
            update_budget=1, temperature=temperature,
            port_offset=20000 + (logical_replicate - 1) * 100, dry_run=dry_run,
            code_revision=code_revision, native_hermes=native_hermes,
            condition_label=condition_label,
            feedback_channels=explicit_channels,
            observed_code_revision=observed_revision,
            suffix_policy=suffix_policy,
        )
        outcome: dict[str, object] = receipt.payload()
        accepted = True
    except Exception as exc:
        outcome = {"status": "infrastructure_failure", "error_type": type(exc).__name__}
        accepted = False
    result = {
        "schema": "rsimem-replicate-attempt-result-v1",
        "attempt_id": attempt_id,
        "logical_batch_id": logical_batch_id,
        "logical_replicate": logical_replicate,
        "attempt_index": attempt_index,
        "accepted": accepted,
        "outcome": outcome,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }
    _write(root / "attempt_result.json", result)
    return result


def resolve_replicate_attempts(
    *, logical_batch_id: str, condition: str, attempt_roots: Mapping[int, Path],
    output_path: Path | None = None,
) -> dict[str, object]:
    """Select exactly one accepted attempt per logical replicate for audit."""
    if set(attempt_roots) != {1, 2, 3}:
        raise ValueError("replicate resolution requires all three logical replicates")
    selected: list[dict[str, object]] = []
    for replicate in (1, 2, 3):
        root = Path(attempt_roots[replicate]).expanduser().resolve()
        manifest, result = _read(root / "attempt_manifest.json"), _read(root / "attempt_result.json")
        if (
            manifest.get("logical_batch_id") != logical_batch_id
            or result.get("logical_batch_id") != logical_batch_id
            or manifest.get("logical_replicate") != replicate
            or result.get("logical_replicate") != replicate
            or manifest.get("condition") != condition
            or result.get("accepted") is not True
        ):
            raise ValueError("replicate resolution contains an invalid selected attempt")
        selected.append({
            "logical_replicate": replicate,
            "attempt_index": manifest["attempt_index"],
            "attempt_root": str(root),
            "run_id": manifest["run_id"],
        })
    resolution = {
        "schema": "rsimem-replicate-attempt-resolution-v1",
        "accepted": True,
        "logical_batch_id": logical_batch_id,
        "condition": condition,
        "selected_replicates": selected,
    }
    if output_path is not None:
        _write(output_path, resolution)
    return resolution


__all__ = [
    "build_batch_manifest", "resolve_replicate_attempts", "run_replicate_attempt",
    "run_replicate_batch",
]
