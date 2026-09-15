"""Reproducible generator for the paper-facing main table.

``docs/current_experiment_results.md`` is the paper's headline table, but it was
hand-maintained and its values could not be regenerated from the frozen
artifacts by inspection: each aggregate file exposes a convenient ``near.sd``
field that uses a *different* spread convention from the one the table
documents, so reading those fields off directly gives the wrong SD.

This module pins the documented rule and reproduces all rows exactly:

    For each replicate, average the accepted scores over the column's fixed task
    set; then report the mean and the *sample* SD across the three replicate
    means.  Near and far are computed separately.

Two facts make this work, both verified against the frozen 26-family outputs:

* the task-id naming is irregular across families (``EP01_I04_eval_near``,
  ``V2_F01_I04``, ``FC02_I03b``, ``PG01_EVAL_NEAR_1`` ...), so the transfer
  distance **cannot** be parsed from the id and must be looked up;
* the AllMemoryOff result ledger is the canonical ``(family, task) -> distance``
  authority for the suite.  Its 60 evaluation tasks cover 451 task references in
  the other two suites with zero misses, so it is used as the join key.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

GROUPS: tuple[str, ...] = ("Semantic", "Episodic", "Procedural", "Proactive")
DISTANCES: tuple[str, ...] = ("near", "far")

#: The ledger spells one group with a trailing qualifier; the table does not.
_GROUP_ALIASES = {"Proactive retrieval": "Proactive"}


@dataclass(frozen=True, slots=True)
class TaskRef:
    """One graded task for one replicate."""

    family_id: str
    task_id: str
    replicate: int
    score: float


@dataclass(frozen=True, slots=True)
class Cell:
    mean: float
    sd: float
    family_count: int
    task_count: int

    def render(self) -> str:
        return f"{self.mean:.4f} ± {self.sd:.4f}"


@dataclass(frozen=True, slots=True)
class MainTableRow:
    layer: str
    method: str
    cells: Mapping[str, Mapping[str, Cell]]  # group -> distance -> Cell

    def render(self) -> str:
        parts = [f"| {self.layer} | {self.method} |"]
        for group in (*GROUPS, "Overall"):
            for distance in DISTANCES:
                cell = self.cells.get(group, {}).get(distance)
                parts.append(f" {cell.render() if cell else ''} |")
        return "".join(parts)


def canonical_group(name: str) -> str:
    return _GROUP_ALIASES.get(name, name)


def load_authority(ledger_path: Path) -> tuple[dict[tuple[str, str], str], dict[str, str]]:
    """Return ``(family, task) -> distance`` and ``family -> group``.

    The AllMemoryOff ledger carries both fields explicitly and covers the whole
    26-family suite, which is why it is the authority rather than the task ids.
    """
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    distances: dict[tuple[str, str], str] = {}
    groups: dict[str, str] = {}
    for family in ledger["families"]:
        family_id = str(family["family_id"])
        groups[family_id] = canonical_group(str(family["group"]))
        for replicate in family["replicates"]:
            for task in replicate["evaluation_tasks"]:
                key = (family_id, str(task["task_id"]))
                distance = str(task["transfer_distance"])
                if distance not in DISTANCES:
                    continue
                previous = distances.setdefault(key, distance)
                if previous != distance:
                    raise ValueError(f"transfer distance drift for {key}")
    if not distances:
        raise ValueError("authority ledger exposes no evaluation tasks")
    return distances, groups


def load_all_memory_off(ledger_path: Path) -> list[TaskRef]:
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    refs: list[TaskRef] = []
    for family in ledger["families"]:
        for replicate in family["replicates"]:
            for task in replicate["evaluation_tasks"]:
                if str(task["transfer_distance"]) not in DISTANCES:
                    continue
                refs.append(TaskRef(
                    family_id=str(family["family_id"]), task_id=str(task["task_id"]),
                    replicate=int(replicate["replicate"]), score=float(task["task_score"]),
                ))
    return refs


def _family_slug(family_id: str) -> str:
    return family_id.lower().replace("_", "-")


def load_hermes_native(
    root: Path, *, condition: str = "HermesNative",
    expected_families: Iterable[str] | None = None,
) -> tuple[list[TaskRef], list[str]]:
    """Per-family aggregates whose ``evaluation_scores`` carry per-replicate values.

    The directory holds **two naming generations** of the same aggregate (41 files
    for 26 families), so a bare ``*-baseline-aggregate.json`` glob silently mixes
    generations -- exactly the aggregation the freeze rules forbid.  The file is
    therefore selected by the family's own slug and anything else is reported
    rather than averaged in.

    Returns the refs and the list of ignored (non-selected) file names.
    """
    if expected_families is None:
        expected_families = sorted({
            path.name[: -len("-baseline-aggregate.json")].replace("-", "_")
            for path in root.glob("*-baseline-aggregate.json")
        })
    expected = list(expected_families)
    wanted = {f"{_family_slug(fid)}-baseline-aggregate.json" for fid in expected}
    present = {path.name for path in root.glob("*-baseline-aggregate.json")}
    ignored = sorted(present - wanted)
    missing = sorted(wanted - present)
    if missing:
        raise ValueError(f"missing {condition} aggregates: {missing[:5]}")

    refs: list[TaskRef] = []
    for family_id in expected:
        path = root / f"{_family_slug(family_id)}-baseline-aggregate.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        if str(payload.get("family_id")) != family_id:
            raise ValueError(f"aggregate family identity drift: {path.name}")
        scores = payload["conditions"][condition]["evaluation_scores"]
        for task_id, entry in scores.items():
            for index, value in enumerate(entry["values"], start=1):
                refs.append(TaskRef(
                    family_id=family_id, task_id=str(task_id),
                    replicate=index, score=float(value),
                ))
    if not refs:
        raise ValueError(f"no {condition} per-family aggregates under {root}")
    return refs, ignored


def load_adamem_aggregate(path: Path, *, condition: str) -> list[TaskRef]:
    """The mem0-route aggregate: one scored record per replicate per family."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    refs: list[TaskRef] = []
    for family_id, family in payload["families"].items():
        for run in family["conditions"].get(condition, ()):
            for task_id, value in run["evaluation_scores"].items():
                refs.append(TaskRef(
                    family_id=str(family_id), task_id=str(task_id),
                    replicate=int(run["replicate"]), score=float(value),
                ))
    if not refs:
        raise ValueError(f"no {condition} records in {path}")
    return refs


def aggregate(
    refs: Sequence[TaskRef],
    *,
    task_distance: Mapping[tuple[str, str], str],
    family_group: Mapping[str, str],
) -> dict[str, dict[str, Cell]]:
    """Apply the documented rule: per-replicate mean over the column, then mean/SD."""
    # (group, distance, replicate) -> scores
    buckets: dict[tuple[str, str, int], list[float]] = defaultdict(list)
    families: dict[tuple[str, str], set[str]] = defaultdict(set)
    tasks: dict[tuple[str, str], set[str]] = defaultdict(set)
    for ref in refs:
        distance = task_distance.get((ref.family_id, ref.task_id))
        if distance is None:
            raise ValueError(f"no transfer distance for {ref.family_id}/{ref.task_id}")
        group = canonical_group(family_group.get(ref.family_id, ""))
        if not group:
            raise ValueError(f"no group for family {ref.family_id}")
        for scope in (group, "Overall"):
            key = (scope, distance)
            buckets[(scope, distance, ref.replicate)].append(ref.score)
            families[key].add(ref.family_id)
            tasks[key].add(ref.task_id)

    cells: dict[str, dict[str, Cell]] = {}
    for scope in (*GROUPS, "Overall"):
        for distance in DISTANCES:
            key = (scope, distance)
            replicate_means = [
                statistics.fmean(values)
                for (bucket_scope, bucket_distance, _), values in sorted(buckets.items())
                if bucket_scope == scope and bucket_distance == distance and values
            ]
            if not replicate_means:
                continue
            sd = statistics.stdev(replicate_means) if len(replicate_means) > 1 else 0.0
            cells.setdefault(scope, {})[distance] = Cell(
                mean=statistics.fmean(replicate_means), sd=sd,
                family_count=len(families[key]), task_count=len(tasks[key]),
            )
    return cells


def expected_replicate_count(refs: Iterable[TaskRef]) -> int:
    return len({ref.replicate for ref in refs})


def render_table(rows: Sequence[MainTableRow]) -> str:
    header = ["| Layer | Method |"]
    for group in (*GROUPS, "Overall"):
        for distance in DISTANCES:
            header.append(f" {group} {'Near' if distance == 'near' else 'Far'} |")
    sep = ["| --- | --- |"] + [" ---: |"] * (len(header) - 2)
    lines = ["".join(header), "".join(sep)]
    lines.extend(row.render() for row in rows)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ledger", type=Path, required=True,
                        help="AllMemoryOff result ledger; the task->distance authority")
    parser.add_argument("--hermes-native-root", type=Path, default=None)
    parser.add_argument("--adamem-aggregate", type=Path, default=None)
    parser.add_argument("--adamem-condition", default="B0_mem0_static")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args(argv)

    task_distance, family_group = load_authority(args.ledger)
    rows: list[MainTableRow] = []
    ignored: list[str] = []
    hermes_refs: list[TaskRef] = []
    if args.hermes_native_root:
        hermes_refs, ignored = load_hermes_native(
            args.hermes_native_root, expected_families=sorted(family_group),
        )
    for layer, method, refs in (
        ("L0", "AllMemoryOff", load_all_memory_off(args.ledger)),
        ("L1", "HermesNative", hermes_refs),
        ("L1", f"{args.adamem_condition}",
         load_adamem_aggregate(args.adamem_aggregate, condition=args.adamem_condition)
         if args.adamem_aggregate else []),
    ):
        if not refs:
            continue
        rows.append(MainTableRow(
            layer=layer, method=method,
            cells=aggregate(refs, task_distance=task_distance, family_group=family_group),
        ))
    if args.markdown:
        print(render_table(rows))
    else:
        print(json.dumps({
            "schema": "rsimem-main-table-v1",
            "ignored_stale_aggregates": ignored,
            "rows": [
                {"layer": row.layer, "method": row.method,
                 "cells": {g: {d: {"mean": c.mean, "sd": c.sd,
                                   "family_count": c.family_count, "task_count": c.task_count}
                               for d, c in per.items()}
                           for g, per in row.cells.items()}}
                for row in rows
            ],
        }, ensure_ascii=True, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "Cell", "DISTANCES", "GROUPS", "MainTableRow", "TaskRef", "aggregate",
    "canonical_group", "load_adamem_aggregate", "load_all_memory_off",
    "load_authority", "load_hermes_native", "render_table",
]
