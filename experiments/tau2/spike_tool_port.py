"""Spike 0a: tau2-Bench tools callable through the port, with the DB actually changing.

This is the smallest decisive step of adapting tau2 into our framework.  It does not
call a model and does not own a conversation; it answers one question -- can a hermes
tool call reach tau2's environment and mutate the benchmark database -- because every
later stage rests on it.

Run with the isolated venv that has both sides installed:

    PYTHONPATH=src .scratch/w10/.venv/bin/python experiments/tau2/spike_tool_port.py

Not a test: it prints an evidence block for the log.  `tests/hosts/test_tau2_tool_port.py`
carries the assertions.
"""

from __future__ import annotations

import json
import sys

sys.path.insert(0, "src")


def main(domain: str = "mock") -> int:
    from tau2.registry import registry as tau2_registry

    from rsimem.hosts.hermes.hermes_tau2_toolset import DEFAULT_TOOLSET, register_tau2_toolset

    environment = tau2_registry.get_env_constructor(domain)()
    print(f"domain={domain} environment={type(environment).__name__}")

    tau2_tools = environment.get_tools()
    print(f"tau2 exposes {len(tau2_tools)} tools: {[t.name for t in tau2_tools]}")

    names = register_tau2_toolset(environment, toolset_name=DEFAULT_TOOLSET)
    print(f"registered into hermes toolset {DEFAULT_TOOLSET!r}: {list(names)}")

    from tools.registry import registry as hermes_registry

    definitions = hermes_registry.get_definitions(set(names))
    print(f"hermes sees {len(definitions)} schema(s) for that toolset")
    assert len(definitions) == len(names), "every registered tool must have a schema"

    # A read-only call, then a mutating one, then the state it should have changed.
    users_raw = hermes_registry.dispatch("get_users", {})
    print(f"get_users raw -> {users_raw[:200]}")
    users = json.loads(users_raw)
    if isinstance(users, dict):  # the registry reports failures as {"error": ...}
        print(f"PORT FAILED: {users}")
        return 1
    print(f"get_users -> {len(users)} user(s)")
    if not users:
        print("SKIP: the mock database has no users")
        return 1
    first = users[0] if isinstance(users[0], dict) else {"user_id": users[0]}
    user_id = first.get("user_id") or first.get("id")

    created_raw = hermes_registry.dispatch(
        "create_task",
        {"user_id": user_id, "title": "rsimem spike task", "description": "port check"},
    )
    print(f"create_task raw -> {created_raw[:160]}")
    store = environment.tools.db.tasks
    if not store:
        print("PORT FAILED: create_task did not reach the benchmark database")
        return 1
    task_id = sorted(store)[-1]
    print(f"create_task -> {task_id} (read back from the benchmark's own store)")
    status_before = str(store[task_id].status)

    update_raw = hermes_registry.dispatch(
        "update_task_status", {"task_id": task_id, "status": "completed"}
    )
    print(f"update_task_status raw -> {update_raw[:160]}")
    # The assertion is on the benchmark's database, not on a tool's return value: a
    # failed dispatch comes back as {"error": ...}, which is truthy and would otherwise
    # read as success.
    status_after = str(store[task_id].status)
    print(f"status {status_before} -> {status_after}")

    ok = status_before != "completed" and status_after == "completed"
    print("RESULT:", "port works: tau2 tools called, benchmark database mutated" if ok else "PORT FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(*(sys.argv[1:2] or ["mock"])))
