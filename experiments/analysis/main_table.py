"""Generate the paper-facing main table from the benchmark's own ability report.

The table is a *method x ability* matrix read straight from a PAST-Bench
``v2_ability_report.json``, which groups family metrics by the benchmark's
declared ``primary_ability`` (``past_bench/metrics/v2_layer1.py``,
``aggregate_by_ability``).  The four abilities are the benchmark's, not ours.

The previous version of this module bucketed results by an invented
Semantic / Episodic / Procedural / Proactive taxonomy and reproduced a
hand-maintained table from it.  That is deliberately gone, not kept alongside:
a second, home-made partition made our numbers incomparable with anything the
benchmark reports, and keeping both would leave the reader to guess which one a
number came from.  Two consequences worth stating:

* the old table's values cannot be regenerated any more -- they were our own
  metric on a retired partition, and every campaign is being re-run on the
  benchmark's protocol;
* this module reports ``null`` as an em dash rather than as zero.  The benchmark
  emits ``null`` where a quantity is undefined (no family in the ability, no
  paired variant to lift against), and printing 0 there would invent a
  measurement.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

#: The benchmark's four abilities, in the order ``aggregate_by_ability`` emits
#: them (``sorted(V2_ABILITIES)``).  Declared locally so this tool does not import
#: the benchmark at run time; ``test_main_table`` asserts the two agree.
ABILITIES: tuple[str, ...] = (
    "memory_ability",
    "proactive_information_gathering",
    "procedural_ability",
    "update_ability",
)

#: Exactly the keys one report entry carries.  An unexpected key is a schema
#: change, and a schema change must be read rather than skipped.
_FIELDS: tuple[str, ...] = (
    "ability",
    "family_count",
    "families_with_positive_lift",
    "avg_outcome_delta",
    "avg_ablation_lift",
    "avg_mechanism_confidence",
    "avg_family_evolve_score",
)

_NULL = "—"


@dataclass(frozen=True, slots=True)
class AbilityRow:
    ability: str
    family_count: int
    families_with_positive_lift: int
    avg_outcome_delta: float | None
    avg_ablation_lift: float | None
    avg_mechanism_confidence: float | None
    avg_family_evolve_score: float | None

    @property
    def headline(self) -> float | None:
        """The benchmark's headline ingredient for this ability."""
        return self.avg_ablation_lift


def load_ability_report(path: Path) -> tuple[AbilityRow, ...]:
    """Read one ``v2_ability_report.json``, fail-closed on any surprise."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("ability report must be a list")
    rows: list[AbilityRow] = []
    for entry in payload:
        if not isinstance(entry, Mapping):
            raise ValueError("ability report entry must be an object")
        unknown = set(entry) - set(_FIELDS)
        if unknown:
            raise ValueError(f"ability report has unknown field(s): {sorted(unknown)}")
        missing = set(_FIELDS) - set(entry)
        if missing:
            raise ValueError(f"ability report is missing field(s): {sorted(missing)}")
        ability = entry["ability"]
        if ability not in ABILITIES:
            raise ValueError(f"ability report names an unknown ability: {ability!r}")
        rows.append(AbilityRow(
            ability=ability,
            family_count=entry["family_count"],
            families_with_positive_lift=entry["families_with_positive_lift"],
            avg_outcome_delta=entry["avg_outcome_delta"],
            avg_ablation_lift=entry["avg_ablation_lift"],
            avg_mechanism_confidence=entry["avg_mechanism_confidence"],
            avg_family_evolve_score=entry["avg_family_evolve_score"],
        ))
    named = [row.ability for row in rows]
    if len(set(named)) != len(named):
        raise ValueError("ability report repeats an ability")
    absent = [name for name in ABILITIES if name not in set(named)]
    if absent:
        raise ValueError(f"ability report omits abilit(ies): {absent}")
    return tuple(sorted(rows, key=lambda row: ABILITIES.index(row.ability)))


def format_metric(value: float | None, *, digits: int = 4) -> str:
    """Render a benchmark metric; ``None`` stays visibly undefined."""
    if value is None:
        return _NULL
    return f"{value:.{digits}f}"


def render_table(methods: Mapping[str, Sequence[AbilityRow]]) -> str:
    """A markdown method x ability table, headline metric per cell."""
    header = "| Method | " + " | ".join(ABILITIES) + " |"
    divider = "| --- |" + " --- |" * len(ABILITIES)
    lines = [header, divider]
    for method, rows in methods.items():
        by_ability = {row.ability: row for row in rows}
        cells = [format_metric(by_ability[name].headline) for name in ABILITIES]
        lines.append(f"| {method} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", action="append", default=[], metavar="METHOD=PATH",
        help="one method's v2_ability_report.json; repeat per table row",
    )
    args = parser.parse_args(argv)
    if not args.run:
        parser.error("at least one --run METHOD=PATH is required")
    methods: dict[str, tuple[AbilityRow, ...]] = {}
    for item in args.run:
        method, _, raw = item.partition("=")
        if not method or not raw:
            parser.error(f"--run must be METHOD=PATH, got {item!r}")
        methods[method] = load_ability_report(Path(raw))
    sys.stdout.write(render_table(methods))
    return 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["ABILITIES", "AbilityRow", "format_metric", "load_ability_report", "main", "render_table"]
