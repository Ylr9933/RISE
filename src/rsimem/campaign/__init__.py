"""Campaign-level (layer 2) contracts and decisions for memory self-evolution.

Layer 1 governs a single task's memory operations.  Layer 2 governs the
*campaign*: the sequence of attempts to change the memory system itself.  See
``docs/archive/legacy/layer2_architecture.md`` for the design and its evidence.
"""

from __future__ import annotations

from .ledger import (
    CampaignLedger,
    ResourceSample,
    UpdateAttempt,
)
from .acceptance import (
    AcceptanceDecision,
    AcceptanceRule,
    FixedThreshold,
    M1NoHeadroom,
    M2CalibratedLCB,
    NoGate,
    UpdateEvidence,
    reference_rules,
)

__all__ = [
    "AcceptanceDecision",
    "CampaignLedger",
    "ResourceSample",
    "UpdateAttempt", "AcceptanceRule", "FixedThreshold", "M1NoHeadroom",
    "M2CalibratedLCB", "NoGate", "UpdateEvidence", "reference_rules",
]
