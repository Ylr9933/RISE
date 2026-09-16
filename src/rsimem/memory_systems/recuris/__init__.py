"""Recuris adapter: read a Recuris run back as content-free RSIMem evidence."""

from __future__ import annotations

from .ledger_bridge import (
    RECURIS_LEDGER_SCHEMA_VERSION,
    RecurisChange,
    RecurisLedgerError,
    RecurisLedgerIncomplete,
    RecurisRound,
    read_ledger_events,
    read_ledger_jsonl,
    record_campaign,
    resolve_against_outcomes,
)
from .reader import (
    RECURIS_READER_SCHEMA_VERSION,
    RecurisArtifactError,
    RecurisEpisode,
    RecurisFingerprintMissing,
    RecurisRun,
    RecurisRunIncomplete,
    read_fingerprint,
    read_run,
)

__all__ = [
    "RECURIS_LEDGER_SCHEMA_VERSION",
    "RECURIS_READER_SCHEMA_VERSION",
    "RecurisChange",
    "RecurisLedgerError",
    "RecurisLedgerIncomplete",
    "RecurisRound",
    "read_ledger_events",
    "read_ledger_jsonl",
    "record_campaign",
    "resolve_against_outcomes",
    "RecurisArtifactError",
    "RecurisEpisode",
    "RecurisFingerprintMissing",
    "RecurisRun",
    "RecurisRunIncomplete",
    "read_fingerprint",
    "read_run",
]
