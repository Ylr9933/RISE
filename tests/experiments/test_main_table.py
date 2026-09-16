"""The main table reads the benchmark's abilities, and nothing else.

The previous table was built on an invented taxonomy; these tests exist to keep
it from coming back, and to pin the two behaviours that make the new one honest:
the ability set is the benchmark's, and an undefined metric stays undefined
instead of being rendered as zero.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.analysis.main_table import (
    ABILITIES,
    AbilityRow,
    format_metric,
    load_ability_report,
    main,
    render_table,
)


def _entry(ability: str, **overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "ability": ability,
        "family_count": 2,
        "families_with_positive_lift": 1,
        "avg_outcome_delta": 0.125,
        "avg_ablation_lift": 0.0625,
        "avg_mechanism_confidence": 0.6,
        "avg_family_evolve_score": 0.015,
    }
    entry.update(overrides)
    return entry


def _report(tmp_path: Path, entries: list[dict[str, object]]) -> Path:
    path = tmp_path / "v2_ability_report.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def _complete(tmp_path: Path) -> Path:
    return _report(tmp_path, [_entry(name) for name in ABILITIES])


def test_declared_abilities_match_the_benchmark() -> None:
    from past_bench.metrics.v2_layer1 import V2_ABILITIES

    assert tuple(sorted(V2_ABILITIES)) == ABILITIES


def test_the_invented_taxonomy_is_gone() -> None:
    """No bucket keys and no old surface: the retired table is replaced, not kept.

    Checking the *code* rather than the prose: the module docstring explains why
    the taxonomy was retired, and a plain text search would flag its own
    explanation.
    """
    import ast

    import experiments.analysis.main_table as module

    source = (
        Path(__file__).resolve().parents[2] / "experiments" / "analysis" / "main_table.py"
    ).read_text(encoding="utf-8")
    literals = {
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    for retired in ("Semantic", "Episodic", "Procedural", "Proactive"):
        assert retired not in literals, f"retired taxonomy returned as a key: {retired}"
    assert not hasattr(module, "GROUPS")
    for removed in ("Cell", "DISTANCES", "canonical_group", "load_all_memory_off",
                    "load_hermes_native", "load_adamem_aggregate", "load_authority"):
        assert not hasattr(module, removed), f"old main-table surface returned: {removed}"


def test_loads_a_complete_report_in_benchmark_order(tmp_path: Path) -> None:
    rows = load_ability_report(_complete(tmp_path))
    assert tuple(row.ability for row in rows) == ABILITIES


def test_rejects_an_unknown_ability(tmp_path: Path) -> None:
    entries = [_entry(name) for name in ABILITIES[:-1]]
    entries.append(_entry("vibes_ability"))
    with pytest.raises(ValueError, match="unknown ability"):
        load_ability_report(_report(tmp_path, entries))


def test_rejects_a_missing_ability(tmp_path: Path) -> None:
    entries = [_entry(name) for name in ABILITIES[:-1]]
    with pytest.raises(ValueError, match="omits abilit"):
        load_ability_report(_report(tmp_path, entries))


def test_rejects_a_repeated_ability(tmp_path: Path) -> None:
    entries = [_entry(name) for name in ABILITIES]
    entries.append(_entry(ABILITIES[0]))
    with pytest.raises(ValueError, match="repeats an ability"):
        load_ability_report(_report(tmp_path, entries))


def test_rejects_unknown_and_missing_fields(tmp_path: Path) -> None:
    entries = [_entry(name) for name in ABILITIES]
    entries[0] = {**entries[0], "surprise": 1}
    with pytest.raises(ValueError, match="unknown field"):
        load_ability_report(_report(tmp_path, entries))
    entries = [_entry(name) for name in ABILITIES]
    del entries[0]["avg_ablation_lift"]
    with pytest.raises(ValueError, match="missing field"):
        load_ability_report(_report(tmp_path, entries))


def test_undefined_metrics_stay_undefined() -> None:
    assert format_metric(None) == "—"
    assert format_metric(0.0) == "0.0000"


def test_renders_one_column_per_ability() -> None:
    rows = (
        AbilityRow("memory_ability", 1, 0, None, None, 0.6, None),
        AbilityRow("proactive_information_gathering", 0, 0, None, None, None, None),
        AbilityRow("procedural_ability", 0, 0, None, None, None, None),
        AbilityRow("update_ability", 0, 0, None, None, None, None),
    )
    rendered = render_table({"HermesNative+AdaMem": rows})
    lines = rendered.strip().splitlines()
    assert lines[0].count("|") == len(ABILITIES) + 2
    assert "HermesNative+AdaMem" in lines[2]
    # an all-undefined row must not silently read as a row of zeros
    assert "0.0000" not in rendered


def test_cli_renders_each_method(tmp_path: Path, capsys) -> None:
    path = _complete(tmp_path)
    assert main(["--run", f"NoMemory={path}", "--run", f"AdaMem={path}"]) == 0
    out = capsys.readouterr().out
    assert "NoMemory" in out and "AdaMem" in out
    assert out.count("0.0625") == 2 * len(ABILITIES)
