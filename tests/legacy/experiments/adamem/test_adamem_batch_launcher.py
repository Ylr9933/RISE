from __future__ import annotations

import json
from pathlib import Path

import pytest

import experiments.replicate_batch as launcher
from experiments.adamem.adamem_experiment import AdaMemCondition


def _inputs(tmp_path: Path):
    sequence = tmp_path / "SM01.yaml"
    sequence.write_text("name: SM01\nepisodes: []\n", encoding="utf-8")
    config = tmp_path / "config"; config.write_text("config", encoding="utf-8")
    registry = tmp_path / "registry"; registry.write_text("registry", encoding="utf-8")
    return sequence, config, registry


def test_batch_manifest_has_three_isolated_replicates(tmp_path: Path) -> None:
    sequence, config, registry = _inputs(tmp_path)
    manifest = launcher.build_batch_manifest(
        source_sequence=sequence, family_id="SM01", config=config, registry=registry,
    )
    runs = [run for run in manifest.runs if run.condition is AdaMemCondition.MEM0_STATIC]
    assert len(runs) == 3
    assert len({run.mem0_collection for run in runs}) == 3
    assert manifest.base_model == "gpt-5.6-terra"


@pytest.mark.parametrize("max_workers", (0, 4))
def test_formal_batch_rejects_out_of_range_concurrency(
    tmp_path: Path,
    max_workers: int,
) -> None:
    sequence, config, registry = _inputs(tmp_path)
    with pytest.raises(ValueError, match="between one and three"):
        launcher.run_replicate_batch(
            source_sequence=sequence, family_id="SM01", condition=AdaMemCondition.MEM0_STATIC,
            output_root=tmp_path, past_bin=tmp_path / "past", past_root=tmp_path,
            config=config, registry=registry, base_url="https://example.test/v1",
            api_key=None, batch_id="batch", cutover_label="learn-a", max_workers=max_workers,
        )


def test_batch_writes_manifest_before_replicate_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sequence, config, registry = _inputs(tmp_path)
    seen: list[Path] = []
    def fake_run(**kwargs):
        path = kwargs["output_root"] / kwargs["run"].run_id / ".." / "batch_manifest.json"
        seen.append(path.resolve())
        from experiments.adamem.adamem_runtime import AdaMemPolicyReceipt
        return type("Receipt", (), {"payload": lambda self: {"outcome": "static"}})()
    monkeypatch.setattr(launcher, "run_trajectory", fake_run)
    report = launcher.run_replicate_batch(
        source_sequence=sequence, family_id="SM01", condition=AdaMemCondition.MEM0_STATIC,
        output_root=tmp_path / "out", past_bin=tmp_path / "past", past_root=tmp_path,
        config=config, registry=registry, base_url="https://example.test/v1",
        api_key=None, batch_id="batch", cutover_label="learn-a", dry_run=True,
    )
    assert report["accepted"] is True
    assert (tmp_path / "out" / "batch" / "batch_manifest.json").is_file()
    assert len(seen) == 3
    manifest = json.loads((tmp_path / "out" / "batch" / "batch_manifest.json").read_text())
    assert manifest["condition_order"] == [AdaMemCondition.MEM0_STATIC.value]
    assert manifest["started_at"]
    assert report["provider_health"]["status"] == "healthy"
    assert report["finished_at"]


def test_batch_propagates_custom_feedback_provenance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sequence, config, registry = _inputs(tmp_path)
    seen: list[tuple[str, ...] | None] = []

    def fake_run(**kwargs):
        seen.append(kwargs["feedback_channels"])
        return type("Receipt", (), {"payload": lambda self: {"outcome": "static"}})()

    monkeypatch.setattr(launcher, "run_trajectory", fake_run)
    launcher.run_replicate_batch(
        source_sequence=sequence, family_id="SM01", condition=AdaMemCondition.MEM0_STATIC,
        output_root=tmp_path / "out", past_bin=tmp_path / "past", past_root=tmp_path,
        config=config, registry=registry, base_url="https://example.test/v1",
        api_key=None, batch_id="batch", cutover_label="learn-a", dry_run=True,
        feedback_channels={"trajectory"}, observed_code_revision={"git_revision": "fixture", "working_tree": "clean"},
    )
    manifest = json.loads((tmp_path / "out" / "batch" / "batch_manifest.json").read_text())
    assert manifest["feedback_channels"] == ["trajectory"]
    assert manifest["observed_code_revision"] == {"git_revision": "fixture", "working_tree": "clean"}
    assert seen == [("trajectory",)] * 3


def test_default_batch_records_effective_named_feedback_view(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sequence, config, registry = _inputs(tmp_path)

    def fake_run(**kwargs):
        return type("Receipt", (), {"payload": lambda self: {"outcome": "updated"}})()

    monkeypatch.setattr(launcher, "run_trajectory", fake_run)
    launcher.run_replicate_batch(
        source_sequence=sequence, family_id="SM01", condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY,
        output_root=tmp_path / "out", past_bin=tmp_path / "past", past_root=tmp_path,
        config=config, registry=registry, base_url="https://example.test/v1",
        api_key=None, batch_id="batch", cutover_label="learn-a", dry_run=True,
    )
    manifest = json.loads((tmp_path / "out" / "batch" / "batch_manifest.json").read_text())
    assert manifest["feedback_channels"] == ["trajectory"]


def test_single_replicate_retry_keeps_failed_attempt_and_resolves_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    sequence, config, registry = _inputs(tmp_path)

    def failed_run(**kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(launcher, "run_trajectory", failed_run)
    first = launcher.run_replicate_attempt(
        source_sequence=sequence, family_id="SM01", condition=AdaMemCondition.MEM0_STATIC,
        output_root=tmp_path / "attempts", past_bin=tmp_path / "past", past_root=tmp_path,
        config=config, registry=registry, base_url="https://example.test/v1", api_key=None,
        attempt_id="replicate-01-attempt-00", logical_batch_id="batch", logical_replicate=1,
        attempt_index=0, cutover_label="learn-a", dry_run=True,
    )
    assert first["accepted"] is False

    def accepted_run(**kwargs):
        return type("Receipt", (), {"payload": lambda self: {"outcome": "static"}})()

    monkeypatch.setattr(launcher, "run_trajectory", accepted_run)
    roots = {1: tmp_path / "attempts" / "replicate-01-attempt-01"}
    retry = launcher.run_replicate_attempt(
        source_sequence=sequence, family_id="SM01", condition=AdaMemCondition.MEM0_STATIC,
        output_root=tmp_path / "attempts", past_bin=tmp_path / "past", past_root=tmp_path,
        config=config, registry=registry, base_url="https://example.test/v1", api_key=None,
        attempt_id="replicate-01-attempt-01", logical_batch_id="batch", logical_replicate=1,
        attempt_index=1, retry_of=tmp_path / "attempts" / "replicate-01-attempt-00",
        cutover_label="learn-a", dry_run=True,
    )
    assert retry["accepted"] is True
    for replicate in (2, 3):
        root = tmp_path / "attempts" / f"replicate-{replicate:02d}-attempt-00"
        roots[replicate] = root
        assert launcher.run_replicate_attempt(
            source_sequence=sequence, family_id="SM01", condition=AdaMemCondition.MEM0_STATIC,
            output_root=tmp_path / "attempts", past_bin=tmp_path / "past", past_root=tmp_path,
            config=config, registry=registry, base_url="https://example.test/v1", api_key=None,
            attempt_id=root.name, logical_batch_id="batch", logical_replicate=replicate,
            attempt_index=0, cutover_label="learn-a", dry_run=True,
        )["accepted"] is True
    resolution = launcher.resolve_replicate_attempts(
        logical_batch_id="batch", condition=AdaMemCondition.MEM0_STATIC.value,
        attempt_roots=roots,
    )
    assert resolution["selected_replicates"][0]["attempt_index"] == 1
    assert (tmp_path / "attempts" / "replicate-01-attempt-00" / "attempt_result.json").is_file()
