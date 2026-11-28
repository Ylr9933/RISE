"""MemQ adapter: RSIMem provenance projected onto what MemQ's update consumes."""

from __future__ import annotations

from .projection import (
    MEMQ_DAG_CAPACITY,
    MEMQ_DISCOUNT_FLOOR,
    MEMQ_PROJECTION_SCHEMA_VERSION,
    MemQDiscounts,
    MemQMemoryEdge,
    MemQProjectionError,
    MemQRewardUndefined,
    MemQStructureInert,
    MemQUnresolvableMemory,
    MemQUnresolvedNewMemory,
    memq_update_input,
    project_memid_pair,
    project_memory_edges,
)

__all__ = [
    "MEMQ_DAG_CAPACITY",
    "MEMQ_DISCOUNT_FLOOR",
    "MEMQ_PROJECTION_SCHEMA_VERSION",
    "MemQDiscounts",
    "MemQMemoryEdge",
    "MemQProjectionError",
    "MemQRewardUndefined",
    "MemQStructureInert",
    "MemQUnresolvableMemory",
    "MemQUnresolvedNewMemory",
    "memq_update_input",
    "project_memid_pair",
    "project_memory_edges",
]
