"""One mock task, end to end: hermes as the agent, tau2's user simulator and scoring.

This is the full Option-B run: hermes drives the agent side and executes tau2's domain
tools, tau2's ``UserSimulator`` plays the customer, ``benchmarks.tau2.episode`` owns the
turn-taking, and ``evaluate_simulation`` scores the recorded trajectory against the gold
one.  ``spike_episode_offline`` already pins the recording and the scoring with a scripted
agent, so anything that goes wrong here is either hermes or the model.

The same task through tau2's own orchestrator, for comparison:

    TAU2_ROOT=benchmarks/tau2-bench \
    OPENAI_API_KEY=... OPENAI_BASE_URL=... \
    .scratch/w10/.venv/bin/python experiments/tau2/spike_hermes_episode.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, "src")

from rsimem.hosts.hermes.hermes_tau2_agent import build_hermes_tau2_agent, hermes_agent_turn  # noqa: E402
from rsimem.benchmarks.tau2.episode import run_episode  # noqa: E402

AGENT_LLM = os.environ.get("TAU2_AGENT_LLM", "gpt-5.6-terra")
USER_LLM = os.environ.get("TAU2_USER_LLM", "openai/gpt-5.6-terra")
LLM_ARGS = {
    "temperature": 0.0,
    "timeout": 360,
    "num_retries": 2,
    "extra_body": {"reasoning_effort": os.environ.get("TAU2_REASONING", "low")},
}


def main(task_index: int = 0, domain: str = "mock") -> int:
    from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
    from tau2.registry import registry as tau2_registry
    from tau2.user.user_simulator import UserSimulator

    tasks = tau2_registry.get_tasks_loader(domain)(None)
    task = tasks[task_index]
    environment = tau2_registry.get_env_constructor(domain)()
    executed: list = []

    agent = build_hermes_tau2_agent(
        environment=environment,
        executed=executed,
        base_url=os.environ.get("OPENAI_BASE_URL"),
        api_key=os.environ.get("OPENAI_API_KEY"),
        model=AGENT_LLM,
        max_iterations=int(os.environ.get("TAU2_HERMES_MAX_ITERATIONS", "20")),
        reasoning_config={"effort": os.environ.get("TAU2_REASONING", "low")},
    )
    user = UserSimulator(
        llm=USER_LLM, instructions=task.user_scenario, tools=environment.get_user_tools()
    )

    print(f"domain/task      = {domain}/{task.id}")
    print(f"agent            = hermes ({AGENT_LLM}) via {os.environ.get('OPENAI_BASE_URL')}")
    print(f"user             = tau2 UserSimulator ({USER_LLM})")

    result = run_episode(
        domain=domain,
        task=task,
        environment=environment,
        user_simulator=user,
        agent_turn=hermes_agent_turn(agent),
        executed=executed,
        max_steps=int(os.environ.get("TAU2_MAX_STEPS", "60")),
    )

    print(f"termination      = {result.termination_reason.value}")
    print(f"steps / errors   = {result.step_count} / {result.num_errors}")
    print(f"harness_error    = {result.harness_error}")
    print(f"tool executions  = {[(c.tool_call.name, dict(c.tool_call.arguments)) for c in executed]}")
    for index, message in enumerate(result.messages):
        text = (getattr(message, "content", None) or "")[:70].replace("\n", " ")
        calls = [c.name for c in (getattr(message, "tool_calls", None) or [])]
        print(f"  [{index}] {type(message).__name__:16} {message.role:9} calls={calls} {text!r}")

    reward_info = evaluate_simulation(
        simulation=result.to_simulation_run(simulation_id="spike-hermes"),
        task=task,
        evaluation_type=EvaluationType.ALL,
        solo_mode=False,
        domain=domain,
    )
    db = reward_info.db_check
    print(f"reward           = {reward_info.reward}")
    print(f"reward_basis     = {reward_info.reward_basis}")
    print(f"db_check.db_match= {db.db_match if db else None}")
    if result.harness_error is None:
        print(
            "RESULT: hermes drove a tau2 episode end to end; "
            f"termination={result.termination_reason.value} reward={reward_info.reward}"
        )
    else:
        print("RESULT: the harness failed; the reward above is not an agent measurement")
    return 0


if __name__ == "__main__":
    index = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    dom = sys.argv[2] if len(sys.argv) > 2 else "mock"
    raise SystemExit(main(index, dom))
