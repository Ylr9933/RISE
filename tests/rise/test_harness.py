"""The harness under test: its output contract, its budgets, and its failure modes.

Two of these tests encode bugs that were hit for real in this workspace's earlier line, and
both were silent rather than loud -- a reply that parsed to the wrong thing, and a transport
failure that looked like a step. A harness that scores zero quietly is worse than one that
crashes, because the zero goes into a table.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

import pytest

from harness import parse, tools
from harness.parse import first_object

#: The agent subclasses Harbor's BaseAgent, which lives in a separate interpreter on this
#: machine (the harbor conda env) and is not a dependency of this package -- the measurement
#: layer must stay importable without a platform, which is why `rise` has no runtime
#: dependencies at all. So the path is located rather than required, and the tests that need
#: it skip with a reason instead of failing, because a missing platform is not a defect in
#: the harness.
_HARBOR_CANDIDATES = (
    os.environ.get("HARBOR_SRC", ""),
    "/mnt/20t/wcx/code/skillnetgym/harbor-main/src",
)


def _harbor_unavailable() -> str | None:
    """Why the agent contract cannot be checked here, or None if it can.

    Harbor is a *platform*, not a dependency: this package has no runtime dependencies and
    must stay importable without one. Locating Harbor's source is not enough, because its
    `__init__` reads its own installed distribution metadata, so a source path on `sys.path`
    imports and then fails. The agent contract is therefore verified by
    `tools/check_agent_contract.py`, run under the interpreter Harbor is installed in, and
    these tests skip with the reason rather than pretending to cover it.
    """
    for candidate in _HARBOR_CANDIDATES:
        if candidate and (pathlib.Path(candidate) / "harbor").is_dir():
            if candidate not in sys.path:
                sys.path.insert(0, candidate)
    try:
        import harbor  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return f"Harbor is not installed here ({type(exc).__name__})"
    return None


_HARBOR_WHY = _harbor_unavailable()
_needs_harbor = pytest.mark.skipif(
    _HARBOR_WHY is not None,
    reason=(_HARBOR_WHY or "") + "; the contract is checked by "
           "tools/check_agent_contract.py under the platform interpreter")

@_needs_harbor
def test_the_agent_exposes_the_harbor_contract():
    from harness.agent import HarnessAgent
    assert HarnessAgent.name() == "rise-harness"
    assert HarnessAgent.version
    assert hasattr(HarnessAgent, "setup") and hasattr(HarnessAgent, "run")


@_needs_harbor
def test_the_system_prompt_is_read_from_the_editable_tree():
    """The search role writes text, so the parts of the harness it can meaningfully change
    have to be text. If the prompt were a string in this module, a PRODUCT edit would mean
    rewriting code and the arms would be confounded with prose-versus-code edits."""
    import pathlib
    import tempfile
    from harness.agent import HarnessAgent, HERE
    agent = HarnessAgent(logs_dir=pathlib.Path(tempfile.mkdtemp()))
    prompt = agent._system_prompt()
    assert (HERE / "prompt.md").read_text().splitlines()[1] in prompt
    assert "## Tools" in prompt


@_needs_harbor
def test_an_unreachable_policy_is_not_disguised_as_a_step(monkeypatch):
    """The first draft returned a well-formed action that ran `true`. That is the worst
    available behaviour: it looks like a step, costs a step, does nothing, and the
    transcript cannot tell it from the model choosing to do nothing."""
    import pathlib
    import tempfile
    import urllib.request

    from harness.agent import HarnessAgent, PolicyUnavailable

    def explode(*_args, **_kwargs):
        raise OSError("connection reset")

    monkeypatch.setattr(urllib.request, "urlopen", explode)
    agent = HarnessAgent(logs_dir=pathlib.Path(tempfile.mkdtemp()))
    with pytest.raises(PolicyUnavailable):
        agent._ask("system", "user")


@_needs_harbor
def test_a_write_quotes_its_heredoc_delimiter_so_dollars_survive():
    """An unquoted heredoc expands `$` and backticks inside the content, mangling an
    ordinary solution in a way that looks like the model wrote the wrong code."""
    import asyncio
    import pathlib
    import tempfile

    from harness.agent import HarnessAgent

    class FakeEnv:
        def __init__(self):
            self.script = ""

        async def exec(self, command, **_kw):
            self.script = command
            return type("R", (), {"return_code": 0, "stdout": "", "stderr": ""})()

    agent = HarnessAgent(logs_dir=pathlib.Path(tempfile.mkdtemp()))
    env = FakeEnv()
    asyncio.run(agent._write_file("/app/x.py", "price = f'${x}'", env))
    assert "<<'RISE_EOF_7f3a'" in env.script, "delimiter must be quoted"
    assert "${x}" in env.script, "content must pass through unexpanded"


@_needs_harbor
def test_the_task_survives_the_whole_episode():
    """The real bug, found by running one task rather than by any test: the loop replaced its
    single user message with each tool result instead of accumulating, so the task vanished
    after the first call. The agent knew to look at /app at step 0 and by step 15 reported
    that no task had been given."""
    import asyncio
    import pathlib
    import tempfile

    from harness.agent import HarnessAgent

    seen: list[list[dict]] = []

    class FakeEnv:
        async def exec(self, command, **_kw):
            return type("R", (), {"return_code": 0, "stdout": "ok", "stderr": ""})()

    agent = HarnessAgent(logs_dir=pathlib.Path(tempfile.mkdtemp()))
    replies = iter(['{"action": "exec", "command": "ls"}'] * 3
                   + ['{"action": "done", "thought": "finished"}'])

    def fake_ask(messages):
        seen.append([dict(m) for m in messages])
        return next(replies), {}

    agent._ask = fake_ask  # type: ignore[method-assign]
    asyncio.run(agent.run("THE TASK STATEMENT", FakeEnv(), _context()))

    assert len(seen) == 4, "one call per step"
    for index, conversation in enumerate(seen):
        texts = " ".join(m["content"] for m in conversation)
        assert "THE TASK STATEMENT" in texts, f"call {index} lost the task"
        assert all(m["role"] in ("system", "user", "assistant") for m in conversation)
    # Tool results accumulate rather than replacing one another.
    assert sum(1 for m in seen[-1] if m["role"] == "assistant") == 3


@_needs_harbor
def test_trimming_keeps_the_task_and_says_what_it_dropped():
    """Silently dropping turns makes an agent conclude it never tried something and repeat
    the work."""
    from harness.agent import HISTORY_KEPT, _trim
    messages = [{"role": "system", "content": "sys"},
                {"role": "user", "content": "Task:\n\nTHE TASK"}]
    for i in range(60):
        messages.append({"role": "assistant", "content": f"a{i}"})
        messages.append({"role": "user", "content": f"u{i}"})
    _trim(messages)
    assert messages[0]["role"] == "system"
    assert "THE TASK" in messages[1]["content"], "the task must never be dropped"
    assert len(messages) <= HISTORY_KEPT + 3, len(messages)
    assert any("omitted" in m["content"] for m in messages[:4])


def _context():
    from harbor.models.agent.context import AgentContext
    return AgentContext()


@_needs_harbor
def test_done_without_verification_is_refused_then_model_can_verify():
    """The real bug we observed: run tests, rewrite the file, then say done with a stale
    "tests passed" claim. The first done must not exit; it is turned into a user message, the
    model runs a test command, and only the second done ends the episode."""
    import asyncio
    import json
    import pathlib
    import tempfile

    from harness.agent import HarnessAgent

    class FakeEnv:
        commands = []
        async def exec(self, command, **_kw):
            self.commands.append(command)
            return type("R", (), {"return_code": 0, "stdout": "1 passed", "stderr": ""})()

    agent = HarnessAgent(logs_dir=pathlib.Path(tempfile.mkdtemp()))
    replies = iter([
        json.dumps({"action": "write", "command": "/app/solution.py",
                    "content": "answer = 42"}),
        json.dumps({"action": "done", "thought": "tests passed earlier"}),
        json.dumps({"action": "exec", "command": "python3 /app/test_solution.py"}),
        json.dumps({"action": "done", "thought": "verified after final write"}),
    ])
    seen = []
    def ask(messages):
        seen.append([dict(m) for m in messages])
        return next(replies), {}
    agent._ask = ask  # type: ignore[method-assign]
    env = FakeEnv()
    asyncio.run(agent.run("Write and test the solution", env, _context()))

    assert len(env.commands) == 2
    assert "RISE_EOF_7f3a" in env.commands[0], "write is executed through the environment"
    assert env.commands[1] == "python3 /app/test_solution.py"
    transcript = "\n".join(agent.transcript)
    assert "done refused" in transcript
    assert "successful test command" in transcript
    assert transcript.endswith("done: verified after final write")
    # The blocker must be sent back, so the model can act on it rather than silently loop.
    assert any("successful test command" in m.get("content", "")
               for m in seen[2])
