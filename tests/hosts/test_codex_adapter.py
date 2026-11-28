import json
import subprocess

from rsimem.hosts.codex import run_codex
from rsimem.memory.contracts import MemoryArtifact, MemoryHit, MemoryKind
from rsimem.run_contract import HostEventKind, MethodRunIdentity


class Runtime:
    def __init__(self):
        self.queries = []
        self.injected = []

    def query(self, query):
        self.queries.append(query)
        artifact = MemoryArtifact("memory.1", query.kind, "记忆内容", namespace=query.namespace)
        return (MemoryHit(artifact, rank=1, backend="local"),)

    def mark_injected(self, hits, *, surface, injection_position):
        self.injected.append((hits, surface, injection_position))


def identity():
    return MethodRunIdentity("run.1", "session.1", "task.1", "revision.1")


def test_codex_receives_memories_and_maps_public_events(monkeypatch):
    stdout = "\n".join(json.dumps(event) for event in [
        {"type": "thread.started", "thread_id": "private"},
        {"type": "item.started", "item": {"id": "item_1", "type": "command_execution", "command": "secret"}},
        {"type": "item.completed", "item": {"id": "item_1", "type": "command_execution", "aggregated_output": "secret"}},
        {"type": "turn.completed", "usage": {"input_tokens": 10, "cached_input_tokens": 2, "output_tokens": 3}},
    ])
    captured = {}

    def execute(args, **kwargs):
        captured.update(args=args, **kwargs)
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(subprocess, "run", execute)
    runtime = Runtime()
    result = run_codex(runtime, "任务", identity(), namespace="project", cwd="/tmp")
    assert captured["args"] == ["codex", "exec", "--json", "-"]
    assert "记忆内容" in captured["input"] and "任务" in captured["input"]
    assert runtime.queries[0].namespace == "project"
    assert runtime.injected[0][1:] == ("codex_prompt", "user_prompt")
    assert [event.kind for event in result.events] == [
        HostEventKind.SESSION_STARTED, HostEventKind.TOOL_CALL,
        HostEventKind.TOOL_RESULT, HostEventKind.TASK_COMPLETED,
    ]
    assert result.events[-1].attributes["input_tokens"] == 10
    assert "secret" not in str([event.payload() for event in result.events])
    assert result.stdout == stdout


def test_failed_codex_run_does_not_claim_completed_injection(monkeypatch):
    stdout = '{"type":"turn.failed","error":{"message":"failure"}}\n'
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, 1, stdout, "error"))
    runtime = Runtime()
    result = run_codex(runtime, "task", identity())
    assert result.returncode == 1
    assert result.events[0].kind == HostEventKind.TASK_FAILED
    assert runtime.injected == []


def test_cli_uses_persistent_memory(tmp_path):
    import os
    import sys

    from rsimem.memory.contracts import MemoryMutation, MemoryMutationAction
    from rsimem.memory.local import build_local_runtime

    database = tmp_path / "memory.sqlite"
    runtime = build_local_runtime(database)
    artifact = MemoryArtifact("memory.saved", MemoryKind.SEMANTIC, "architecture is layered")
    result = runtime.mutate(MemoryMutation(MemoryMutationAction.ADD, MemoryKind.SEMANTIC, artifact))
    assert result.accepted
    runtime.close()

    executable = tmp_path / "codex"
    executable.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "prompt = sys.stdin.read()\n"
        "assert 'architecture is layered' in prompt\n"
        "print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 1}}))\n"
    )
    executable.chmod(0o755)
    process = subprocess.run(
        [sys.executable, "-m", "rsimem.hosts.codex", "--db", str(database),
         "--codex", str(executable), "--prompt", "architecture"],
        capture_output=True, text=True, env=os.environ.copy(), check=False,
    )
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)["type"] == "turn.completed"
