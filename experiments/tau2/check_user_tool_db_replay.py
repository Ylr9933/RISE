"""Is mock's customer-side mutation reproducible by tau2's gold replay at all?

One mock task (`update_task_with_user_tools`) is failed by every model we have run, and by
tau2's own orchestrator with its own LLMAgent.  This shows why, with no model in the loop:
the task's reward basis includes DB, the gold environment replays only the *agent's*
actions, and the customer simulator is instructed to dismiss its notification -- a
*mutating user-side tool*.  So the customer's own action changes a database the gold replay
never touches, and the predicted and gold user databases can never agree.

    TAU2_ROOT=benchmarks/tau2-bench \
    .scratch/w10/.venv/bin/python experiments/tau2/check_user_tool_db_replay.py

Expected output (measured 2026-09-17):

    dismiss_notification in trajectory = False  reward=0.0  db_match=True
    dismiss_notification in trajectory = True   reward=0.0  db_match=False

The consequence for a campaign: a task every arm fails at a constant value is not a
measurement, it is a constant.  Leaving it in dilutes the mean and hides real differences;
it should be identified (all arms identical, every replicate) and excluded, with the reason
recorded rather than the task silently dropped.
"""
import sys
sys.path.insert(0, "src")
sys.path.insert(0, "benchmarks/past-bench/agents/hermes-agent")
import os
os.environ.setdefault("TAU2_ROOT", os.path.abspath("benchmarks/tau2-bench"))

from tau2.registry import registry as tau2_registry
from tau2.data_model.message import AssistantMessage, ToolCall, ToolMessage, UserMessage
from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
from rsimem.hosts.hermes.hermes_tau2_loop import run_episode

task = tau2_registry.get_tasks_loader("mock")(None)[8]


class ScriptedUser:
    def __init__(self, replies):
        self._replies = replies

    def get_init_state(self, message_history=()):
        return {"r": list(self._replies)}

    def generate_next_message(self, message, state):
        return state["r"].pop(0), state

    def is_stop(self, message):
        return "###STOP###" in (message.content or "")

    def stop(self, message=None, state=None):
        pass


def scripted_agent(environment, executed):
    def turn(user_message, history):
        from rsimem.hosts.hermes.hermes_tau2_toolset import forward_tool_call
        forward_tool_call(environment, "update_task_status",
                          {"task_id": "task_1", "status": "completed"}, executed=executed)
        return [
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_update",
                "function": {"name": "update_task_status",
                             "arguments": '{"task_id": "task_1", "status": "completed"}'}}]},
            {"role": "tool", "tool_call_id": "call_update", "content": "ignored"},
            {"role": "assistant", "content": "Marked task_1 as completed."},
        ]
    return turn


def build(with_dismiss: bool):
    environment = tau2_registry.get_env_constructor("mock")()
    executed = []
    user = ScriptedUser([
        UserMessage(role="user", tool_calls=[ToolCall(
            id="call_check", name="check_notifications", arguments={}, requestor="user")]),
        UserMessage(role="user", content="I have completed the 'Test task'. Please update its status."),
        UserMessage(role="user", content="###STOP###"),
    ])
    result = run_episode(domain="mock", task=task, environment=environment, user_simulator=user,
                         agent_turn=scripted_agent(environment, executed), executed=executed,
                         max_steps=20)
    messages = list(result.messages)
    if with_dismiss:
        # the customer dismissing their notification, executed for real
        call = ToolCall(id="call_dismiss", name="dismiss_notification",
                        arguments={"notification_id": "notif_1"}, requestor="user")
        response = environment.get_response(call)
        stop = messages.pop()  # keep ###STOP### last
        messages.append(UserMessage(role="user", tool_calls=[call]))
        messages.append(response)
        messages.append(stop)
    simulation = result.to_simulation_run()
    simulation.messages = messages
    return evaluate_simulation(simulation=simulation, task=task,
                               evaluation_type=EvaluationType.ALL, solo_mode=False, domain="mock")


for with_dismiss in (False, True):
    info = build(with_dismiss)
    db = info.db_check
    print(f"dismiss_notification in trajectory = {with_dismiss!s:5}  "
          f"reward={info.reward}  db_match={db.db_match if db else None}")
