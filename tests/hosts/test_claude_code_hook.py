from __future__ import annotations

import json
import subprocess
import sys

import pytest

from rsimem.hosts.claude_code.hook import handle_prompt
from rsimem.memory.contracts import (
    MemoryArtifact,
    MemoryEventKind,
    MemoryKind,
    MemoryMutation,
    MemoryMutationAction,
)
from rsimem.memory.local import build_local_runtime


def _add(runtime, artifact_id, content, namespace="default"):
    artifact = MemoryArtifact(artifact_id, MemoryKind.SEMANTIC, content, namespace)
    result = runtime.mutate(MemoryMutation(MemoryMutationAction.ADD, MemoryKind.SEMANTIC, artifact))
    assert result.accepted


def test_prompt_hook_queries_and_records_output(tmp_path):
    class Observer:
        def __init__(self):
            self.events = []

        def record(self, event):
            self.events.append(event)

    observer = Observer()
    runtime = build_local_runtime(tmp_path / "memory.db", observers=[observer])
    _add(runtime, "one", "Use pytest to test changes")
    _add(runtime, "other", "Unrelated", namespace="other")
    result = handle_prompt(
        {"session_id": "session-1", "hook_event_name": "UserPromptSubmit", "prompt": "pytest"},
        runtime,
    )
    output = result["hookSpecificOutput"]
    assert output["hookEventName"] == "UserPromptSubmit"
    assert "Use pytest to test changes" in output["additionalContext"]
    exposures = [event for event in observer.events if event.kind is MemoryEventKind.INJECTED]
    assert len(exposures) == 1
    assert exposures[0].artifact_ids == ("one",)
    assert exposures[0].attributes["injection_position"] == "additional_context"
    runtime.close()


def test_prompt_hook_skips_oversized_memories_and_empty_queries(tmp_path):
    runtime = build_local_runtime(tmp_path / "memory.db")
    _add(runtime, "one", "pytest " + "x" * 10_000)
    _add(runtime, "two", "pytest short")
    payload = {"session_id": "session", "hook_event_name": "UserPromptSubmit", "prompt": "pytest"}
    result = handle_prompt(payload, runtime)
    assert "pytest short" in result["hookSpecificOutput"]["additionalContext"]
    assert len(result["hookSpecificOutput"]["additionalContext"]) <= 10_000
    assert handle_prompt({**payload, "prompt": "  "}, runtime) == {}
    with pytest.raises(ValueError):
        handle_prompt({**payload, "hook_event_name": "Stop"}, runtime)
    runtime.close()


def test_command_hook_uses_persistent_database(tmp_path):
    database = tmp_path / "memory.db"
    runtime = build_local_runtime(database)
    _add(runtime, "one", "Use pytest for tests")
    runtime.close()
    result = subprocess.run(
        [sys.executable, "-m", "rsimem.hosts.claude_code.hook", "--db", str(database)],
        input=json.dumps({"session_id": "session", "hook_event_name": "UserPromptSubmit", "prompt": "pytest"}),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Use pytest for tests" in json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert result.stderr == ""


def test_command_hook_queries_chinese_and_handles_invalid_input(tmp_path):
    database = tmp_path / "memory.db"
    runtime = build_local_runtime(database)
    _add(runtime, "one", "项目架构以 RSIMem 为中心")
    runtime.close()
    command = [sys.executable, "-m", "rsimem.hosts.claude_code.hook", "--db", str(database)]
    result = subprocess.run(
        command,
        input=json.dumps({"session_id": "session", "hook_event_name": "UserPromptSubmit", "prompt": "请检查项目架构"}),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "项目架构" in json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    invalid = subprocess.run(command, input="invalid", capture_output=True, text=True)
    assert invalid.returncode == 1
    assert invalid.stdout == ""
    assert "JSONDecodeError" in invalid.stderr
