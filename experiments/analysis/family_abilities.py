"""The benchmark's own family -> ability authority.

A family's ability is declared by the benchmark, not inferred from its id: each
task tree directory holds a ``family.yaml`` with ``primary_ability``.  This
module is the single place that reads it, because the previous code guessed the
ability from the family-id prefix (``SM``/``EP``/``PC``/``PG``) and produced a
partition the benchmark does not use -- for instance the episodic families are
declared ``memory_ability``, so a prefix guess split one ability into two and
made the numbers incomparable with anything the benchmark reports.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

#: Where the benchmark keeps the v2 task tree: ``<root>/<ability>/<family>/``.
DEFAULT_TASKS_ROOT = (
    Path(__file__).resolve().parents[2]
    / "benchmarks" / "past-bench" / "self-evolve-tasks-v2"
)

#: The four abilities, in the order the benchmark's aggregator emits them.
ABILITIES: tuple[str, ...] = (
    "memory_ability",
    "proactive_information_gathering",
    "procedural_ability",
    "update_ability",
)


def _declared_ability(family_yaml: Path) -> str:
    """Read ``primary_ability`` from one family.yaml without a YAML dependency."""
    for line in family_yaml.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("primary_ability:"):
            value = stripped.split(":", 1)[1].strip().strip("'\"")
            if value:
                return value
    raise ValueError(f"family.yaml declares no primary_ability: {family_yaml}")


def load_family_abilities(
    tasks_root: Path | None = None,
) -> Mapping[str, str]:
    """family_id -> declared ability, read from the benchmark's task tree."""
    root = Path(tasks_root) if tasks_root is not None else DEFAULT_TASKS_ROOT
    if not root.is_dir():
        raise ValueError(f"benchmark task tree not found: {root}")
    mapping: dict[str, str] = {}
    for ability_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        if ability_dir.name.startswith("_"):
            continue
        for family_dir in sorted(p for p in ability_dir.iterdir() if p.is_dir()):
            family_yaml = family_dir / "family.yaml"
            if not family_yaml.is_file():
                continue
            ability = _declared_ability(family_yaml)
            if ability != ability_dir.name:
                raise ValueError(
                    f"{family_dir.name} declares {ability} but sits under "
                    f"{ability_dir.name}; the task tree and the declaration disagree"
                )
            if ability not in ABILITIES:
                raise ValueError(f"unknown ability declared: {ability}")
            if family_dir.name in mapping:
                raise ValueError(f"family declared twice: {family_dir.name}")
            mapping[family_dir.name] = ability
    if not mapping:
        raise ValueError(f"no families found under {root}")
    return mapping


def ability_of(family_id: str, tasks_root: Path | None = None) -> str:
    """The declared ability for one family, fail-closed."""
    mapping = load_family_abilities(tasks_root)
    try:
        return mapping[family_id]
    except KeyError as exc:
        raise ValueError(f"unknown family: {family_id}") from exc


__all__ = ["ABILITIES", "DEFAULT_TASKS_ROOT", "ability_of", "load_family_abilities"]
