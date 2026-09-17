"""The hermes host factory: how a method contribution actually takes effect.

Everything here is about the three ways a contribution changes a run -- toolsets, the
environment hermes reads while it builds, and the turn wrapper -- plus the one thing that
would corrupt a comparison silently: an environment left behind.

The host is faked at its own boundary (``build_hermes_tau2_agent`` and
``hermes_agent_turn``), so this runs without hermes installed and still exercises the
factory's real logic.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from rsimem.campaign.tau2_arm import MethodContribution, no_memory_arm
from rsimem.hosts.hermes import hermes_tau2_host
from rsimem.hosts.hermes.hermes_tau2_host import build_hermes_host, memory_contribution


class _FakeAgent:
    pass


@pytest.fixture
def built(monkeypatch):
    """Records what the factory asked hermes to build, and the environment it saw."""

    seen: dict = {}

    def fake_build(**kwargs):
        seen["kwargs"] = kwargs
        seen["hermes_home"] = os.environ.get("HERMES_HOME")
        return _FakeAgent()

    def fake_turn(agent, usage=None):
        seen["agent"] = agent
        seen["usage"] = usage

        def turn(user_message, history):
            if usage is not None:
                usage.append({"total_tokens": 10, "api_calls": 1})
            return []

        return turn

    monkeypatch.setattr(hermes_tau2_host, "build_hermes_tau2_agent", fake_build)
    monkeypatch.setattr(hermes_tau2_host, "hermes_agent_turn", fake_turn)
    return seen


def _host(**kwargs):
    return build_hermes_host(base_url="http://x", api_key="k", model="m", **kwargs)


def test_the_baseline_gets_an_isolated_home_too(tmp_path: Path, built) -> None:
    """Without it the baseline writes into the developer's real ``~/.hermes`` and -- worse
    -- reads whatever memory is already there, so the two arms would differ by more than
    the method."""

    _host()(object(), method=no_memory_arm(), state_dir=tmp_path, case_id="case.1")
    assert built["hermes_home"] == str(tmp_path / "hermes_home")
    assert built["kwargs"]["toolsets"] == (hermes_tau2_host.DEFAULT_TOOLSET,)


def test_a_methods_toolsets_are_added_after_the_benchmarks(tmp_path: Path, built) -> None:
    """The domain toolset is never optional: an agent that cannot call the benchmark's
    tools is not running the task."""

    method = MethodContribution(method_id="memq", toolsets=("memory", "skills"))
    _host()(object(), method=method, state_dir=tmp_path, case_id="case.1")
    assert built["kwargs"]["toolsets"] == (hermes_tau2_host.DEFAULT_TOOLSET, "memory", "skills")


def test_the_host_environment_is_restored_after_construction(tmp_path: Path, built, monkeypatch) -> None:
    """A leftover export would leak one arm's memory home into the next arm."""

    monkeypatch.setenv("HERMES_HOME", "/before")
    method = MethodContribution(method_id="m", environment={"HERMES_EXTRA": "1"})
    _host()(object(), method=method, state_dir=tmp_path, case_id="case.1")
    assert built["hermes_home"] == str(tmp_path / "hermes_home")
    assert os.environ["HERMES_HOME"] == "/before"
    assert "HERMES_EXTRA" not in os.environ


def test_a_variable_that_was_unset_is_unset_again(tmp_path: Path, built, monkeypatch) -> None:
    monkeypatch.delenv("HERMES_HOME", raising=False)
    _host()(object(), method=no_memory_arm(), state_dir=tmp_path, case_id="case.1")
    assert "HERMES_HOME" not in os.environ


def test_a_method_can_override_the_home(tmp_path: Path, built) -> None:
    method = MethodContribution(
        method_id="m", environment={"HERMES_HOME": str(tmp_path / "special")}
    )
    _host()(object(), method=method, state_dir=tmp_path, case_id="case.1")
    assert built["hermes_home"] == str(tmp_path / "special")


def test_the_turn_wrapper_is_applied_by_the_host(tmp_path: Path, built) -> None:
    """Applied here because the host is the only side that knows the turn's shape."""

    calls: list[str] = []

    def wrap(turn, case_id):
        calls.append(f"case={case_id}")

        def wrapped(user_message, history):
            calls.append(user_message)
            return turn(user_message, history)

        return wrapped

    method = MethodContribution(method_id="m", wrap_turn=wrap)
    host_turn = _host()(object(), method=method, state_dir=tmp_path, case_id="case.1")
    host_turn.turn("hello", ())
    assert calls == ["case=case.1", "hello"]


def test_the_execution_log_is_the_one_the_benchmark_will_read(tmp_path: Path, built) -> None:
    """It is how the trajectory gets rebuilt, so it must be the live list the tools fill."""

    method = MethodContribution(method_id="m")
    first = _host()(object(), method=method, state_dir=tmp_path, case_id="case.1")
    second = _host()(object(), method=method, state_dir=tmp_path, case_id="case.2")
    assert first.executed is not None and second.executed is not None
    assert first.executed is not second.executed  # one log per episode, never shared


def test_user_credentials_never_move_the_agent(tmp_path: Path, built) -> None:
    """litellm reads the environment for the customer simulator and tau2's judge; the agent
    is given its own, so exporting one must not overwrite the other."""

    _host(user_base_url="http://user", user_api_key="user-key")(
        object(), method=no_memory_arm(), state_dir=tmp_path, case_id="case.1"
    )
    assert built["kwargs"]["base_url"] == "http://x"
    assert built["kwargs"]["api_key"] == "k"
    assert os.environ["OPENAI_BASE_URL"] == "http://user"


def test_memory_contribution_is_only_the_tools() -> None:
    """The home is the host's business; adding a method must not mean editing a host."""

    contribution = memory_contribution()
    assert contribution.toolsets == ("memory", "skills", "session_search")
    assert contribution.environment == {}
    assert memory_contribution(toolsets=("memory",)).toolsets == ("memory",)


def test_the_host_hands_back_a_usage_sink_it_fills_each_turn(tmp_path: Path, built) -> None:
    """A campaign that cannot cost an episode cannot plan one; the host reports what the
    model spent rather than discarding it."""

    host_turn = _host()(object(), method=no_memory_arm(), state_dir=tmp_path, case_id="case.1")
    assert host_turn.usage == []
    host_turn.turn("hello", ())
    host_turn.turn("again", ())
    assert [entry["total_tokens"] for entry in host_turn.usage] == [10, 10]
