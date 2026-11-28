"""Phase acceptance must find the results the benchmark actually wrote.

The paired-persistence protocol is the one every formal row uses, because
``AblationLift`` is undefined without a without-persistence arm -- and that is
exactly the protocol under which PAST-Bench writes its results one directory
below the trace root.  A checker that reads only the flat path therefore does not
run at all on a formal run: it fails after the provider has been paid, on results
that are on disk and complete.  These tests pin both layouts so neither can be
dropped by accident.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rsimem.evaluation.acceptance import (
    PAIRED_PERSISTENCE_VARIANTS,
    require_complete_phase,
)


def _episode(task_id: str, *, complete: bool = True) -> dict[str, object]:
    return {"task_id": task_id, "token_usage": {"model_usage_complete": complete}}


def _write(root: Path, *, episodes: list[dict[str, object]], variant: str | None = None) -> Path:
    directory = root if variant is None else root / variant
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "sequence_results.json"
    path.write_text(json.dumps({"episodes": episodes}), encoding="utf-8")
    return path


# -- the layout PAST-Bench actually writes -------------------------------------------------


def test_a_flat_layout_is_accepted(tmp_path: Path) -> None:
    """A single-variant phase writes at the root, so that layout must keep working."""

    _write(tmp_path, episodes=[_episode("ep.1"), _episode("ep.2")])

    payloads = require_complete_phase(tmp_path, phase_name="AdaMem")

    assert len(payloads) == 1
    assert [item["task_id"] for item in payloads[0]["episodes"]] == ["ep.1", "ep.2"]


def test_a_paired_layout_is_found_one_level_down(tmp_path: Path) -> None:
    """The regression: paired variants were never read, so a completed run failed."""

    for label in PAIRED_PERSISTENCE_VARIANTS:
        _write(tmp_path, episodes=[_episode("ep.1")], variant=label)

    payloads = require_complete_phase(tmp_path, phase_name="AdaMem")

    assert len(payloads) == len(PAIRED_PERSISTENCE_VARIANTS)


def test_every_paired_arm_is_validated_not_just_the_first(tmp_path: Path) -> None:
    """A completed with-persistence arm must not mask an incomplete control.

    Accepting the first readable arm would report a phase as complete while the
    control that ``AblationLift`` subtracts is missing its usage -- which is the
    measurement the pair exists to produce.
    """

    _write(tmp_path, episodes=[_episode("ep.1")], variant="with_persistence")
    _write(
        tmp_path,
        episodes=[_episode("ep.1", complete=False)],
        variant="without_persistence",
    )

    with pytest.raises(RuntimeError, match="incomplete model usage for ep.1"):
        require_complete_phase(tmp_path, phase_name="AdaMem")


def test_one_paired_arm_alone_is_enough_to_accept(tmp_path: Path) -> None:
    """A phase that only ran one variant is still readable rather than refused."""

    _write(tmp_path, episodes=[_episode("ep.1")], variant="with_persistence")

    assert len(require_complete_phase(tmp_path, phase_name="AdaMem")) == 1


# -- what it must still refuse -------------------------------------------------------------


def test_no_results_anywhere_is_refused_with_the_root_named(tmp_path: Path) -> None:
    """The message has to say which directory was searched.

    The old failure named neither the path nor the layout it expected, which is
    how a path mismatch read as a missing run.
    """

    with pytest.raises(RuntimeError, match="no readable sequence results"):
        require_complete_phase(tmp_path, phase_name="AdaMem")


def test_an_unreadable_payload_is_refused(tmp_path: Path) -> None:
    (tmp_path / "sequence_results.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(RuntimeError, match="no readable sequence results"):
        require_complete_phase(tmp_path, phase_name="AdaMem")


def test_a_payload_without_episodes_is_refused(tmp_path: Path) -> None:
    (tmp_path / "sequence_results.json").write_text(json.dumps({"episodes": []}), encoding="utf-8")

    with pytest.raises(RuntimeError, match="has no episodes"):
        require_complete_phase(tmp_path, phase_name="AdaMem")


def test_a_missing_usage_block_is_refused(tmp_path: Path) -> None:
    """Absent usage is not complete usage: the same rule as everywhere else here."""

    _write(tmp_path, episodes=[{"task_id": "ep.1"}])

    with pytest.raises(RuntimeError, match="incomplete model usage for ep.1"):
        require_complete_phase(tmp_path, phase_name="AdaMem")


def test_the_flat_layout_wins_when_both_exist(tmp_path: Path) -> None:
    """Ambiguity is resolved in favour of the path the caller pointed at.

    A flat file at the root is a single-variant phase by definition; treating it as
    a peer of variant subdirectories would validate a phase against results from a
    different run that happens to share the directory.
    """

    _write(tmp_path, episodes=[_episode("flat")])
    for label in PAIRED_PERSISTENCE_VARIANTS:
        _write(tmp_path, episodes=[_episode("nested")], variant=label)

    payloads = require_complete_phase(tmp_path, phase_name="AdaMem")

    assert len(payloads) == 1
    assert [item["task_id"] for item in payloads[0]["episodes"]] == ["flat"]
