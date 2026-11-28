"""Offline replay of acceptance rules over a frozen AdaMem comparison.

The numbers in ``docs/archive/legacy/lifecycle_design_v2.md`` section 3.7 (the declared-surface
gate costing -0.0171, M1 killing nothing, the signature-group sample sizes)
originated as throwaway shell scripts.  A paper needs them reproducible and
audited, so this module is the single place that computes them.

What it does: for a frozen B0/B2 output root it rebuilds one record per paired
replicate, then asks "if rule R had been in force, what would the aggregate have
been?"  A rejected update is reverted, so its delta counts as zero.

Two honesty notes that the report carries explicitly:

* **History is leave-one-out, but it is hindsight.**  ``M2CalibratedLCB`` sees the
  observed deltas of the *other* updates in the same signature -- never its own --
  which avoids the worst look-ahead.  But those deltas are all *observed* ones,
  including updates some rule would have reverted.  A genuinely prospective
  deployment only observes the updates it accepted.  The replay therefore
  measures an *upper bound* on what calibration could buy, and the report says so
  under ``analysis_basis``.
* **This data has no acceptance gate at all** (AdaMem applies every update), so the
  replay is a counterfactual, not a re-execution.  ``M2`` cannot be validated
  here; it needs the prospective experiment.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from rsimem.campaign.acceptance import (
    AcceptanceRule,
    FixedThreshold,
    M1NoHeadroom,
    M2CalibratedLCB,
    NoGate,
    UpdateEvidence,
)

#: Deltas smaller than this count as "no change" when labelling outcomes.
#: Reported alongside every count, because the label counts move with it.
DEFAULT_TOLERANCE = 0.01


@dataclass(frozen=True, slots=True)
class ReplicateRecord:
    """One paired B0/B2 replicate, reduced to what a rule needs."""

    family_id: str
    replicate: int
    signature: str
    baseline_score: float
    observed_delta: float
    updated: bool


def _episode_scores(path: Path) -> dict[str, float]:
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, float] = {}
    for episode in payload.get("episodes", ()):
        task_id, score = episode.get("task_id"), episode.get("task_score")
        if isinstance(task_id, str) and isinstance(score, (int, float)):
            out[task_id] = float(score)
    return out


def _resolve_batch_dir(provider_runs: Path, condition: str, batch_id: object, slug: str, prefix: str) -> Path | None:
    candidates = sorted(provider_runs.glob(f"{slug}-{prefix}-*"))
    for candidate in candidates:
        if candidate.name == batch_id:
            return candidate
    return candidates[0] if candidates else None


def _signature_for(config: Path, strategy: str) -> str:
    source = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
    signals = sorted({
        str(item.get("expected_persistence_signal"))
        for item in (source.get("episodes") or [])
        if isinstance(item, Mapping) and item.get("expected_persistence_signal")
    })
    return "+".join(signals) if signals else "undeclared"


def _baseline_bucket(score: float) -> str:
    if score >= 1.0:
        return "saturated"
    if score >= 0.8:
        return "high"
    if score >= 0.6:
        return "mid"
    if score >= 0.4:
        return "low"
    return "verylow"


def load_records(
    root: Path, *, signature_strategy: str = "declared_surface",
) -> list[ReplicateRecord]:
    """Rebuild paired replicate records from a frozen 26-family output root."""
    provider_runs = root / "provider_runs"
    manifest = json.loads((root / "formal_manifest.json").read_text(encoding="utf-8"))
    records: list[ReplicateRecord] = []
    for family in manifest["families"]:
        family_id = str(family["family_id"])
        slug = family_id.lower().replace("_", "-")
        audit_path = provider_runs / f"{family_id.lower()}-matched-audit.json"
        if not audit_path.is_file():
            continue
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        conditions = audit["conditions"]
        b0_dir = _resolve_batch_dir(
            provider_runs, "B0", conditions["B0_mem0_static"]["batch_id"], slug, "b0_mem0_static")
        b2_dir = _resolve_batch_dir(
            provider_runs, "B2", conditions["B2_mem0_adamem_full_trajectory"]["batch_id"], slug,
            "b2_mem0_adamem_full_trajectory")
        if b0_dir is None or b2_dir is None:
            continue

        base_signature = _signature_for(Path(str(family["config"])), signature_strategy)
        b0_by_replicate = {r["replicate"]: r["run_id"] for r in conditions["B0_mem0_static"]["replicates"]}
        for entry in conditions["B2_mem0_adamem_full_trajectory"]["replicates"]:
            replicate = entry["replicate"]
            b0_run = b0_by_replicate.get(replicate)
            if b0_run is None:
                continue
            b0_scores = _episode_scores(b0_dir / b0_run / "static" / "sequence_summary.json")
            b2_scores = _episode_scores(b2_dir / entry["run_id"] / "suffix" / "sequence_summary.json")
            shared = sorted(set(b0_scores) & set(b2_scores))
            if not shared:
                continue
            baseline = statistics.fmean(b0_scores[t] for t in shared)
            candidate = statistics.fmean(b2_scores[t] for t in shared)
            receipt_path = b2_dir / entry["run_id"] / "policy_receipt.json"
            receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.is_file() else {}
            signature = base_signature
            if signature_strategy == "declared_surface_x_baseline_bucket":
                signature = f"{base_signature}|{_baseline_bucket(baseline)}"
            elif signature_strategy == "family":
                signature = family_id
            records.append(ReplicateRecord(
                family_id=family_id, replicate=int(replicate), signature=signature,
                baseline_score=baseline, observed_delta=candidate - baseline,
                updated=receipt.get("outcome") == "updated",
            ))
    if not records:
        raise ValueError(f"no paired replicates recovered from {root}")
    return records


def _decide(rule: AcceptanceRule, evidence: UpdateEvidence, observed_delta: float):
    """Rules that need the measured delta take it through their measured entry point."""
    if isinstance(rule, FixedThreshold):
        return rule.decide_measured(measured_delta=observed_delta)
    return rule.decide(evidence)


@dataclass(frozen=True, slots=True)
class ReplayReport:
    rule: str
    tolerance: float
    signature_strategy: str
    analysis_basis: str
    totals: Mapping[str, float]
    per_signature: Mapping[str, Mapping[str, float]]
    decisions: Mapping[str, int]


def replay(
    records: Sequence[ReplicateRecord], rule: AcceptanceRule, *,
    tolerance: float = DEFAULT_TOLERANCE, signature_strategy: str = "declared_surface",
) -> ReplayReport:
    """Apply ``rule`` to every updated replicate, with leave-one-out history."""
    by_signature: dict[str, list[ReplicateRecord]] = defaultdict(list)
    for record in records:
        by_signature[record.signature].append(record)

    counters = {
        "decided": 0, "accepted": 0, "reverted": 0,
        "accepted_harmful": 0, "accepted_beneficial": 0, "accepted_neutral": 0,
        "reverted_caught_harmful": 0, "reverted_false_kill": 0, "reverted_neutral": 0,
    }
    actual_total = 0.0
    counterfactual_total = 0.0
    per_signature: dict[str, dict[str, float]] = {}

    for signature, group in sorted(by_signature.items()):
        sig_actual = sig_counterfactual = 0.0
        sig_decided = sig_reverted = 0
        all_deltas = [r.observed_delta for r in group if r.updated]
        for index, record in enumerate(group):
            if not record.updated:
                continue
            counters["decided"] += 1
            sig_decided += 1
            # Leave-one-out: never let a rule read the delta it is deciding on.
            history = tuple(d for position, d in enumerate(all_deltas) if position != index) \
                if len(all_deltas) == len(group) else tuple(all_deltas)
            evidence = UpdateEvidence(
                signature=record.signature, baseline_score=record.baseline_score,
                history=history,
            )
            decision = _decide(rule, evidence, record.observed_delta)
            actual_total += record.observed_delta
            sig_actual += record.observed_delta
            delta = record.observed_delta
            if not decision.accepted:
                counters["reverted"] += 1
                sig_reverted += 1
                if delta < -tolerance:
                    counters["reverted_caught_harmful"] += 1
                elif delta > tolerance:
                    counters["reverted_false_kill"] += 1
                else:
                    counters["reverted_neutral"] += 1
                delta = 0.0
            else:
                counters["accepted"] += 1
                if delta < -tolerance:
                    counters["accepted_harmful"] += 1
                elif delta > tolerance:
                    counters["accepted_beneficial"] += 1
                else:
                    counters["accepted_neutral"] += 1
            counterfactual_total += delta
            sig_counterfactual += delta
        per_signature[signature] = {
            "decided": float(sig_decided), "reverted": float(sig_reverted),
            "actual_total": sig_actual, "counterfactual_total": sig_counterfactual,
            "change": sig_counterfactual - sig_actual,
        }

    return ReplayReport(
        rule=rule.name, tolerance=tolerance, signature_strategy=signature_strategy,
        analysis_basis="hindsight_leave_one_out", 
        totals={
            "actual_total_delta": actual_total,
            "counterfactual_total_delta": counterfactual_total,
            "change": counterfactual_total - actual_total,
            "actual_mean_delta": actual_total / counters["decided"] if counters["decided"] else 0.0,
            "counterfactual_mean_delta": counterfactual_total / counters["decided"] if counters["decided"] else 0.0,
        },
        per_signature=per_signature, decisions=counters,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--frozen-root", type=Path, required=True)
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    parser.add_argument("--signature-strategy", default="declared_surface",
                        choices=["declared_surface", "declared_surface_x_baseline_bucket", "family"])
    args = parser.parse_args(argv)

    records = load_records(args.frozen_root, signature_strategy=args.signature_strategy)
    print(json.dumps({
        "schema": "rsimem-acceptance-replay-v1",
        "frozen_root": str(args.frozen_root.resolve()),
        "paired_replicates": len(records),
        "updated_replicates": sum(1 for r in records if r.updated),
        "signature_strategy": args.signature_strategy,
        "signature_sizes": {
            signature: sum(1 for r in records if r.signature == signature and r.updated)
            for signature in sorted({r.signature for r in records})
        },
    }, ensure_ascii=True, sort_keys=True, indent=2))

    rules: Iterable[AcceptanceRule] = (NoGate(), FixedThreshold(0.003), M1NoHeadroom(), M2CalibratedLCB())
    for rule in rules:
        report = replay(records, rule, tolerance=args.tolerance,
                        signature_strategy=args.signature_strategy)
        payload = {
            "rule": report.rule, "analysis_basis": report.analysis_basis,
            "tolerance": report.tolerance, "totals": dict(report.totals),
            "decisions": dict(report.decisions),
            "deployable": not rule.uses_candidate_outcome,
            "deployability_note": (
                "selects on the reporting set: the replay figure is an upper bound, not a gain"
                if rule.uses_candidate_outcome
                else "decides without the candidate's own outcome"
            ),
        }
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["DEFAULT_TOLERANCE", "ReplicateRecord", "ReplayReport", "load_records", "main", "replay"]
