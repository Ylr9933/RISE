"""Frozen pre-rename identities must still be readable, and only those.

The de-mem0 rename changed serialized identity strings, so a reader that
compared against the canonical value alone would reject historical artifacts.
These tests pin that window: the canonical value is what new runs write, the
frozen predecessor is still accepted on read, and nothing else is.
"""

from __future__ import annotations

from rsimem.memory_systems.static_writeback import (
    STATIC_WRITEBACK_EXTRACTION_SLOT_ID,
    STATIC_WRITEBACK_PROMPT_ADAPTER_ID,
    FROZEN_UTILITY_GATE_VERSION,
    accepts_adapter_id,
    accepts_extraction_slot_id,
    accepts_gate_version,
)
from rsimem.memory_systems.static_writeback.legacy_identities import (
    LEGACY_EXTRACTION_SLOT_ID,
    LEGACY_PROMPT_ADAPTER_ID,
    LEGACY_UTILITY_GATE_VERSION,
)


def test_canonical_identities_carry_no_mem0_semantics() -> None:
    for value in (
        STATIC_WRITEBACK_EXTRACTION_SLOT_ID,
        STATIC_WRITEBACK_PROMPT_ADAPTER_ID,
        FROZEN_UTILITY_GATE_VERSION,
    ):
        assert "mem0" not in value.lower()


def test_frozen_identities_are_still_accepted_on_read() -> None:
    assert accepts_extraction_slot_id(
        LEGACY_EXTRACTION_SLOT_ID, STATIC_WRITEBACK_EXTRACTION_SLOT_ID
    )
    assert accepts_adapter_id(
        LEGACY_PROMPT_ADAPTER_ID, STATIC_WRITEBACK_PROMPT_ADAPTER_ID
    )
    assert accepts_gate_version(
        LEGACY_UTILITY_GATE_VERSION, FROZEN_UTILITY_GATE_VERSION
    )


def test_canonical_identities_are_accepted() -> None:
    assert accepts_extraction_slot_id(
        STATIC_WRITEBACK_EXTRACTION_SLOT_ID, STATIC_WRITEBACK_EXTRACTION_SLOT_ID
    )
    assert accepts_adapter_id(
        STATIC_WRITEBACK_PROMPT_ADAPTER_ID, STATIC_WRITEBACK_PROMPT_ADAPTER_ID
    )


def test_anything_else_is_rejected() -> None:
    assert not accepts_extraction_slot_id("mem0-flat.other.slot", STATIC_WRITEBACK_EXTRACTION_SLOT_ID)
    assert not accepts_extraction_slot_id(None, STATIC_WRITEBACK_EXTRACTION_SLOT_ID)
    assert not accepts_adapter_id("", STATIC_WRITEBACK_PROMPT_ADAPTER_ID)


def test_legacy_strings_are_confined_to_the_compat_module() -> None:
    """No new code may write the old values: the swap must not have left any."""
    from pathlib import Path

    package = (
        Path(__file__).resolve().parents[3] / "src" / "rsimem"
    )
    offenders = []
    for path in package.rglob("*.py"):
        if path.name == "legacy_identities.py" or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if "mem0-flat" in text or "mem0_flat" in text:
            offenders.append(str(path.relative_to(package)))
    assert offenders == []
