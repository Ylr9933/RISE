#!/usr/bin/env python3
"""Verify the harness satisfies Harbor's agent contract, under Harbor's interpreter.

The agent subclasses Harbor's `BaseAgent`, and this package deliberately has no runtime
dependencies -- the measurement layer must import without a platform. So the integration
cannot be tested in this project's venv, where Harbor's own metadata is absent, and the
tests skip there. This script is where it is actually checked:

    /mnt/8t/wcx/anaconda3/envs/harbor/bin/python tools/check_agent_contract.py

It settles three things and each has failed for someone: that the class imports, that it
instantiates against the real base class rather than merely being importable, and that
Harbor can resolve it by the import path the runner will pass on the command line.
"""

from __future__ import annotations

import pathlib
import sys
import tempfile


def main() -> int:
    repo = pathlib.Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(repo))
    sys.path.insert(0, str(repo / "src"))

    try:
        from harbor.agents.factory import AgentFactory
        from harness.agent import PROMPT_PATH, STEP_BUDGET, WALL_CLOCK_BUDGET_S, HarnessAgent
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL import: {type(exc).__name__}: {exc}")
        return 1
    print("ok   harness imports against Harbor's BaseAgent")

    logs = pathlib.Path(tempfile.mkdtemp())
    try:
        agent = HarnessAgent(logs_dir=logs)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL instantiate: {type(exc).__name__}: {exc}")
        return 1
    print(f"ok   instantiates: name={agent.name()} version={agent.version()}")
    print(f"     policy {agent.model} at {agent.base_url}")
    print(f"     budgets: {STEP_BUDGET} steps, {WALL_CLOCK_BUDGET_S}s")

    try:
        resolved = AgentFactory().create_agent_from_import_path(
            "harness.agent:HarnessAgent", logs_dir=logs)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL import path: {type(exc).__name__}: {exc}")
        print("     the runner passes --agent-import-path, so this is the failure that "
              "matters")
        return 1
    print(f"ok   resolved by import path as {resolved.name()!r}")

    prompt = agent._system_prompt()
    if PROMPT_PATH.is_file() and "## Tools" in prompt:
        print(f"ok   system prompt assembled from the editable tree ({len(prompt)} chars)")
    else:
        print(f"FAIL system prompt: {PROMPT_PATH} present={PROMPT_PATH.is_file()}")
        return 1

    # The abstract methods must all be implemented, or the class would not have
    # instantiated -- which is the check above. Stated so the reason is not mysterious.
    print("\nall contract checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
