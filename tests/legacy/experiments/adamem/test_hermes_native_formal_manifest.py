from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.adamem.hermes_native_formal_manifest import audit_formal_manifest, build_formal_manifest, write
from experiments.adamem.adamem_validation_manifest import VALIDATION_FAMILIES


def test_native_formal_manifest_freezes_all_families_and_target(tmp_path: Path) -> None:
    configs = []
    for index, family_id in enumerate(VALIDATION_FAMILIES):
        config = tmp_path / f"{index}.yaml"; config.write_text("episodes: []\n", encoding="utf-8")
        configs.append({"family_id": family_id, "config": str(config), "config_digest": hashlib.sha256(config.read_bytes()).hexdigest(), "cutover_label": "learn", "category": "fixture"})
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"schema": "rsimem-adamem-full-suite-formal-manifest-v1", "replicate_count": 3, "formal_manifest_digest": "source", "families": configs}), encoding="utf-8")
    manifest = build_formal_manifest(source_formal_manifest=source, output_root=tmp_path / "out", code_revision={"revision": "fixture"}, base_url="https://example.test/v1")
    target = tmp_path / "formal.json"; write(target, manifest)
    report = audit_formal_manifest(target)
    assert report["accepted"] is True
    assert manifest["component_target"] == "extraction"
    assert manifest["memory_kind"] == "semantic"
