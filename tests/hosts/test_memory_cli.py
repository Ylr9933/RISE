"""Exercise the shared memory management entry point."""

import json

from rsimem.cli.memory import main


def test_memory_cli_manages_persistent_memory(tmp_path, capsys):
    db = str(tmp_path / "memory.sqlite3")
    assert main(["--db", db, "add", "Prefer concise answers", "--id", "preference"]) == 0
    added = json.loads(capsys.readouterr().out)
    assert added["accepted"]

    assert main(["--db", db, "list", "--query", "concise"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed[0]["id"] == "preference"
    assert listed[0]["content"] == "Prefer concise answers"

    assert main(["--db", db, "update", "preference", "Prefer detailed answers", "--revision", "stale"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "revision_conflict"
    assert main(["--db", db, "update", "preference", "Prefer detailed answers"]) == 0
    capsys.readouterr()
    assert main(["--db", db, "delete", "preference"]) == 0
    capsys.readouterr()
    assert main(["--db", db, "list"]) == 0
    assert json.loads(capsys.readouterr().out) == []
