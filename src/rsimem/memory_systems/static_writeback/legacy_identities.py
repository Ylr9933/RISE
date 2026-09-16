"""Frozen identities produced before the de-mem0 rename, read-only.

Every string here was serialized into artifacts before 2026-09-16, when this
machinery was still called ``mem0_flat``.  They are *not* names: an artifact on
disk carries the old value, and a reader that compares against the canonical
value alone would reject a perfectly good historical artifact.

The compatibility window is deliberately temporary.  Once the readers have been
verified against frozen artifacts, this module is deleted and the old-valued
artifacts become unreadable -- which is acceptable because they were produced by
a retired route.  Do not add new entries: the canonical value is the only one
new runs may write.
"""

from __future__ import annotations

#: The extraction slot ID this machinery wrote before the rename.
LEGACY_EXTRACTION_SLOT_ID = "mem0-flat.semantic.extraction"

#: The prompt-adapter ID it wrote before the rename.
LEGACY_PROMPT_ADAPTER_ID = "mem0-flat-prompt-adapter-v1"

#: The utility-gate version it wrote before the rename.
LEGACY_UTILITY_GATE_VERSION = "mem0-flat-static-utility-gate-v1"

#: The ingestion provider name it wrote before the rename.
LEGACY_PROVIDER = "mem0_flat"

#: The framework version it wrote before the rename.
LEGACY_FRAMEWORK_VERSION = "mem0-flat-framework-v1"


def accepts_extraction_slot_id(value: object, canonical: str) -> bool:
    """True when ``value`` is the canonical slot ID or its frozen predecessor."""
    return value == canonical or value == LEGACY_EXTRACTION_SLOT_ID


def accepts_adapter_id(value: object, canonical: str) -> bool:
    """True when ``value`` is the canonical adapter ID or its frozen predecessor."""
    return value == canonical or value == LEGACY_PROMPT_ADAPTER_ID


def accepts_gate_version(value: object, canonical: str) -> bool:
    """True when ``value`` is the canonical gate version or its frozen predecessor."""
    return value == canonical or value == LEGACY_UTILITY_GATE_VERSION


__all__ = [
    "LEGACY_EXTRACTION_SLOT_ID",
    "LEGACY_FRAMEWORK_VERSION",
    "LEGACY_PROMPT_ADAPTER_ID",
    "LEGACY_PROVIDER",
    "LEGACY_UTILITY_GATE_VERSION",
    "accepts_adapter_id",
    "accepts_extraction_slot_id",
    "accepts_gate_version",
]
