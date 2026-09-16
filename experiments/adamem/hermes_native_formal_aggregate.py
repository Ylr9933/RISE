"""Aggregate accepted HermesNative B0/B2 formal artifacts by replicate."""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

from .adamem_experiment import AdaMemCondition
from .adamem_validation_manifest import load, write
from .hermes_native_formal_audit import audit_matched_native_family
from .hermes_native_formal_manifest import SCHEMA, audit_formal_manifest


CONDITIONS = (
    (AdaMemCondition.MEM0_STATIC, "HermesNative_static", "static"),
    (AdaMemCondition.ADAMEM_FULL_TRAJECTORY, "HermesNative + AdaMem", "suffix"),
)


def _batch_id(index: int, family_id: str, condition: AdaMemCondition) -> str:
    return f"{index:02d}-{family_id.lower()}-{condition.value.lower()}-hermes-native-formal"


def _read(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"formal aggregate evidence is unreadable: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"formal aggregate evidence must be an object: {path}")
    return value


def _mean_std(values: list[float]) -> dict[str, Any]:
    return {
        "values": values,
        "mean": statistics.fmean(values) if values else None,
        "std": statistics.stdev(values) if len(values) > 1 else (0.0 if values else None),
    }


def _score_map(path: Path) -> dict[str, float]:
    result = _read(path)
    episodes = result.get("episodes")
    if not isinstance(episodes, list):
        raise ValueError(f"formal phase lacks episodes: {path}")
    scores: dict[str, float] = {}
    for episode in episodes:
        if not isinstance(episode, Mapping) or episode.get("bucket") != "evaluation":
            continue
        task_id = episode.get("task_id")
        score = episode.get("task_score")
        if not isinstance(task_id, str) or not task_id or task_id in scores:
            raise ValueError(f"formal evaluation task identity is invalid: {path}")
        if not isinstance(score, (int, float)) or isinstance(score, bool) or not math.isfinite(float(score)):
            raise ValueError(f"formal evaluation score is invalid: {path}")
        scores[task_id] = float(score)
    if not scores:
        raise ValueError(f"formal phase has no evaluation scores: {path}")
    return scores


def _usage(path: Path) -> dict[str, int]:
    result = _read(path)
    episodes = result.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        raise ValueError(f"formal phase lacks usage episodes: {path}")
    totals = {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "model_request_count": 0,
        "model_retry_count": 0,
    }
    for episode in episodes:
        if not isinstance(episode, Mapping):
            raise ValueError(f"formal usage episode is malformed: {path}")
        usage = episode.get("token_usage")
        if not isinstance(usage, Mapping) or usage.get("model_usage_complete") is not True:
            raise ValueError(f"formal phase usage is incomplete: {path}")
        for field in totals:
            value = usage.get(field)
            if type(value) is not int or value < 0:
                raise ValueError(f"formal phase usage field is invalid: {path}")
            totals[field] += value
    return totals


def _run_record(
    *,
    run_root: Path,
    condition: AdaMemCondition,
    phase: str,
    expected_revision: Mapping[str, object],
) -> dict[str, Any]:
    manifest = _read(run_root / "run_manifest.json")
    if manifest.get("condition") != next(label for item, label, _ in CONDITIONS if item is condition):
        raise ValueError("formal run condition drifted")
    if manifest.get("code_revision") != dict(expected_revision):
        raise ValueError("formal run code revision drifted")
    observed = manifest.get("observed_code_revision")
    if not isinstance(observed, Mapping):
        raise ValueError("formal run lacks observed code revision")
    if observed != dict(expected_revision):
        raise ValueError("formal run observed code revision drifted")
    scores = _score_map(run_root / phase / "sequence_results.json")
    usage = _usage(run_root / phase / "sequence_results.json")
    receipt = _read(run_root / "policy_receipt.json")
    updater = None
    if condition is AdaMemCondition.ADAMEM_FULL_TRAJECTORY:
        updater = _read(run_root / "updater_usage.json")
        if updater.get("usage_complete") is not True:
            raise ValueError("formal updater usage is incomplete")
        for field in ("input_tokens", "output_tokens", "total_tokens", "request_count", "latency_ms"):
            if type(updater.get(field)) is not int or updater[field] < 0:
                raise ValueError("formal updater usage is malformed")
    return {
        "replicate": manifest.get("replicate"),
        "run_id": manifest.get("run_id"),
        "scores": scores,
        "usage": usage,
        "policy_outcome": receipt.get("outcome"),
        "reason_code": receipt.get("reason_code"),
        "policy_version": receipt.get("candidate_policy_version"),
        "updater_usage": updater,
    }


def _macro(values: Mapping[str, float]) -> float:
    if not values:
        raise ValueError("cannot compute an empty formal macro score")
    return statistics.fmean(values.values())


def aggregate_formal_run(*, manifest_path: Path, output_root: Path, output_path: Path | None = None) -> dict[str, Any]:
    """Audit and aggregate one completed formal 26-family provider run.

    The family rows remain available for provenance, but every reported
    uncertainty summary has exactly three observations: one macro value per
    replicate across the frozen family set.
    """
    manifest = load(manifest_path)
    if manifest.get("schema") != SCHEMA:
        raise ValueError("unsupported HermesNative formal manifest")
    audit_formal_manifest(manifest_path)
    expected_revision = manifest.get("code_revision")
    if not isinstance(expected_revision, Mapping):
        raise ValueError("formal manifest lacks code revision")
    output_root = output_root.expanduser().resolve()
    family_reports: dict[str, Any] = {}
    per_condition: dict[str, dict[int, list[float]]] = {
        label: {1: [], 2: [], 3: []} for _, label, _ in CONDITIONS
    }
    per_delta: dict[int, list[float]] = {1: [], 2: [], 3: []}
    cost_by_condition: dict[str, dict[int, list[int]]] = {
        label: {1: [], 2: [], 3: []} for _, label, _ in CONDITIONS
    }
    outcome_counts: Counter[str] = Counter()
    for index, family in enumerate(manifest["families"], start=1):
        family_id = str(family["family_id"])
        roots: dict[AdaMemCondition, Path] = {}
        records: dict[AdaMemCondition, list[dict[str, Any]]] = {}
        for condition, label, phase in CONDITIONS:
            root = output_root / _batch_id(index, family_id, condition)
            audit_matched_native_family(
                family_id=family_id,
                b0_root=roots.get(AdaMemCondition.MEM0_STATIC, root),
                b2_root=root,
            ) if condition is AdaMemCondition.ADAMEM_FULL_TRAJECTORY else None
            batch = _read(root / "batch_manifest.json")
            run_ids = batch.get("run_ids")
            if not isinstance(run_ids, list) or len(run_ids) != 3:
                raise ValueError(f"formal batch has incomplete replicates: {family_id}/{label}")
            roots[condition] = root
            records[condition] = sorted(
                (
                    _run_record(
                        run_root=root / str(run_id),
                        condition=condition,
                        phase=phase,
                        expected_revision=expected_revision,
                    )
                    for run_id in run_ids
                ),
                key=lambda row: row["replicate"],
            )
        b0_by_rep = {row["replicate"]: row for row in records[AdaMemCondition.MEM0_STATIC]}
        b2_by_rep = {row["replicate"]: row for row in records[AdaMemCondition.ADAMEM_FULL_TRAJECTORY]}
        if set(b0_by_rep) != {1, 2, 3} or set(b2_by_rep) != {1, 2, 3}:
            raise ValueError(f"formal family replicate identity is incomplete: {family_id}")
        deltas: dict[str, dict[str, float]] = {}
        for replicate in (1, 2, 3):
            b0_scores = b0_by_rep[replicate]["scores"]
            b2_scores = b2_by_rep[replicate]["scores"]
            common = sorted(set(b0_scores) & set(b2_scores))
            if not common:
                raise ValueError(f"formal family has no matched evaluation task: {family_id}")
            delta = {task: b2_scores[task] - b0_scores[task] for task in common}
            deltas[str(replicate)] = delta
            per_condition["HermesNative_static"][replicate].append(_macro(b0_scores))
            per_condition["HermesNative + AdaMem"][replicate].append(_macro(b2_scores))
            per_delta[replicate].append(statistics.fmean(delta.values()))
            cost_by_condition["HermesNative_static"][replicate].append(b0_by_rep[replicate]["usage"]["total_tokens"])
            b2_cost = b2_by_rep[replicate]["usage"]["total_tokens"]
            updater = b2_by_rep[replicate]["updater_usage"]
            cost_by_condition["HermesNative + AdaMem"][replicate].append(
                b2_cost + (updater["total_tokens"] if updater is not None else 0)
            )
            outcome_counts[str(b2_by_rep[replicate]["policy_outcome"])] += 1
        family_reports[family_id] = {
            "conditions": {
                label: records[condition] for condition, label, _ in CONDITIONS
            },
            "paired_deltas_by_replicate": deltas,
        }

    replicate_summaries: dict[str, Any] = {}
    for label, values_by_rep in per_condition.items():
        replicate_values = [statistics.fmean(values_by_rep[rep]) for rep in (1, 2, 3)]
        costs = [sum(cost_by_condition[label][rep]) for rep in (1, 2, 3)]
        replicate_summaries[label] = {
            "evaluation_macro_by_replicate": _mean_std(replicate_values),
            "total_tokens_by_replicate": _mean_std([float(value) for value in costs]),
        }
    delta_values = [statistics.fmean(per_delta[rep]) for rep in (1, 2, 3)]
    result: dict[str, Any] = {
        "schema": "rsimem-hermes-native-adamem-formal-aggregate-v1",
        "accepted": True,
        "formal_manifest": str(manifest_path.expanduser().resolve()),
        "formal_manifest_digest": manifest["manifest_digest"],
        "family_count": len(family_reports),
        "replicate_count": 3,
        "conditions": [label for _, label, _ in CONDITIONS],
        "uncertainty_unit": "replicate_macro_over_frozen_families",
        "replicate_summaries": replicate_summaries,
        "paired_evaluation_delta_by_replicate": _mean_std(delta_values),
        "b2_policy_outcomes": dict(sorted(outcome_counts.items())),
        "families": family_reports,
        "main_table_eligible": True,
        "main_table_note": "Use replicate-level mean +/- sample standard deviation; do not treat family rows as independent uncertainty observations.",
    }
    if output_path is not None:
        write(output_path, result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = aggregate_formal_run(
        manifest_path=args.manifest,
        output_root=args.output_root,
        output_path=args.output,
    )
    print(json.dumps({key: result[key] for key in ("accepted", "family_count", "replicate_count", "b2_policy_outcomes")}, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["aggregate_formal_run"]
