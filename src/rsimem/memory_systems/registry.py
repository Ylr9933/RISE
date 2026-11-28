"""Capability registry for concrete memory systems."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rsimem.memory.contracts import MemoryKind
from rsimem.memory.runtime import MemoryBackendRegistry
from rsimem.memory.system_binding import MemorySystemBinding
from .hermes_native import HermesEpisodicBackend
from .hermes_native import HermesProceduralBackend
from .hermes_native import HermesSemanticBackend


@dataclass(frozen=True, slots=True)
class MemorySystemCapability:
    system_id: str
    memory_kinds: tuple[MemoryKind, ...]

    def supports(self, kind: MemoryKind | str) -> bool:
        return MemoryKind(kind) in self.memory_kinds


STATIC_WRITEBACK_CAPABILITY = MemorySystemCapability(
    "static_writeback", (MemoryKind.SEMANTIC,)
)
HERMES_NATIVE_CAPABILITY = MemorySystemCapability(
    "hermes_native", (
        MemoryKind.SEMANTIC, MemoryKind.EPISODIC, MemoryKind.PROCEDURAL,
    )
)
RSIMEM_V1_CAPABILITY = MemorySystemCapability(
    "rsimem_v1", (
        MemoryKind.SEMANTIC, MemoryKind.EPISODIC, MemoryKind.PROCEDURAL,
    )
)


def capability_for(system_id: str) -> MemorySystemCapability:
    values = {
        STATIC_WRITEBACK_CAPABILITY.system_id: STATIC_WRITEBACK_CAPABILITY,
        HERMES_NATIVE_CAPABILITY.system_id: HERMES_NATIVE_CAPABILITY,
        RSIMEM_V1_CAPABILITY.system_id: RSIMEM_V1_CAPABILITY,
    }
    try:
        return values[system_id]
    except KeyError as exc:
        raise ValueError(f"unknown memory system: {system_id}") from exc


def build_hermes_native_registry(hermes_home: Path) -> MemoryBackendRegistry:
    """Build the native three-surface registry for one isolated Hermes home."""
    home = hermes_home.expanduser().resolve()
    registry = MemoryBackendRegistry()
    registry.register(HermesSemanticBackend(home / "memories"))
    registry.register(HermesEpisodicBackend(home / "state.db"))
    registry.register(HermesProceduralBackend(home / "skills"))
    return registry


#: What the run layer injects so a host can build the Hermes-native row without naming it.
#: The method slot describes itself here; choosing it is the run layer's decision.
HERMES_NATIVE_BINDING = MemorySystemBinding(
    HERMES_NATIVE_CAPABILITY.system_id, build_hermes_native_registry
)


__all__ = [
    "HERMES_NATIVE_BINDING", "HERMES_NATIVE_CAPABILITY",
    "RSIMEM_V1_CAPABILITY", "STATIC_WRITEBACK_CAPABILITY",
    "MemorySystemCapability", "build_hermes_native_registry", "capability_for",
]
