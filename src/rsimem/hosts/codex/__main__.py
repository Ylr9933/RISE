"""Run a Codex task with the local RSIMem semantic memory store."""

from __future__ import annotations

import argparse
import sys
from uuid import uuid4

from rsimem.memory.local import build_local_runtime
from rsimem.run_contract import MethodRunIdentity

from .runner import run_codex


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Path to the RSIMem SQLite memory database")
    parser.add_argument("--prompt", help="Task for Codex; read from stdin if omitted")
    parser.add_argument("--namespace", default="default", help="Memory namespace")
    parser.add_argument("--limit", type=int, default=5, help="Maximum number of memories")
    parser.add_argument("--cwd", help="Working directory for Codex")
    parser.add_argument("--codex", default="codex", help="Codex executable")
    parser.add_argument(
        "--codex-arg", action="append", default=[], metavar="ARG",
        help="Pass one argument to codex exec; repeat for multiple arguments",
    )
    args = parser.parse_args(argv)
    prompt = args.prompt if args.prompt is not None else sys.stdin.read()
    identity = uuid4().hex
    run = MethodRunIdentity(
        run_id=f"run.codex.{identity}",
        session_id=f"session.codex.{identity}",
        task_id=f"task.codex.{identity}",
        state_revision="revision.initial",
    )
    runtime = build_local_runtime(args.db)
    try:
        result = run_codex(
            runtime, prompt, run,
            namespace=args.namespace,
            limit=args.limit,
            executable=args.codex,
            cwd=args.cwd,
            codex_args=args.codex_arg,
        )
    finally:
        runtime.close()
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
