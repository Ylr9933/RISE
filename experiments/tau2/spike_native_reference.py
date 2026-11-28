"""One mock task through tau2's own orchestrator: the reference our loop must match.

Our loop drives hermes and scores with tau2; this runs tau2's *own* orchestrator on the
same task, so the alignment test has a target.  It also proves the serving endpoint
works through tau2's stack (litellm) before anything of ours is blamed for a failure.

    TAU2_ROOT=benchmarks/tau2-bench \
    OPENAI_API_KEY=... OPENAI_BASE_URL=... \
    .scratch/w10/.venv/bin/python experiments/tau2/spike_native_reference.py [task-index]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, "src")

AGENT_LLM = os.environ.get("TAU2_AGENT_LLM", "openai/gpt-5.6-terra")
USER_LLM = os.environ.get("TAU2_USER_LLM", "openai/gpt-5.6-terra")
LLM_ARGS = {
    "temperature": 0.0,
    "timeout": 360,
    "num_retries": 2,
    "extra_body": {"reasoning_effort": os.environ.get("TAU2_REASONING", "low")},
}


def main(task_index: int = 0) -> int:
    from tau2.orchestrator.orchestrator import Orchestrator
    from tau2.registry import registry as tau2_registry
    from tau2.runner.simulation import run_simulation
    from tau2.user.user_simulator import UserSimulator

    tasks = tau2_registry.get_tasks_loader("mock")(None)
    task = tasks[task_index]
    environment = tau2_registry.get_env_constructor("mock")()
    agent = tau2_registry.get_agent_factory("llm_agent")(
        tools=environment.get_tools(),
        domain_policy=environment.get_policy(),
        llm=AGENT_LLM,
        llm_args=dict(LLM_ARGS),
    )
    user = UserSimulator(
        llm=USER_LLM, instructions=task.user_scenario, tools=environment.get_user_tools()
    )
    orchestrator = Orchestrator(
        domain="mock", agent=agent, user=user, environment=environment, task=task,
        max_steps=200,
    )
    print(f"task {task.id}: agent={AGENT_LLM} user={USER_LLM}")
    simulation = run_simulation(orchestrator)

    print(f"termination_reason = {simulation.termination_reason}")
    reward = simulation.reward_info.reward if simulation.reward_info else None
    print(f"reward             = {reward}")
    if simulation.reward_info is not None:
        db = simulation.reward_info.db_check
        print(f"db_check.db_match  = {db.db_match if db else None}")
    messages = simulation.messages or []
    print(f"messages           = {len(messages)}")
    for index, message in enumerate(messages):
        text = (getattr(message, "content", None) or "")[:60].replace("\n", " ")
        calls = [c.name for c in (getattr(message, "tool_calls", None) or [])]
        print(f"  [{index}] {type(message).__name__:18} {message.role:9} calls={calls} {text!r}")
    print(f"simulation fields  = {sorted(simulation.model_dump().keys())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 0))
