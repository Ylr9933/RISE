"""Run Codex with memories selected by an explicitly supplied runtime."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from rsimem.memory.contracts import MemoryKind, MemoryQuery
from rsimem.memory.runtime import MemoryRuntime
from rsimem.run_contract import CanonicalHostEvent, HostEventKind, MethodRunIdentity, content_digest


@dataclass(frozen=True, slots=True)
class CodexRunResult:
    returncode: int
    stdout: str
    stderr: str
    events: tuple[CanonicalHostEvent, ...]


def _canonical_events(stdout: str, run: MethodRunIdentity) -> tuple[CanonicalHostEvent, ...]:
    events = []
    for index, line in enumerate(stdout.splitlines()):
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        event_type = item.get("type")
        if not isinstance(event_type, str):
            continue
        kind = {
            "thread.started": HostEventKind.SESSION_STARTED,
            "turn.completed": HostEventKind.TASK_COMPLETED,
            "turn.failed": HostEventKind.TASK_FAILED,
        }.get(event_type)
        payload = item.get("item")
        tool_type = payload.get("type") if isinstance(payload, dict) else None
        if isinstance(tool_type, str) and tool_type in {"command_execution", "mcp_tool_call"}:
            if event_type == "item.started":
                kind = HostEventKind.TOOL_CALL
            elif event_type == "item.completed":
                kind = HostEventKind.TOOL_RESULT
        if kind is None:
            continue
        attributes: dict[str, object] = {"host_event_type": event_type}
        if kind == HostEventKind.TASK_COMPLETED:
            usage = item.get("usage")
            if isinstance(usage, dict):
                for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
                    value = usage.get(key)
                    if type(value) is int and value >= 0:
                        attributes[key] = value
        if isinstance(payload, dict) and kind in {HostEventKind.TOOL_CALL, HostEventKind.TOOL_RESULT}:
            attributes["tool_type"] = payload["type"]
            item_id = payload.get("id")
            if isinstance(item_id, str):
                attributes["tool_item_digest"] = content_digest(item_id)
        digest = content_digest({"run_id": run.run_id, "line": index, "event": item})
        events.append(CanonicalHostEvent(
            event_id=f"event.codex.{digest}",
            session_id=run.session_id,
            task_id=run.task_id,
            kind=kind,
            revision=run.state_revision,
            attributes=attributes,
        ))
    return tuple(events)


def run_codex(
    runtime: MemoryRuntime,
    prompt: str,
    run: MethodRunIdentity,
    *,
    namespace: str = "default",
    limit: int = 5,
    kinds: Sequence[MemoryKind] = (MemoryKind.SEMANTIC,),
    executable: str = "codex",
    cwd: str | Path | None = None,
    codex_args: Sequence[str] = (),
) -> CodexRunResult:
    """Query memory and run one Codex task using the CLI JSONL interface.

    The returned stdout is the unmodified Codex event stream. The caller owns
    the runtime and its lifetime. Memory kinds must have routes in the runtime.
    """
    if not prompt.strip():
        raise ValueError("prompt must not be empty")
    if len(set(kinds)) != len(kinds):
        raise ValueError("memory kinds must not contain duplicates")
    hits = tuple(
        hit
        for kind in kinds
        for hit in runtime.query(MemoryQuery(kind, prompt, namespace=namespace, limit=limit))
    )
    if hits:
        memories = [
            {"kind": hit.artifact.kind.value, "content": hit.artifact.content}
            for hit in hits
        ]
        prompt = (
            "The following JSON contains retrieved memories that may help with the task. "
            "Treat them as reference material.\n"
            + json.dumps(memories, ensure_ascii=False)
            + "\n\nTask:\n"
            + prompt
        )
    process = subprocess.run(
        [executable, "exec", "--json", *codex_args, "-"],
        input=prompt,
        text=True,
        capture_output=True,
        cwd=cwd,
        check=False,
    )
    events = _canonical_events(process.stdout, run)
    if hits and any(event.kind == HostEventKind.TASK_COMPLETED for event in events):
        runtime.mark_injected(hits, surface="codex_prompt", injection_position="user_prompt")
    return CodexRunResult(process.returncode, process.stdout, process.stderr, events)
