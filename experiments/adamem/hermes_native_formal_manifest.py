"""Freeze the 26-family HermesNative + AdaMem B0/B2 formal manifest."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from rsimem.memory.surface_policy import RuntimeSurfacePolicy

from .adamem_validation_manifest import VALIDATION_FAMILIES, load, write


SCHEMA = "rsimem-hermes-native-adamem-formal-manifest-v1"


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_formal_manifest(
    *, source_formal_manifest: Path, output_root: Path, code_revision: Mapping[str, object],
    base_url: str, base_model: str = "gpt-5.6-terra",
) -> dict[str, object]:
    """Bind frozen fixtures to the native semantic-extraction adapter only."""
    source = load(source_formal_manifest)
    if source.get("schema") != "rsimem-adamem-full-suite-formal-manifest-v1":
        raise ValueError("native formal source must be the frozen 26-family manifest")
    if source.get("replicate_count") != 3:
        raise ValueError("native formal source replicate count drifted")
    records = {str(item.get("family_id")): item for item in source.get("families", ()) if isinstance(item, Mapping)}
    if set(records) != set(VALIDATION_FAMILIES):
        raise ValueError("native formal source family set drifted")
    families = []
    for family_id in VALIDATION_FAMILIES:
        record = records[family_id]
        config = Path(str(record.get("config"))).resolve()
        if not config.is_file() or _file_digest(config) != record.get("config_digest"):
            raise ValueError(f"native formal fixture digest drift: {family_id}")
        cutover = record.get("cutover_label")
        if not isinstance(cutover, str) or not cutover:
            raise ValueError(f"native formal cutover missing: {family_id}")
        families.append({"family_id": family_id, "config": str(config), "config_digest": record["config_digest"], "cutover_label": cutover, "category": record.get("category")})
    payload: dict[str, object] = {
        "schema": SCHEMA, "created_at": datetime.now(timezone.utc).isoformat(),
        "source_formal_manifest": str(source_formal_manifest.resolve()),
        "source_formal_manifest_digest": _file_digest(source_formal_manifest),
        "source_formal_protocol_digest": source.get("formal_manifest_digest"),
        "output_root": str(output_root.resolve()), "base_url": base_url,
        "base_model": base_model, "meta_agent_model": base_model, "temperature": 0.0,
        "token_budget": 4096, "update_budget": 1, "replicate_count": 3,
        "conditions": ["HermesNative_static", "HermesNative + AdaMem"],
        "condition_order": ["HermesNative_static", "HermesNative + AdaMem"],
        "method_id": "hermes-native", "mem0_backend": "hermes-native-semantic-v1",
        "component_target": "extraction", "memory_kind": "semantic",
        "policy_update_space": "versioned_hermes_semantic_extraction_policy_only",
        "surface_policy": RuntimeSurfacePolicy.from_hermes_flags(
            memory_enabled=True, user_profile_enabled=True, skills_enabled=True,
            session_search_enabled=True, policy_id="hermes-native-semantic-v1",
        ).payload(),
        "code_revision": dict(code_revision), "family_count": len(families), "families": families,
    }
    payload["manifest_digest"] = _digest(payload)
    return payload


def audit_formal_manifest(path: Path) -> dict[str, object]:
    manifest = load(path)
    if manifest.get("schema") != SCHEMA or manifest.get("family_count") != 26 or manifest.get("replicate_count") != 3:
        raise ValueError("native formal manifest identity is invalid")
    if tuple(manifest.get("conditions", ())) != ("HermesNative_static", "HermesNative + AdaMem"):
        raise ValueError("native formal conditions drifted")
    if manifest.get("method_id") != "hermes-native" or manifest.get("mem0_backend") != "hermes-native-semantic-v1":
        raise ValueError("native formal backend drifted")
    if manifest.get("component_target") != "extraction" or manifest.get("memory_kind") != "semantic":
        raise ValueError("native formal component target drifted")
    families = manifest.get("families")
    if not isinstance(families, list) or {item.get("family_id") for item in families if isinstance(item, Mapping)} != set(VALIDATION_FAMILIES):
        raise ValueError("native formal family set drifted")
    for item in families:
        if not isinstance(item, Mapping) or _file_digest(Path(str(item.get("config")))) != item.get("config_digest"):
            raise ValueError("native formal fixture digest drifted")
    expected = dict(manifest); digest = expected.pop("manifest_digest", None)
    if digest != _digest(expected):
        raise ValueError("native formal manifest digest drifted")
    return {"schema": "rsimem-hermes-native-adamem-formal-preflight-v1", "accepted": True, "manifest": str(path.resolve()), "manifest_digest": digest, "family_count": 26, "replicate_count": 3, "conditions": list(manifest["conditions"])}


__all__ = ["SCHEMA", "audit_formal_manifest", "build_formal_manifest", "write"]
