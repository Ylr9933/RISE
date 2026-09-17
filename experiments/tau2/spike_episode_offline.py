"""The whole pipeline with no model in it: our loop, real tau2 scoring, mock task 0.

``spike_native_reference`` shows what tau2's own orchestrator scores on this task
(``USER_STOP``, reward 1.0, DB match).  This runs the *same task* through our loop with a
scripted agent turn instead of hermes, which isolates everything except the model: the
message conversion, the tool port's execution log, the environment replay inside
``EnvironmentEvaluator``, and the reward.

That replay is the point.  ``EnvironmentEvaluator`` ignores the live database and rebuilds
one from the recorded trajectory, comparing its hash against a gold replay; a trajectory
whose tool calls or results are even slightly off does not score lower, it raises.  So a
clean reward here means our recording is faithful, and any later difference is the model's.

    TAU2_ROOT=benchmarks/tau2-bench \
    .scratch/w10/.venv/bin/python experiments/tau2/spike_episode_offline.py
"""

from __future__ import annotations

import sys

sys.path.insert(0, "src")

from rsimem.hosts.hermes.hermes_tau2_loop import run_episode  # noqa: E402
from rsimem.hosts.hermes.hermes_tau2_toolset import forward_tool_call  # noqa: E402


class ScriptedUser:
    """The user side of mock task 0's scenario, without an LLM.

    tau2's real ``UserSimulator`` is an LLM that ends its final message with the stop
    token; this says the same thing in the same shape, so the loop's turn-taking is
    exercised while the episode stays deterministic.
    """

    def __init__(self, opening: str, closing: str) -> None:
        self._replies = [opening, closing]

    def get_init_state(self, message_history=()):
        return {"replies": list(self._replies)}

    def generate_next_message(self, message, state):
        from tau2.data_model.message import UserMessage

        text = state["replies"].pop(0)
        return UserMessage(role="user", content=text), state

    def is_stop(self, message) -> bool:
        return "###STOP###" in (message.content or "")

    def stop(self, message=None, state=None) -> None:
        pass


def scripted_agent_turn(environment, executed):
    """One agent turn: create the task, then report back, exactly as task 0 requires."""

    def turn(user_message, history):
        forward_tool_call(
            environment,
            "create_task",
            {"user_id": "user_1", "title": "Important Meeting"},
            executed=executed,
        )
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
            {"role": "tool", "tool_call_id": "call_1", "content": "(see the execution log)"},
            {"role": "assistant", "content": "I have created the task 'Important Meeting'."},
        ]

    return turn


def main() -> int:
    from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
    from tau2.registry import registry as tau2_registry

    tasks = tau2_registry.get_tasks_loader("mock")(None)
    task = tasks[0]
    environment = tau2_registry.get_env_constructor("mock")()
    executed: list = []

    result = run_episode(
        domain="mock",
        task=task,
        environment=environment,
        user_simulator=ScriptedUser(
            "Hi, I need to create a task for an upcoming meeting please.",
            "That's exactly what I needed. Thank you! ###STOP###",
        ),
        agent_turn=scripted_agent_turn(environment, executed),
        executed=executed,
        max_steps=50,
    )

    print(f"task                = {task.id}")
    print(f"termination_reason  = {result.termination_reason.value}")
    print(f"steps / errors      = {result.step_count} / {result.num_errors}")
    print(f"harness_error       = {result.harness_error}")
    print(f"tool executions     = {[(c.tool_call.name, dict(c.tool_call.arguments)) for c in executed]}")
    print(f"messages            = {len(result.messages)}")
    for index, message in enumerate(result.messages):
        text = (getattr(message, "content", None) or "")[:60].replace("\n", " ")
        calls = [c.name for c in (getattr(message, "tool_calls", None) or [])]
        print(f"  [{index}] {type(message).__name__:16} {message.role:9} calls={calls} {text!r}")

    simulation = result.to_simulation_run(simulation_id="spike-offline")
    reward_info = evaluate_simulation(
        simulation=simulation,
        task=task,
        evaluation_type=EvaluationType.ALL,
        solo_mode=False,
        domain="mock",
    )
    print(f"reward              = {reward_info.reward}")
    print(f"reward_basis        = {reward_info.reward_basis}")
    db = reward_info.db_check
    print(f"db_check.db_match   = {db.db_match if db else None}")

    assert result.termination_reason.value == "user_stop", result.termination_reason
    assert result.harness_error is None, result.harness_error
    assert db is not None and db.db_match, "the recorded trajectory did not replay to the gold database"
    assert reward_info.reward == 1.0, reward_info
    print("RESULT: our loop reproduces the native reference (USER_STOP, reward 1.0, DB match)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
