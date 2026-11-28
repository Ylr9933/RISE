"""Retrieve RSIMem semantic memories for Claude Code prompt hooks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping

from rsimem.memory.contracts import MemoryKind, MemoryQuery
from rsimem.memory.runtime import MemoryRuntime


_CONTEXT_LIMIT = 10_000
_CONTEXT_HEADER = "Relevant RSIMem memories:\n"


def handle_prompt(
    payload: Mapping[str, Any],
    runtime: MemoryRuntime,
    *,
    namespace: str = "default",
    limit: int = 5,
) -> dict[str, Any]:
    """Return a Claude hook response using the submitted prompt as a query."""
    if payload.get("hook_event_name") != "UserPromptSubmit":
        raise ValueError("expected a UserPromptSubmit hook")
    if not isinstance(payload.get("session_id"), str) or not payload["session_id"]:
        raise ValueError("missing session_id")
    prompt = payload.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("missing prompt")
    if not prompt.strip():
        return {}

    hits = runtime.query(MemoryQuery(MemoryKind.SEMANTIC, prompt, namespace, limit))
    selected = []
    context = _CONTEXT_HEADER
    for hit in hits:
        entry = f"\n- {hit.artifact.content}\n"
        if len(context) + len(entry) > _CONTEXT_LIMIT:
            continue
        context += entry
        selected.append(hit)
    if not selected:
        return {}
    runtime.mark_injected(
        selected,
        surface="claude_code.user_prompt_submit",
        injection_position="additional_context",
    )
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="RSIMem SQLite database")
    parser.add_argument("--namespace", default="default")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be positive")

    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("hook input must be a JSON object")
        from rsimem.memory.local import build_local_runtime

        runtime = build_local_runtime(args.db.expanduser())
        try:
            response = handle_prompt(payload, runtime, namespace=args.namespace, limit=args.limit)
        finally:
            runtime.close()
        print(json.dumps(response, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"RSIMem Claude hook failed ({type(exc).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
