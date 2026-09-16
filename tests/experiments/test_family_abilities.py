"""A family's ability is the benchmark's declaration, not a guess from its id.

The retired code inferred the ability from the family-id prefix (SM/EP/PC/PG)
and produced a partition the benchmark does not use.  The regression is concrete:
the episodic families are declared ``memory_ability``, so the guess split one
ability in two and made the numbers incomparable with anything the benchmark
reports.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from experiments.analysis.family_abilities import (
    ABILITIES,
    ability_of,
    load_family_abilities,
)


def test_declared_abilities_match_the_benchmark_order() -> None:
    from past_bench.metrics.v2_layer1 import V2_ABILITIES

    assert tuple(sorted(V2_ABILITIES)) == ABILITIES


def test_every_family_resolves_to_a_declared_ability() -> None:
    mapping = load_family_abilities()
    assert len(mapping) == 26
    assert set(mapping.values()) <= set(ABILITIES)


def test_the_split_is_the_benchmarks_not_ours() -> None:
    counts = Counter(load_family_abilities().values())
    assert dict(counts) == {
        "memory_ability": 5,
        "procedural_ability": 8,
        "proactive_information_gathering": 6,
        "update_ability": 7,
    }


def test_episodic_families_belong_to_memory_ability() -> None:
    """The exact case the prefix guess got wrong."""
    mapping = load_family_abilities()
    assert mapping["EP01_prior_case_recall"] == "memory_ability"
    assert mapping["SM01_preference_adoption"] == "memory_ability"


def test_unknown_family_fails_closed() -> None:
    with pytest.raises(ValueError, match="unknown family"):
        ability_of("ZZ99_not_a_family")


def test_a_family_that_contradicts_its_directory_fails_closed(tmp_path: Path) -> None:
    family = tmp_path / "memory_ability" / "SM01_thing"
    family.mkdir(parents=True)
    (family / "family.yaml").write_text(
        "id: SM01_thing\nprimary_ability: procedural_ability\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="sits under|disagree"):
        load_family_abilities(tmp_path)


def test_an_undeclared_ability_fails_closed(tmp_path: Path) -> None:
    family = tmp_path / "vibes_ability" / "SM01_thing"
    family.mkdir(parents=True)
    (family / "family.yaml").write_text(
        "id: SM01_thing\nprimary_ability: vibes_ability\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="sits under|disagree|unknown ability"):
        load_family_abilities(tmp_path)


def test_a_missing_tree_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="task tree not found"):
        load_family_abilities(tmp_path / "absent")
