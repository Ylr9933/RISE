"""Two mock tasks that no agent can pass, shown without a model in the loop.

Both were found the same way: every model we ran failed them, tau2's own orchestrator and
LLMAgent failed them too, and the same reward came back regardless of what the agent did.
A task every arm fails at a constant value is not a measurement, so each is proven here
rather than assumed to be hard.

**`update_task_with_user_tools`** -- the customer simulator is instructed to check and
dismiss its notification, and `dismiss_notification` is a mutating *user-side* tool.  The
gold environment replays only the agent's actions, so the customer's own action changes a
database the gold replay never touches and the user-DB hashes can never agree.

**`update_task_with_initialization_data`** -- tau2's COMMUNICATE check is a literal
substring test against the agent's messages, and this task's ``communicate_info`` holds two
full sentences describing desired behaviour rather than phrases to say ("The agent
acknowledged the previous context").  No agent can emit them by accident, and the task's
reward basis includes COMMUNICATE, so it is unwinnable for the same reason a riddle with
the answer written into the question is.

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
from rsimem.benchmarks.tau2.episode import run_episode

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


# -- the second defect: a literal-substring check against prose ------------------------
from tau2.data_model.message import AssistantMessage as _Assistant
from tau2.evaluator.evaluator_communicate import CommunicateEvaluator

task = tau2_registry.get_tasks_loader("mock")(None)[5]
required = list(task.evaluation_criteria.communicate_info or [])
print(f"\ncommunicate_info the check demands   = {required}")

def met_for(text: str) -> bool:
    checks = CommunicateEvaluator.evaluate_communicate_info(
        [_Assistant(role="assistant", content=text)], required
    )
    return all(check.met for check in checks)

print(f"an assistant message saying it       -> met={met_for(' '.join(required))}")
print(f"the same words reworded              -> met={met_for('Understood, and the task is now marked completed.')}")
