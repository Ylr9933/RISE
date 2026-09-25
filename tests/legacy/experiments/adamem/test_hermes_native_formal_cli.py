from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from experiments.adamem.adamem_validation_manifest import VALIDATION_FAMILIES
from experiments.adamem.hermes_native_formal_cli import main
from experiments.adamem.hermes_native_formal_manifest import audit_formal_manifest


def _source_manifest(tmp_path: Path) -> Path:
    """A minimal source formal manifest with the schema build_formal_manifest requires."""
    records = []
    for index, family_id in enumerate(VALIDATION_FAMILIES):
        config = tmp_path / f"family-{index}.yaml"
        config.write_text("episodes: []\n", encoding="utf-8")
        records.append({
            "family_id": family_id, "config": str(config),
            "config_digest": hashlib.sha256(config.read_bytes()).hexdigest(),
            "cutover_label": "learn", "category": "fixture",
        })
    source = tmp_path / "source.json"
    source.write_text(json.dumps({
        "schema": "rsimem-adamem-full-suite-formal-manifest-v1",
        "replicate_count": 3, "formal_manifest_digest": "source", "families": records,
    }), encoding="utf-8")
    return source


def test_build_manifest_cli_writes_an_auditable_manifest(tmp_path: Path, capsys) -> None:
    source = _source_manifest(tmp_path)
    output_root = tmp_path / "out"
    code = main([
        "build-manifest", "--source-formal-manifest", str(source),
        "--output-root", str(output_root), "--base-url", "https://example.test/v1",
    ])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    target = output_root / "formal_manifest.json"
    assert Path(report["manifest"]) == target
    assert audit_formal_manifest(target)["accepted"] is True
    assert report["family_count"] == 26


def test_audit_manifest_cli_accepts_a_frozen_manifest(tmp_path: Path, capsys) -> None:
    source = _source_manifest(tmp_path)
    output_root = tmp_path / "out"
    main(["build-manifest", "--source-formal-manifest", str(source), "--output-root", str(output_root)])
    capsys.readouterr()
    assert main(["audit-manifest", "--manifest", str(output_root / "formal_manifest.json")]) == 0
    assert json.loads(capsys.readouterr().out)["accepted"] is True


def _write_run(
    root: Path, *, name: str, batch: str = "batch", condition: str = "HermesNative + AdaMem",
    reason_code: str | None = None, gate_field: bool = True,
) -> None:
    """Mirror the on-disk layout: <runs-root>/<batch-id>/adamem-run.<hash>/."""
    run = root / batch / name
    run.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {"condition": condition, "run_id": name}
    if gate_field:
        manifest.update({
            "output_decision_gate": "none",
            "declared_persistence_surfaces": ["memory"],
            "declared_persistence_surfaces_complete": True,
            "declared_surface_is_semantic_only": True,
        })
    (run / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    binding: dict[str, object] = {"binding_source": "hermes-native-adamem"}
    if reason_code:
        binding = {"binding_source": "not_applicable", "reason_code": reason_code}
    (run / "policy_binding.json").write_text(json.dumps(binding), encoding="utf-8")


def test_verify_cli_accepts_runs_without_an_output_gate(tmp_path: Path, capsys) -> None:
    root = tmp_path / "runs"
    _write_run(root, name="adamem-run.a")
    _write_run(root, name="adamem-run.b", condition="HermesNative_static")
    assert main(["verify", "--runs-root", str(root)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["accepted"] is True
    assert report["b2_run_count"] == 1
    assert report["gated_b2_run_count"] == 0


@pytest.mark.parametrize("reason", [
    "semantic_extraction_surface_unavailable",
])
def test_verify_cli_rejects_declared_metadata_abstention(tmp_path: Path, capsys, reason: str) -> None:
    root = tmp_path / "runs"
    _write_run(root, name="adamem-run.a", reason_code=reason, gate_field=False)
    assert main(["verify", "--runs-root", str(root)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["accepted"] is False
    assert report["declared_metadata_abstentions"] == 1
    assert report["gated_b2_run_count"] == 1


def test_verify_cli_rejects_an_empty_runs_root(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit):
        main(["verify", "--runs-root", str(empty)])


def test_run_subcommand_requires_the_api_key_environment(tmp_path: Path, monkeypatch, capsys) -> None:
    source = _source_manifest(tmp_path)
    output_root = tmp_path / "out"
    main(["build-manifest", "--source-formal-manifest", str(source), "--output-root", str(output_root)])
    capsys.readouterr()
    monkeypatch.delenv("RSIMEM_TEST_ABSENT_KEY", raising=False)
    with pytest.raises(SystemExit):
        main([
            "run", "--manifest", str(output_root / "formal_manifest.json"),
            "--past-bin", str(tmp_path / "past"),
            "--api-key-env", "RSIMEM_TEST_ABSENT_KEY",
        ])
