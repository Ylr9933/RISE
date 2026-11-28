"""The machinery writes no mem0-flavoured identity, and reads no legacy one.

The transitional compatibility module was deleted once the rename was verified,
so this is now the permanent guard: the old strings may not reappear anywhere in
the package, and the canonical identities still carry no mem0 semantics.
"""

from __future__ import annotations

from pathlib import Path

from _paths import REPOSITORY_ROOT

from rsimem.memory_systems.static_writeback import (
    FROZEN_UTILITY_GATE_VERSION,
    STATIC_WRITEBACK_EXTRACTION_SLOT_ID,
    STATIC_WRITEBACK_PROMPT_ADAPTER_ID,
)

_PACKAGE = REPOSITORY_ROOT / "src" / "rsimem"


def test_canonical_identities_carry_no_mem0_semantics() -> None:
    for value in (
        STATIC_WRITEBACK_EXTRACTION_SLOT_ID,
        STATIC_WRITEBACK_PROMPT_ADAPTER_ID,
        FROZEN_UTILITY_GATE_VERSION,
    ):
        assert "mem0" not in value.lower()


def test_no_production_module_mentions_the_frozen_predecessors() -> None:
    offenders = []
    for path in _PACKAGE.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if "mem0-flat" in text or "mem0_flat" in text:
            offenders.append(str(path.relative_to(_PACKAGE)))
    assert offenders == []


def test_the_compatibility_module_is_gone() -> None:
    assert not (
        _PACKAGE / "memory_systems" / "static_writeback" / "legacy_identities.py"
    ).exists()
