"""SUPERSEDED by ``arm_run.py`` -- kept because the mock pilots ran through it.

This was the first driver: one arm, one split, one JSONL, with the run loop inline.  The run
loop now lives in ``src/rsimem/campaign/tau2_arm.py`` and is driven by ``arm_run.py``, which
adds the frozen held-out phase, provenance, resume, the ledger and usage accounting.  Use
that; this file is a record of how the mock arms in ``.scratch/pilots/mock_*`` were produced.

Run one arm over several tau2 tasks and record one content-free line per episode.

A spike proves the loop works once; this is what a campaign needs.  It exists to answer
the questions that decide whether a comparison is worth running at all: what an episode
costs in wall-clock and model calls, how often the *harness* fails rather than the agent
(a provider error, a turn that could not be recorded), and how much the score moves
between tasks -- the detection band below which a difference means nothing.

Duck-typed users are not used here: the real ``UserSimulator`` and the real
``evaluate_simulation`` are, so the numbers are the benchmark's.

    TAU2_ROOT=benchmarks/tau2-bench \
    OPENAI_API_KEY=... OPENAI_BASE_URL=... \
    .scratch/w10/.venv/bin/python experiments/tau2/pilot_arm.py \
        --domain mock --tasks 0-9 --out .scratch/pilots/mock_off.jsonl --arm off

The agent and the customer simulator have independent endpoints, so a study that varies
the agent model keeps the simulator fixed -- and can run the two on different providers:

    TAU2_AGENT_LLM=deepseek-flash     TAU2_AGENT_BASE_URL=https://api.deepseek.com \
    TAU2_AGENT_API_KEY=... \
    TAU2_USER_LLM=openai/gpt-5.6-terra TAU2_USER_BASE_URL=https://kuaipao.ai/v1 \
    TAU2_USER_API_KEY=... \
    ... pilot_arm.py --domain mock --tasks 0-9 --out ... --arm off

``OPENAI_API_KEY``/``OPENAI_BASE_URL`` are still read as the fallback for both sides.

Each record holds only what a score is made of -- no task prose, no message text, no tool
arguments -- so a results file can be shared without carrying the benchmark's content.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, "src")

from rsimem.hosts.hermes.hermes_tau2_agent import (  # noqa: E402
    build_hermes_tau2_agent,
    hermes_agent_turn,
)
from rsimem.benchmarks.tau2.episode import run_episode  # noqa: E402

AGENT_LLM = os.environ.get("TAU2_AGENT_LLM", "gpt-5.6-terra")
USER_LLM = os.environ.get("TAU2_USER_LLM", "openai/gpt-5.6-terra")

#: The two sides may sit on different providers -- a study that varies the agent model
#: keeps the customer simulator fixed, and pinning both to one endpoint would make that
#: impossible to express (or worse, silently run the user on the same model as the agent
#: and call the result a comparison).  Both fall back to ``OPENAI_*``.
AGENT_BASE_URL = os.environ.get("TAU2_AGENT_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
AGENT_API_KEY = os.environ.get("TAU2_AGENT_API_KEY") or os.environ.get("OPENAI_API_KEY")
USER_BASE_URL = os.environ.get("TAU2_USER_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
USER_API_KEY = os.environ.get("TAU2_USER_API_KEY") or os.environ.get("OPENAI_API_KEY")

#: Reasoning effort is part of the measurement, not a detail: tau2's own runs
#: (``spike_native_reference``) pin it, so a hermes arm measured at a different effort
#: would differ for a reason the experiment never varied.  Kept in one place and printed
#: by the summary so a results file always says which setting produced it.
REASONING_EFFORT = os.environ.get("TAU2_REASONING", "low")
REASONING_CONFIG = {"effort": REASONING_EFFORT}

#: The model tau2 uses to judge NL assertions, read from tau2 itself rather than assumed.
#: It is *not* a parameter of ``evaluate_simulation``: the evaluator imports the constant
#: and reaches the provider through litellm, so it inherits ``OPENAI_BASE_URL`` -- which is
#: why the judge and the customer simulator have to share an endpoint that serves it, and
#: why the choice is recorded on every row.  A reward whose judge is unknown is not a
#: measurement.
try:
    from tau2.config import DEFAULT_LLM_NL_ASSERTIONS as TAU2_JUDGE_MODEL  # type: ignore
except Exception:  # tau2 is only installed in its own venv
    TAU2_JUDGE_MODEL = "unavailable"

#: Opt-in replacement for that judge.  ``None`` keeps tau2's own choice, which is what a
#: score comparable to published tau2 numbers requires -- and which our endpoints cannot
#: serve (``gpt-4.1-2025-04-14`` returns ``model_not_found``), so retail and airline runs
#: cannot be scored at all without either a provider that serves it or this override.
#: Setting it changes what the reward *means*, so it is loud, explicit and recorded on
#: every row rather than a quiet default.
JUDGE_LLM = os.environ.get("TAU2_JUDGE_LLM") or None
JUDGE_MODEL = JUDGE_LLM or TAU2_JUDGE_MODEL


def apply_judge_override() -> None:
    """Point tau2's NL-assertion judge at another model, and say so.

    The evaluator imports the constant at module import time, so both bindings have to be
    replaced; there is no supported parameter (checked: nothing outside ``config.py`` and
    the evaluator reads it, and the evaluator takes no model argument).
    """

    if JUDGE_LLM is None:
        return
    import tau2.config as tau2_config
    import tau2.evaluator.evaluator_nl_assertions as nl_assertions

    tau2_config.DEFAULT_LLM_NL_ASSERTIONS = JUDGE_LLM
    nl_assertions.DEFAULT_LLM_NL_ASSERTIONS = JUDGE_LLM
    print(
        "\n*** judge override: NL assertions are being scored by "
        f"{JUDGE_LLM!r} instead of tau2's {TAU2_JUDGE_MODEL!r}.\n"
        "*** Rewards stay comparable between the arms of this run and are NOT comparable\n"
        "*** to published tau2 numbers, which use tau2's own judge.\n",
        flush=True,
    )


@dataclass(frozen=True, slots=True)
class EpisodeRecord:
    """One episode, content-free."""

    arm: str
    domain: str
    #: Which model and effort produced this row.  Recorded per line rather than only in the
    #: summary: a two-model study concatenates arms, and a number whose model is not on the
    #: same line as the number is a number nobody can attribute later.
    agent_model: str
    agent_endpoint: str
    user_model: str
    user_endpoint: str
    reasoning_effort: str
    task_id: str
    termination: str
    reward: float | None
    db_match: bool | None
    communicate: float | None
    #: The episode itself failed: a provider error, an exhausted budget, a turn that could
    #: not be recorded.  There is no number to report.
    harness_error: str | None
    #: The episode *ran* and this is why it could not be scored.  Kept apart from
    #: ``harness_error`` because the work was done and can be scored later: retail's reward
    #: includes an LLM-judged NL assertion, and a judge outage after a completed episode
    #: must not read as an agent that failed.
    score_error: str | None
    #: The NL-assertion judge and the endpoint it would reach.  Recorded because retail's
    #: reward depends on it and it is not a parameter of ``evaluate_simulation``: the
    #: evaluator imports the model name and litellm reads the endpoint from the
    #: environment.  ``unused`` when the domain's reward basis has no NL_ASSERTION --
    #: mock and airline do not go through a judge at all.
    judge_model: str
    judge_endpoint: str
    step_count: int
    num_errors: int
    tool_calls: int
    messages: int
    wall_seconds: float


def parse_tasks(spec: str, total: int) -> list[int]:
    """``"0-9"``, ``"3"`` or ``"0,2,4"`` -- explicit, so a partial run is reproducible."""

    if "-" in spec:
        start, end = spec.split("-", 1)
        indices = list(range(int(start), int(end) + 1))
    else:
        indices = [int(part) for part in spec.split(",") if part.strip()]
    for index in indices:
        if not 0 <= index < total:
            raise SystemExit(f"task index {index} is outside 0..{total - 1}")
    return indices


def _error_fingerprint(message: str) -> str:
    """An error's identity without its volatile parts (request ids, ports, timings)."""

    # Keep only letters, so request ids, ports, timings and digests all disappear -- a
    # guard that has to be right about which parts vary is a guard that stops working the
    # next time a provider changes its message format.
    collapsed = re.sub(r"[^a-z: ]+", " ", message.lower())
    return re.sub(r"\s+", " ", collapsed)[:160]


def _user_tools(environment, task):
    """The customer's tools, or ``None`` when the domain has none.

    ``Environment.get_user_tools`` *raises* for a domain without a customer toolkit --
    retail and airline both do -- so a driver that assumes mock's shape fails every episode
    with "User tools not available" before the model is ever called.  tau2's own builder
    wraps the same call; the task may also name a subset.
    """

    try:
        return environment.get_user_tools(include=task.user_tools) or None
    except Exception:
        return None


def run_one(domain: str, task_index: int, arm: str, *, max_steps: int, max_iterations: int):
    from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
    from tau2.registry import registry as tau2_registry
    from tau2.user.user_simulator import UserSimulator

    tasks = tau2_registry.get_tasks_loader(domain)(None)
    task = tasks[task_index]
    environment = tau2_registry.get_env_constructor(domain)()
    executed: list = []

    # A fresh agent per episode: the no-memory arm's whole point is that nothing carries
    # over, and the tool handlers are bound to this episode's environment.
    agent = build_hermes_tau2_agent(
        environment=environment,
        executed=executed,
        base_url=AGENT_BASE_URL,
        api_key=AGENT_API_KEY,
        model=AGENT_LLM,
        max_iterations=max_iterations,
        reasoning_config=dict(REASONING_CONFIG),
    )
    # tau2's simulator reaches the provider through litellm, and litellm reads its
    # credentials from the environment: passing ``api_key`` through ``llm_args`` is not
    # honoured on this path and the request fails with "Missing credentials" after the
    # retries (measured, not assumed).  Exporting is therefore the working form -- and it
    # is also what keeps the agent's endpoint independent, since hermes is given its
    # credentials explicitly and never looks at the environment.
    os.environ["OPENAI_BASE_URL"] = USER_BASE_URL or os.environ.get("OPENAI_BASE_URL", "")
    os.environ["OPENAI_API_KEY"] = USER_API_KEY or os.environ.get("OPENAI_API_KEY", "")
    user = UserSimulator(
        llm=USER_LLM,
        instructions=task.user_scenario,
        tools=_user_tools(environment, task),
        llm_args={"temperature": 0.0},
    )

    started = time.perf_counter()
    result = run_episode(
        domain=domain,
        task=task,
        environment=environment,
        user_simulator=user,
        agent_turn=hermes_agent_turn(agent),
        executed=executed,
        max_steps=max_steps,
    )
    wall = time.perf_counter() - started

    # Scoring is separated from the episode on purpose.  It is the step that can fail for
    # reasons the episode had nothing to do with -- retail and airline rewards include an
    # LLM-judged NL assertion -- and an episode that already ran must survive that: three
    # of ten retail episodes were lost to a judge outage *after* completing, which is
    # precisely the sample a study cannot afford to drop.  The trajectory is kept and
    # scoring is retried; if it still fails the episode is reported with its own reason.
    reward_info = None
    score_error = None
    for attempt in range(3):
        try:
            reward_info = evaluate_simulation(
                simulation=result.to_simulation_run(simulation_id=f"pilot-{arm}-{task.id}"),
                task=task,
                evaluation_type=EvaluationType.ALL,
                solo_mode=False,
                domain=domain,
            )
            score_error = None
            break
        except Exception as error:
            score_error = f"{type(error).__name__}: {error}"
            time.sleep(2 * (attempt + 1))

    db = getattr(reward_info, "db_check", None) if reward_info is not None else None
    communicate = None
    if reward_info is not None and reward_info.reward_breakdown:
        for key, value in reward_info.reward_breakdown.items():
            if getattr(key, "value", key) == "COMMUNICATE":
                communicate = value
    return EpisodeRecord(
        arm=arm,
        domain=domain,
        agent_model=AGENT_LLM,
        agent_endpoint=AGENT_BASE_URL or "default",
        user_model=USER_LLM,
        user_endpoint=USER_BASE_URL or "default",
        reasoning_effort=REASONING_EFFORT,
        task_id=str(task.id),
        termination=result.termination_reason.value,
        reward=reward_info.reward if reward_info is not None else None,
        db_match=db.db_match if db else None,
        communicate=communicate,
        harness_error=result.harness_error,
        score_error=score_error,
        judge_model=JUDGE_MODEL,
        judge_endpoint=USER_BASE_URL or "default",
        step_count=result.step_count,
        num_errors=result.num_errors,
        tool_calls=len(executed),
        messages=len(result.messages),
        wall_seconds=round(wall, 1),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", default="mock")
    parser.add_argument("--arm", default="off", help="label only; the arm is wired by the caller")
    parser.add_argument("--tasks", default="0-9")
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-steps", type=int, default=60)
    parser.add_argument("--max-iterations", type=int, default=20)
    args = parser.parse_args()

    from tau2.registry import registry as tau2_registry

    apply_judge_override()
    total = len(tau2_registry.get_tasks_loader(args.domain)(None))
    indices = parse_tasks(args.tasks, total)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    scored: list[EpisodeRecord] = []
    repeated: dict[str, int] = {}
    with out.open("w", encoding="utf-8") as handle:
        for index in indices:
            try:
                record = run_one(
                    args.domain,
                    index,
                    args.arm,
                    max_steps=args.max_steps,
                    max_iterations=args.max_iterations,
                )
            except Exception as error:  # the episode died outside the loop's own guards
                record = EpisodeRecord(
                    arm=args.arm,
                    domain=args.domain,
                    agent_model=AGENT_LLM,
                    agent_endpoint=AGENT_BASE_URL or "default",
                    user_model=USER_LLM,
                    user_endpoint=USER_BASE_URL or "default",
                    reasoning_effort=REASONING_EFFORT,
                    task_id=f"index-{index}",
                    termination="harness_crash",
                    reward=None,
                    db_match=None,
                    communicate=None,
                    harness_error=f"{type(error).__name__}: {error}",
                    score_error=None,
                    judge_model=JUDGE_MODEL,
                    judge_endpoint=USER_BASE_URL or "default",
                    step_count=0,
                    num_errors=0,
                    tool_calls=0,
                    messages=0,
                    wall_seconds=0.0,
                )
            handle.write(json.dumps(asdict(record), ensure_ascii=True) + "\n")
            handle.flush()
            scored.append(record)
            if record.harness_error:
                # A failure that repeats before the model is ever called is a
                # misconfiguration or a dead provider, not bad luck: ten copies of it cost
                # ten slots and say the same thing.  Compared by fingerprint, because the
                # raw text carries a request id that changes every time -- matching it
                # literally is how an earlier version of this guard never fired.
                key = _error_fingerprint(record.harness_error)
                repeated[key] = repeated.get(key, 0) + 1
                if repeated[key] >= 3 and record.tool_calls == 0:
                    print(
                        f"\nstopping: the same error occurred {repeated[key]} times before any "
                        f"tool call --\n  {record.harness_error}",
                        flush=True,
                    )
                    break
            flag = "HARNESS" if record.harness_error else "ok"
            print(
                f"[{index:>3}] {record.task_id:<24} {record.termination:<14} "
                f"reward={record.reward} db={record.db_match} "
                f"{record.wall_seconds:>6.1f}s tools={record.tool_calls} {flag}",
                flush=True,
            )

    rewards = [r.reward for r in scored if r.harness_error is None and r.reward is not None]
    harness = [r for r in scored if r.harness_error is not None]
    unscored = [r for r in scored if r.harness_error is None and r.reward is None]
    print(
        f"\nagent={AGENT_LLM} @ {AGENT_BASE_URL}  reasoning_effort={REASONING_EFFORT}\n"
        f"user ={USER_LLM} @ {USER_BASE_URL}"
    )
    print(
        f"arm={args.arm} episodes={len(scored)} scored={len(rewards)} "
        f"harness_failures={len(harness)} unscored={len(unscored)} "
        f"judge={JUDGE_MODEL}{' (OVERRIDDEN)' if JUDGE_LLM else ''} "
        f"mean_reward={sum(rewards) / len(rewards) if rewards else float('nan'):.3f} "
        f"total_wall={sum(r.wall_seconds for r in scored) / 60:.1f}min"
    )
    if rewards:
        print(f"reward spread        = {min(rewards)} .. {max(rewards)}")
    terminations: dict[str, int] = {}
    for record in scored:
        terminations[record.termination] = terminations.get(record.termination, 0) + 1
    print(f"terminations         = {terminations}")
    print(f"records              = {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
