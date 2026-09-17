"""What a run was made of, checked against what it must not contain.

Provenance is only useful if it is both complete enough to place a run and free of the
things that would make a repeated run look different.  Those two pull in opposite
directions -- the machine that produced a result is exactly what one is tempted to record
-- so both directions are pinned here.
"""

from __future__ import annotations

import json
from pathlib import Path

from rsimem.campaign.provenance import (
    capture_provenance,
    environment_provenance,
    git_provenance,
    read_pin,
    write_provenance,
)


def test_it_records_the_revision_and_whether_the_tree_was_clean(tmp_path: Path) -> None:
    record = git_provenance(tmp_path)
    # a directory that is not a repository is recorded as unknown, not as an error
    assert set(record) == {"revision", "workingTreeClean"}
    assert record["revision"] is None or isinstance(record["revision"], str)


def test_an_absent_git_does_not_stop_a_run(monkeypatch, tmp_path: Path) -> None:
    """A run must still be able to say what it can."""

    from rsimem.campaign import provenance as module

    monkeypatch.setattr(module, "_git", lambda *args, **kwargs: None)
    record = git_provenance(tmp_path)
    assert record == {"revision": None, "workingTreeClean": None}


def test_the_environment_names_what_is_missing_rather_than_leaving_it_blank() -> None:
    record = environment_provenance()
    assert record["pythonVersion"]
    assert isinstance(record["distributions"], dict)
    for name in record["missingNamedDistributions"]:
        assert name not in record["distributions"]


def test_no_machine_details_are_recorded() -> None:
    """A path or a hostname identifies a machine; a revision identifies a run."""

    record = capture_provenance(repo_root=Path("/tmp/does-not-matter"))
    rendered = json.dumps(record)
    assert "/tmp/does-not-matter" not in rendered
    assert "hostname" not in rendered.lower()
    for key in ("cwd", "user", "home", "editable"):
        assert key not in rendered.lower()


def test_the_benchmark_pin_is_copied_rather_than_summarised(tmp_path: Path) -> None:
    pin = tmp_path / "PIN"
    pin.write_text("harness_commit=abc123\ndata_version=v1.0.1\n", encoding="utf-8")
    record = read_pin(pin)
    assert record["present"] is True
    assert record["raw"]["harness_commit"] == "abc123"
    assert record["raw"]["data_version"] == "v1.0.1"


def test_a_missing_pin_is_said_not_omitted(tmp_path: Path) -> None:
    """"No pin" and "an empty pin" mean different things to a reader."""

    record = read_pin(tmp_path / "PIN")
    assert record == {"present": False, "path": "PIN"}
    # the file itself is named, never its directory
    assert str(tmp_path) not in json.dumps(record)


def test_the_whole_record_round_trips_through_a_file(tmp_path: Path) -> None:
    record = capture_provenance(
        repo_root=tmp_path,
        tau2_root=tmp_path,
        configuration={"arm": "L1", "channels": ["terminal_outcome"]},
    )
    target = write_provenance(tmp_path / "out" / "arm.provenance.json", record)
    assert json.loads(target.read_text(encoding="utf-8"))["configuration"]["arm"] == "L1"


def test_the_real_repository_pin_is_readable() -> None:
    """The vendored benchmark's pin exists and says which data the runs used."""

    root = Path(__file__).resolve().parents[2] / "benchmarks" / "tau2-bench"
    if not (root / "PIN").is_file():  # pragma: no cover - vendored tree is present here
        return
    record = read_pin(root / "PIN")
    assert record["present"] is True and record["raw"]
