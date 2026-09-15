"""Provider-free materialization audit for all HermesNative B0/B2 run identities."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping

from experiments.replicate_batch import run_replicate_batch

from .adamem_experiment import AdaMemCondition
from .adamem_validation_manifest import load, write
from .hermes_native_formal_manifest import SCHEMA, audit_formal_manifest


_CONDITIONS = (
    (AdaMemCondition.MEM0_STATIC, "HermesNative_static"),
    (AdaMemCondition.ADAMEM_FULL_TRAJECTORY, "HermesNative + AdaMem"),
)


def materialize_formal_runs(
    *, manifest_path: Path, output_root: Path, past_bin: Path, past_root: Path,
    config: Path, registry: Path,
) -> dict[str, object]:
    manifest = load(manifest_path)
    if manifest.get("schema") != SCHEMA:
        raise ValueError("unsupported native formal manifest")
    audit_formal_manifest(manifest_path)
    reports = []
    for index, family in enumerate(manifest["families"], start=1):
        if not isinstance(family, Mapping):
            raise ValueError("native formal family is malformed")
        family_id = str(family["family_id"])
        conditions = []
        for condition, label in _CONDITIONS:
            batch_id = f"{index:02d}-{family_id.lower()}-{condition.value.lower()}-formal-materialization"
            report = run_replicate_batch(
                source_sequence=Path(str(family["config"])), family_id=family_id,
                condition=condition, output_root=output_root, past_bin=past_bin,
                past_root=past_root, config=config, registry=registry,
                base_url=str(manifest["base_url"]), api_key=None, batch_id=batch_id,
                cutover_label=str(family["cutover_label"]),
                base_model=str(manifest["base_model"]), meta_agent_model=str(manifest["meta_agent_model"]),
                dry_run=True, max_workers=3, code_revision=manifest["code_revision"],
                native_hermes=True, condition_label=label,
            )
            if report.get("accepted") is not True:
                raise ValueError(f"formal materialization failed: {family_id}/{condition.value}")
            batch = json.loads((output_root / batch_id / "batch_manifest.json").read_text(encoding="utf-8"))
            run_ids = batch.get("run_ids")
            if not isinstance(run_ids, list) or len(run_ids) != 3:
                raise ValueError("formal materialization replicate identity drift")
            for run_id in run_ids:
                run = json.loads((output_root / batch_id / str(run_id) / "run_manifest.json").read_text(encoding="utf-8"))
                if run.get("method_id") != "hermes-native" or run.get("mem0_backend") != "hermes-native-semantic-v1":
                    raise ValueError("formal materialization native backend drift")
                if run.get("code_revision") != manifest["code_revision"]:
                    raise ValueError("formal materialization code revision drift")
            conditions.append({"condition": label, "batch_id": batch_id, "replicates": 3})
        reports.append({"family_id": family_id, "conditions": conditions})
    result = {"schema": "rsimem-hermes-native-adamem-formal-materialization-v1", "accepted": True, "provider_free": True, "formal_manifest": str(manifest_path.resolve()), "formal_manifest_digest": manifest["manifest_digest"], "family_count": len(reports), "condition_count": 2, "replicate_count": 3, "run_identity_count": len(reports) * 2 * 3, "families": reports}
    write(output_root / "formal_materialization.json", result)
    return result


__all__ = ["materialize_formal_runs"]
