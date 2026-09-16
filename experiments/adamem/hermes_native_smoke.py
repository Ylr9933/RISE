"""Run the bounded four-family HermesNative + AdaMem smoke."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Mapping

from experiments.replicate_batch import run_replicate_batch
from .adamem_experiment import AdaMemCondition
from .hermes_native_smoke_audit import audit_native_batch
from .adamem_validation_manifest import load, write


SMOKE_FAMILIES = (
    "SM01_preference_adoption",
    "EP01_prior_case_recall",
    "PC01_sop_bootstrap_01",
    "PG01_release_decision_followup",
)


def _assert_native_batch(root: Path, expected_condition: str, dry_run: bool) -> dict[str, object]:
    batch = json.loads((root / "batch_manifest.json").read_text(encoding="utf-8"))
    if batch.get("condition") != expected_condition or batch.get("max_workers") != 1:
        raise ValueError("HermesNative smoke batch identity drift")
    run_ids = batch.get("run_ids")
    if not isinstance(run_ids, list) or len(run_ids) != 3:
        raise ValueError("HermesNative smoke must contain three replicates")
    manifests = []
    binding_receipts = 0
    for run_id in run_ids:
        run_root = root / str(run_id)
        manifest = json.loads((run_root / "run_manifest.json").read_text(encoding="utf-8"))
        if manifest.get("condition") != expected_condition:
            raise ValueError("HermesNative run condition drift")
        if manifest.get("mem0_backend") != "hermes-native-semantic-v1":
            raise ValueError("HermesNative smoke backend drift")
        if manifest.get("method_id") != "hermes-native":
            raise ValueError("HermesNative smoke method drift")
        binding_paths = list(run_root.rglob("hermes_native_adamem_binding.json"))
        binding_receipts += len(binding_paths)
        manifests.append(manifest)
    identities = [
        tuple(item.get(key) for key in ("state_directory", "trace_directory", "artifact_directory", "port_offset"))
        for item in manifests
    ]
    if len(identities) != len(set(identities)):
        raise ValueError("HermesNative smoke replicate isolation drift")
    return {
        "condition": expected_condition,
        "replicates": len(manifests),
        "binding_receipts": binding_receipts,
        "provider_free": dry_run,
    }


def run_smoke(
    *, formal_manifest: Path, output_root: Path, past_bin: Path, past_root: Path,
    config: Path, registry: Path, base_url: str, api_key: str | None,
    base_model: str = "gpt-5.6-terra", meta_agent_model: str = "gpt-5.6-terra",
    dry_run: bool = False,
) -> dict[str, object]:
    formal = load(formal_manifest)
    records = {
        str(item["family_id"]): item
        for item in formal.get("families", ())
        if isinstance(item, Mapping)
    }
    smoke_root = output_root.resolve()
    reports: list[dict[str, object]] = []
    for index, family_id in enumerate(SMOKE_FAMILIES, start=1):
        record = records.get(family_id)
        if record is None:
            raise ValueError(f"HermesNative smoke family missing: {family_id}")
        source = Path(str(record["config"])).resolve()
        family_report: dict[str, object] = {"family_id": family_id, "conditions": []}
        for condition, label in (
            (AdaMemCondition.MEM0_STATIC, "HermesNative_static"),
            (AdaMemCondition.ADAMEM_FULL_TRAJECTORY, "HermesNative + AdaMem"),
        ):
            batch_id = f"{index:02d}-{family_id.lower()}-{condition.value.lower()}-hermes-native-smoke"
            batch_report = run_replicate_batch(
                source_sequence=source, family_id=family_id, condition=condition,
                output_root=smoke_root, past_bin=past_bin, past_root=past_root,
                config=config, registry=registry, base_url=base_url, api_key=api_key,
                batch_id=batch_id, cutover_label=str(record["cutover_label"]),
                base_model=base_model, meta_agent_model=meta_agent_model,
                dry_run=dry_run, native_hermes=True, condition_label=label,
                # Smoke retains three independent replicates but serializes
                # them for the currently capacity-constrained provider.
                max_workers=1,
            )
            if batch_report.get("accepted") is not True:
                raise RuntimeError(
                    f"HermesNative smoke batch failed: {family_id}/{label}"
                )
            if not dry_run:
                audit = audit_native_batch(smoke_root / batch_id, expected_condition=label)
                write(smoke_root / batch_id / "batch_audit.json", audit)
            family_report["conditions"].append(
                _assert_native_batch(smoke_root / batch_id, label, dry_run)
            )
        reports.append(family_report)
    report = {
        "schema": "rsimem-hermes-native-adamem-smoke-v1",
        "accepted": True,
        "provider_free": dry_run,
        "family_count": len(SMOKE_FAMILIES),
        "replicate_count": 3,
        "families": reports,
    }
    write(smoke_root / "hermes_native_smoke.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formal-manifest", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--past-bin", type=Path, required=True)
    parser.add_argument("--past-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--base-model", default="gpt-5.6-terra")
    parser.add_argument("--meta-agent-model", default="gpt-5.6-terra")
    parser.add_argument("--api-key-env", default="GPT_LUNA_API_KEY")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    report = run_smoke(
        formal_manifest=args.formal_manifest.resolve(), output_root=args.output_root.resolve(),
        past_bin=args.past_bin.resolve(), past_root=args.past_root.resolve(),
        config=args.config.resolve(), registry=args.registry.resolve(),
        base_url=args.base_url, api_key=os.environ.get(args.api_key_env),
        base_model=args.base_model, meta_agent_model=args.meta_agent_model,
        dry_run=args.dry_run,
    )
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["SMOKE_FAMILIES", "run_smoke"]
