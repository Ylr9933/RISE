"""Run the frozen HermesNative B0/B2 matrix one fail-closed family at a time."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping

from experiments.replicate_batch import run_replicate_batch

from .adamem_experiment import AdaMemCondition
from .adamem_validation_manifest import load, write
from .hermes_native_formal_audit import audit_matched_native_family
from .hermes_native_formal_manifest import SCHEMA, audit_formal_manifest


def _batch_id(index: int, family_id: str, condition: AdaMemCondition) -> str:
    return f"{index:02d}-{family_id.lower()}-{condition.value.lower()}-hermes-native-formal"


def _record_failure(
    *, progress: dict[str, object], output_root: Path, family_id: str,
    condition: str, batch_root: Path | None, error: Exception,
) -> None:
    """Persist a terminal, provenance-preserving stop instead of stale progress."""
    progress.update({
        "status": "failed",
        "failed_family": family_id,
        "failed_condition": condition,
        "failure_type": type(error).__name__,
        "failure_message": str(error),
        "failed_batch_root": str(batch_root.resolve()) if batch_root else None,
    })
    write(output_root / "formal_progress.json", progress)


def run_formal_suite(
    *, manifest_path: Path, output_root: Path, past_bin: Path, past_root: Path,
    config: Path, registry: Path, api_key: str | None,
    suffix_policy: str = "updated",
) -> dict[str, object]:
    manifest = load(manifest_path)
    if manifest.get("schema") != SCHEMA:
        raise ValueError("unsupported HermesNative formal manifest")
    audit_formal_manifest(manifest_path)
    progress: dict[str, object] = {"schema": "rsimem-hermes-native-adamem-formal-progress-v1", "manifest_digest": manifest["manifest_digest"], "status": "running", "families": []}
    write(output_root / "formal_progress.json", progress)
    code_revision = manifest.get("code_revision")
    if not isinstance(code_revision, Mapping):
        raise ValueError("native formal manifest lacks code revision")
    for index, family in enumerate(manifest["families"], start=1):
        if not isinstance(family, Mapping):
            raise ValueError("native formal family is malformed")
        family_id = str(family["family_id"])
        roots: dict[str, Path] = {}
        for condition, label in ((AdaMemCondition.MEM0_STATIC, "HermesNative_static"), (AdaMemCondition.ADAMEM_FULL_TRAJECTORY, "HermesNative + AdaMem")):
            batch_id = _batch_id(index, family_id, condition)
            root = output_root / batch_id
            try:
                if (root / "batch_result.json").is_file():
                    result = json.loads((root / "batch_result.json").read_text(encoding="utf-8"))
                    if result.get("accepted") is not True:
                        raise ValueError(f"existing native formal batch is not accepted: {family_id}/{label}")
                else:
                    result = run_replicate_batch(
                        source_sequence=Path(str(family["config"])), family_id=family_id,
                        condition=condition, output_root=output_root, past_bin=past_bin,
                        past_root=past_root, config=config, registry=registry,
                        base_url=str(manifest["base_url"]), api_key=api_key, batch_id=batch_id,
                        cutover_label=str(family["cutover_label"]),
                        base_model=str(manifest["base_model"]), meta_agent_model=str(manifest["meta_agent_model"]),
                        max_workers=1, code_revision=code_revision, native_hermes=True,
                        condition_label=label, suffix_policy=suffix_policy,
                    )
                if result.get("accepted") is not True:
                    raise ValueError(f"native formal batch failed: {family_id}/{label}")
            except Exception as exc:
                _record_failure(
                    progress=progress, output_root=output_root, family_id=family_id,
                    condition=label, batch_root=root, error=exc,
                )
                raise
            roots[label] = root
        try:
            audit = audit_matched_native_family(family_id=family_id, b0_root=roots["HermesNative_static"], b2_root=roots["HermesNative + AdaMem"])
        except Exception as exc:
            _record_failure(
                progress=progress, output_root=output_root, family_id=family_id,
                condition="matched_audit", batch_root=None, error=exc,
            )
            raise
        write(output_root / f"{index:02d}-{family_id.lower()}-matched-audit.json", audit)
        progress["families"].append({"family_id": family_id, "accepted": True, "b0": str(roots["HermesNative_static"]), "b2": str(roots["HermesNative + AdaMem"])})
        write(output_root / "formal_progress.json", progress)
    progress["status"] = "completed"
    write(output_root / "formal_progress.json", progress)
    return progress


__all__ = ["run_formal_suite"]
