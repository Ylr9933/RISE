"""The main table must be reproducible from the frozen artifacts.

The expected values below are copied from ``docs/current_experiment_results.md``,
which was hand-maintained.  Pinning them as a fixture turns "the paper's table is
correct" into a test, and guards the two traps found while building the generator:

* the aggregate files expose a convenient ``near.sd`` that uses a *different*
  spread convention from the documented one, so those fields cannot be read off;
* ``outputs/base_memory_formal_20260909/`` holds two naming generations of the
  same aggregate (41 files for 26 families), so a bare glob silently mixes
  generations.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from experiments.analysis.main_table import (
    DISTANCES,
    GROUPS,
    Cell,
    aggregate,
    canonical_group,
    load_adamem_aggregate,
    load_all_memory_off,
    load_authority,
    load_hermes_native,
    render_table,
    MainTableRow,
)

REPO = Path(__file__).resolve().parents[2]
LEDGER = REPO / "outputs/all_memory_off_formal_20260911/all_memory_off_result_ledger.json"
HERMES_ROOT = REPO / "outputs/base_memory_formal_20260909"
ADAMEM = REPO / "outputs/adamem_mem0_full_trajectory_26family_20260912/provider_runs/validation_aggregate.json"

pytestmark = pytest.mark.skipif(
    not LEDGER.is_file(), reason="frozen main-table artifacts are not present",
)

#: (near mean, near sd, far mean, far sd) copied verbatim from the paper-facing table.
EXPECTED: dict[str, dict[str, tuple[float, float, float, float]]] = {
    "AllMemoryOff": {
        "Semantic": (0.3970, 0.0026, 0.3943, 0.0000),
        "Episodic": (0.3133, 0.0065, 0.3083, 0.0109),
        "Procedural": (0.3560, 0.0000, 0.3560, 0.0000),
        "Proactive": (0.2968, 0.0046, 0.3060, 0.0000),
        "Overall": (0.3422, 0.0016, 0.3493, 0.0013),
    },
    "HermesNative": {
        "Semantic": (0.8818, 0.0451, 0.9125, 0.0816),
        "Episodic": (0.5279, 0.0429, 0.5093, 0.0506),
        "Procedural": (0.5323, 0.0853, 0.5306, 0.0678),
        "Proactive": (0.6888, 0.0082, 0.6896, 0.0177),
        "Overall": (0.6797, 0.0294, 0.6677, 0.0336),
    },
    "B0_mem0_static": {
        "Semantic": (0.9625, 0.0034, 0.9681, 0.0098),
        "Episodic": (0.5607, 0.0646, 0.6066, 0.0080),
        "Procedural": (0.5051, 0.0086, 0.5074, 0.0098),
        "Proactive": (0.6888, 0.0082, 0.6983, 0.0164),
        "Overall": (0.6959, 0.0083, 0.6869, 0.0081),
    },
    "B2_mem0_adamem_full_trajectory": {
        "Semantic": (0.9684, 0.0123, 0.9693, 0.0167),
        "Episodic": (0.5795, 0.0611, 0.6063, 0.0147),
        "Procedural": (0.5711, 0.0316, 0.5376, 0.0574),
        "Proactive": (0.6936, 0.0000, 0.7077, 0.0000),
        "Overall": (0.7202, 0.0116, 0.7010, 0.0222),
    },
}


def _authority():
    return load_authority(LEDGER)


def _assert_matches(cells, expected) -> None:
    for group, (near_mean, near_sd, far_mean, far_sd) in expected.items():
        near, far = cells[group]["near"], cells[group]["far"]
        assert near.mean == pytest.approx(near_mean, abs=5e-5), group
        assert near.sd == pytest.approx(near_sd, abs=5e-5), group
        assert far.mean == pytest.approx(far_mean, abs=5e-5), group
        assert far.sd == pytest.approx(far_sd, abs=5e-5), group


def test_authority_covers_the_whole_suite() -> None:
    distances, groups = _authority()
    assert len(groups) == 26
    assert len(distances) == 60  # 9 + 7 + 3 + 3 + 10 + 10 + 12 + 6
    assert canonical_group("Proactive retrieval") == "Proactive"
    # the ledger spells one group differently from the table
    assert set(groups.values()) == {"Semantic", "Episodic", "Procedural", "Proactive"}


def test_all_memory_off_row_reproduces() -> None:
    distances, groups = _authority()
    cells = aggregate(load_all_memory_off(LEDGER), task_distance=distances, family_group=groups)
    _assert_matches(cells, EXPECTED["AllMemoryOff"])
    assert cells["Semantic"]["near"].family_count == 7
    assert cells["Semantic"]["near"].task_count == 9
    assert cells["Proactive"]["near"].task_count == 12
    assert cells["Overall"]["near"].task_count == 34


def test_hermes_native_row_reproduces_and_ignores_stale_generations() -> None:
    distances, groups = _authority()
    if not HERMES_ROOT.is_dir():
        pytest.skip("hermes native aggregates not present")
    refs, ignored = load_hermes_native(HERMES_ROOT, expected_families=sorted(groups))
    # 41 files exist for 26 families; only the slug-matching generation is used
    assert len(ignored) == 15
    cells = aggregate(refs, task_distance=distances, family_group=groups)
    _assert_matches(cells, EXPECTED["HermesNative"])


def test_adamem_rows_reproduce() -> None:
    distances, groups = _authority()
    if not ADAMEM.is_file():
        pytest.skip("adamem aggregate not present")
    for condition in ("B0_mem0_static", "B2_mem0_adamem_full_trajectory"):
        refs = load_adamem_aggregate(ADAMEM, condition=condition)
        cells = aggregate(refs, task_distance=distances, family_group=groups)
        _assert_matches(cells, EXPECTED[condition])


def test_aggregate_refuses_a_task_without_a_known_distance() -> None:
    distances, groups = _authority()
    from experiments.analysis.main_table import TaskRef

    with pytest.raises(ValueError, match="no transfer distance"):
        aggregate(
            [TaskRef(family_id="SM01_preference_adoption", task_id="unknown_task", replicate=1, score=1.0)],
            task_distance=distances, family_group=groups,
        )


def test_hermes_loader_fails_closed_when_a_family_is_missing(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="missing HermesNative aggregates"):
        load_hermes_native(tmp_path, expected_families=["SM01_preference_adoption"])


def test_cell_and_row_render_the_documented_format() -> None:
    cell = Cell(mean=0.5, sd=0.25, family_count=7, task_count=9)
    assert cell.render() == "0.5000 ± 0.2500"
    row = MainTableRow(layer="L0", method="X", cells={"Semantic": {"near": cell}})
    rendered = row.render()
    assert rendered.startswith("| L0 | X | 0.5000 ± 0.2500 |")
    # three delimiters for "| Layer | Method |" plus one per cell
    assert rendered.count("|") == 3 + len(GROUPS + ("Overall",)) * len(DISTANCES)
    assert "Semantic Near" in render_table([row])
