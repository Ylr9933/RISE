from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.adamem import hermes_native_formal_launcher as launcher
from experiments.adamem.hermes_native_formal_launcher import _batch_id
from experiments.adamem.hermes_native_smoke_audit import audit_native_attempt_resolution
from experiments.adamem.adamem_experiment import AdaMemCondition


def test_formal_batch_names_are_disjoint_by_family_and_condition() -> None:
    assert _batch_id(1, "SM01_preference_adoption", AdaMemCondition.MEM0_STATIC) != _batch_id(1, "SM01_preference_adoption", AdaMemCondition.ADAMEM_FULL_TRAJECTORY)


def test_formal_suite_records_terminal_failed_progress_for_rejected_batch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    family = {
        "family_id": "F01", "config": str(tmp_path / "sequence.yaml"),
        "cutover_label": "learn-a",
    }
    manifest = {
        "schema": launcher.SCHEMA, "manifest_digest": "manifest", "families": [family],
        "code_revision": {"git_revision": "fixture"}, "base_url": "https://example.test/v1",
        "base_model": "model", "meta_agent_model": "model",
    }
    monkeypatch.setattr(launcher, "load", lambda _: manifest)
    monkeypatch.setattr(launcher, "audit_formal_manifest", lambda _: None)
    monkeypatch.setattr(launcher, "run_replicate_batch", lambda **_: {"accepted": False})

    with pytest.raises(ValueError, match="native formal batch failed"):
        launcher.run_formal_suite(
            manifest_path=tmp_path / "manifest.json", output_root=tmp_path / "runs",
            past_bin=tmp_path / "past", past_root=tmp_path, config=tmp_path / "config",
            registry=tmp_path / "registry", api_key="key",
        )

    progress = json.loads((tmp_path / "runs" / "formal_progress.json").read_text())
    assert progress["status"] == "failed"
    assert progress["failed_family"] == "F01"
    assert progress["failed_condition"] == "HermesNative_static"
    assert progress["failure_type"] == "ValueError"


def test_native_attempt_resolution_rejects_missing_selection(tmp_path: Path) -> None:
    resolution = tmp_path / "resolution.json"
    resolution.write_text(json.dumps({
        "accepted": True,
        "condition": "HermesNative_static",
        "selected_replicates": [],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="three replicates"):
        audit_native_attempt_resolution(
            resolution, expected_condition="HermesNative_static",
        )
