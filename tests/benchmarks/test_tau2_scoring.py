"""The tau2 scoring path, under pytest instead of only under a hand-run spike.

``run_episode`` and ``evaluate_simulation`` are the two functions that decide a tau2
number, and before this file nothing in the suite called either: the verification lived in
``experiments/tau2/spike_*.py``, which are outside ``testpaths``, and the one test that
reads a real tau2 artifact skips when the artifact is absent.  So the integration could
have broken without a single red test -- which is what "it is wired in" is supposed to
mean it cannot do.

Deliberately deterministic: the agent turn is scripted and the user is a fixed script, so
this exercises the *scoring* path rather than a model.  ``evaluate_simulation`` rebuilds
the environment from the recorded trajectory and compares its hash against a gold replay,
so a clean reward here is a statement about our recording being faithful, and a wrong one
raises rather than scoring low.

Skipped where tau2 is not installed.  It lives in the tau2 venv
(``.scratch/w10/.venv``, ``pip install -e benchmarks/tau2-bench``); to run it there:

    TAU2_ROOT=$PWD/benchmarks/tau2-bench PYTHONPATH=src \
    .scratch/w10/.venv/bin/python -m pytest tests/benchmarks/test_tau2_scoring.py
"""

from __future__ import annotations

import pytest

# The *leaf* module, not the top-level name: ``experiments/tau2`` is an implicit namespace
# package, so a bare ``import tau2`` can succeed while resolving to our own experiment
# directory -- and then the skip would not fire and the file would fail instead.
pytest.importorskip("tau2.evaluator.evaluator", reason="tau2-Bench is installed in its own venv")

from rsimem.hosts.hermes.hermes_tau2_loop import run_episode  # noqa: E402
from rsimem.hosts.hermes.hermes_tau2_toolset import forward_tool_call  # noqa: E402

#: What mock task 0 asks for; the same action the native reference run performs.
GOLD_CALL = {"user_id": "user_1", "title": "Important Meeting"}


class ScriptedUser:
    def __init__(self, replies: list[str]) -> None:
        self._replies = replies

    def get_init_state(self, message_history=()):
        return {"replies": list(self._replies)}

    def generate_next_message(self, message, state):
        from tau2.data_model.message import UserMessage

        return UserMessage(role="user", content=state["replies"].pop(0)), state

    def is_stop(self, message) -> bool:
        return "###STOP###" in (message.content or "")

    def stop(self, message=None, state=None) -> None:
        pass


def _mock_task(index: int = 0):
    from tau2.registry import registry as tau2_registry

    environment = tau2_registry.get_env_constructor("mock")()
    return tau2_registry.get_tasks_loader("mock")(None)[index], environment


def _scripted_turn(environment, executed, *, fail: bool = False):
    def turn(user_message, history):
        if fail:
            raise RuntimeError("HTTP 429 from the provider")
        forward_tool_call(environment, "create_task", GOLD_CALL, executed=executed)
        return [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "function": {
                            "name": "create_task",
                            "arguments": '{"user_id": "user_1", "title": "Important Meeting"}',
                        },
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "ignored: the log decides"},
            {"role": "assistant", "content": "I have created the task 'Important Meeting'."},
        ]

    return turn


def _episode(*, fail: bool = False):
    from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation

    task, environment = _mock_task()
    executed: list = []
    result = run_episode(
        domain="mock",
        task=task,
        environment=environment,
        user_simulator=ScriptedUser(
            [
                "I need to create a task for an upcoming meeting please.",
                "That's exactly what I needed. Thank you! ###STOP###",
            ]
        ),
        agent_turn=_scripted_turn(environment, executed, fail=fail),
        executed=executed,
        max_steps=50,
    )
    reward_info = evaluate_simulation(
        simulation=result.to_simulation_run(simulation_id="pytest-tau2-scoring"),
        task=task,
        evaluation_type=EvaluationType.ALL,
        solo_mode=False,
        domain="mock",
    )
    return result, reward_info


def test_a_faithful_episode_scores_one_and_matches_the_gold_database() -> None:
    result, reward_info = _episode()
    assert result.harness_error is None
    assert result.termination_reason.value == "user_stop"
    assert reward_info.db_check is not None and reward_info.db_check.db_match is True
    assert reward_info.reward == 1.0


def test_the_recorded_trajectory_is_the_shape_tau2_replays() -> None:
    """A tool call and its result must be adjacent, with matching ids.

    ``Environment.set_state`` walks the trajectory popping a tool message for every tool
    call and refuses the run when an id does not line up, so this is the precondition for
    the reward above meaning anything.
    """

    result, _ = _episode()
    roles = [message.role for message in result.messages]
    assert roles[0] == "assistant"  # tau2's canned greeting, not a model call
    assert "tool" in roles
    for index, message in enumerate(result.messages):
        calls = getattr(message, "tool_calls", None) or []
        for call in calls:
            following = result.messages[index + 1]
            assert following.role == "tool"
            assert following.id == call.id


def test_a_harness_failure_also_scores_zero_which_is_why_it_is_recorded_separately() -> None:
    """The reason ``harness_error`` exists: tau2 cannot tell the two apart in the reward.

    A provider error and an agent that gave up both reach ``evaluate_simulation`` as a run
    that did not stop properly, and both return 0.0.  Averaging the first into a condition
    would quietly lower it, so the episode carries the distinction the score cannot.
    """

    result, reward_info = _episode(fail=True)
    assert result.termination_reason.value == "agent_error"
    assert result.harness_error and "429" in result.harness_error
    assert reward_info.reward == 0.0
