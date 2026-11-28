from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.adamem import hermes_native_formal_aggregate as aggregate
from experiments.adamem.adamem_experiment import AdaMemCondition


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")


def _phase(score: float, total_tokens: int) -> dict[str, object]:
    return {
        "episodes": [{
            "task_id": "eval",
            "bucket": "evaluation",
            "task_score": score,
            "token_usage": {
                "input_tokens": 1,
                "output_tokens": 1,
                "total_tokens": total_tokens,
                "model_request_count": 1,
                "model_retry_count": 0,
                "model_usage_complete": True,
            },
        }],
    }


def test_formal_aggregate_uses_three_replicate_macros(monkeypatch, tmp_path: Path) -> None:
    revision = {"git_revision": "fixture", "working_tree": "frozen"}
    families = [{"family_id": f"F{index:02d}"} for index in range(26)]
    manifest = {
        "schema": aggregate.SCHEMA,
        "manifest_digest": "manifest-digest",
        "code_revision": revision,
        "families": families,
    }
    monkeypatch.setattr(aggregate, "load", lambda path: manifest)
    monkeypatch.setattr(aggregate, "audit_formal_manifest", lambda path: None)
    monkeypatch.setattr(aggregate, "audit_matched_native_family", lambda **kwargs: None)

    for index, family in enumerate(families, start=1):
        family_id = family["family_id"]
        for condition, label, phase in aggregate.CONDITIONS:
            batch_root = tmp_path / aggregate._batch_id(index, family_id, condition)
            run_ids = []
            for replicate in (1, 2, 3):
                run_id = f"run-{replicate}"
                run_ids.append(run_id)
                run_root = batch_root / run_id
                _write(batch_root / "batch_manifest.json", {"run_ids": run_ids})
                _write(run_root / "run_manifest.json", {
                    "condition": label,
                    "code_revision": revision,
                    "observed_code_revision": revision,
                    "replicate": replicate,
                    "run_id": run_id,
                })
                score = float(replicate) / 10 if condition is AdaMemCondition.MEM0_STATIC else float(replicate) / 10 + 0.1
                _write(run_root / phase / "sequence_results.json", _phase(score, 10 + replicate))
                _write(run_root / "policy_receipt.json", {"outcome": "updated" if condition is AdaMemCondition.ADAMEM_FULL_TRAJECTORY else "static", "reason_code": "fixture"})
                if condition is AdaMemCondition.ADAMEM_FULL_TRAJECTORY:
                    _write(run_root / "updater_usage.json", {
                        "usage_complete": True,
                        "input_tokens": 2,
                        "output_tokens": 1,
                        "total_tokens": 3,
                        "request_count": 1,
                        "latency_ms": 1,
                    })

    result = aggregate.aggregate_formal_run(
        manifest_path=tmp_path / "manifest.json",
        output_root=tmp_path,
    )

    assert result["accepted"] is True
    assert result["family_count"] == 26
    assert result["uncertainty_unit"] == "replicate_macro_over_frozen_families"
    b0 = result["replicate_summaries"]["HermesNative_static"]["evaluation_macro_by_replicate"]
    b2 = result["replicate_summaries"]["HermesNative + AdaMem"]["evaluation_macro_by_replicate"]
    assert b0["values"] == pytest.approx([0.1, 0.2, 0.3])
    assert b2["values"] == pytest.approx([0.2, 0.3, 0.4])
    assert b2["mean"] == pytest.approx(0.3)
    assert b2["std"] > 0
    assert result["paired_evaluation_delta_by_replicate"]["values"] == pytest.approx([0.1, 0.1, 0.1])
    assert result["b2_policy_outcomes"] == {"updated": 78}


def test_formal_aggregate_rejects_live_revision_drift(tmp_path: Path) -> None:
    revision = {"git_revision": "declared", "working_tree": "clean"}
    run_root = tmp_path / "run"
    _write(run_root / "run_manifest.json", {
        "condition": "HermesNative_static",
        "code_revision": revision,
        "observed_code_revision": {"git_revision": "live-drift", "working_tree": "clean"},
    })
    _write(run_root / "static" / "sequence_results.json", _phase(0.5, 3))
    _write(run_root / "policy_receipt.json", {"outcome": "static", "reason_code": "fixture"})
    with pytest.raises(ValueError, match="observed code revision drifted"):
        aggregate._run_record(
            run_root=run_root,
            condition=AdaMemCondition.MEM0_STATIC,
            phase="static",
            expected_revision=revision,
        )
