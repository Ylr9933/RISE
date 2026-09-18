"""hermes x tau2 pair glue: turn a hermes ``AIAgent`` into one turn of the loop.

``benchmarks.tau2.episode`` takes an ``agent_turn`` callable and knows nothing about
hermes;
this binds the real thing.  It is deliberately thin, because almost all of the work is
already done on the other side of the seam: the tools hermes calls *are* tau2's
environment (``hermes_tau2_toolset``), so a turn here is one ``run_conversation`` call and
a slice of the transcript it returns.

Two details decide whether a run is comparable to tau2's own baseline.

The first is the system prompt.  ``build_hermes_tau2_agent`` formats tau2's own
``AGENT_INSTRUCTION`` with the environment's policy rather than restating it, so the arm
differences a campaign measures are the memory system's, not a paraphrase of the task
instructions.  The instruction text is imported at build time for exactly that reason.

The second is what counts as a failed turn.  ``run_conversation`` reports back whether it
completed, and a turn that did not -- a provider error, an exhausted iteration budget, an
interrupt -- is raised as :class:`Tau2LoopError` rather than returned as a short
transcript.  The loop then records the episode as a harness failure instead of letting
tau2 score it as an agent that gave up.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from rsimem.benchmarks.tau2.episode import AgentTurn, Tau2LoopError
from rsimem.hosts.hermes.hermes_tau2_toolset import DEFAULT_TOOLSET, ExecutedCall, register_tau2_toolset


def tau2_agent_system_prompt(environment: Any, *, toolset_name: str = DEFAULT_TOOLSET) -> str:
    """tau2's own agent instruction, formatted with this environment's policy.

    Imported from tau2 instead of copied: if upstream rewords the instruction, a run must
    follow it, or the comparison against tau2's published numbers stops meaning anything.
    """

    from tau2.agent.llm_agent import AGENT_INSTRUCTION

    policy = ""
    get_policy = getattr(environment, "get_policy", None)
    if callable(get_policy):
        policy = get_policy() or ""
    return f"<instructions>\n{AGENT_INSTRUCTION}\n</instructions>\n<policy>\n{policy}\n</policy>"


def build_hermes_tau2_agent(
    *,
    environment: Any,
    executed: list[ExecutedCall] | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str = "gpt-5.6-terra",
    toolset_name: str = DEFAULT_TOOLSET,
    toolsets: Sequence[str] | None = None,
    system_prompt: str | None = None,
    retrieval_hints: Any = None,
    max_iterations: int = 40,
    quiet_mode: bool = True,
    **agent_kwargs: Any,
) -> Any:
    """Register the domain tools and build the hermes agent that will use them.

    ``toolsets`` defaults to the benchmark's toolset alone, which is how the no-memory arm
    is expressed; a memory method adds its own to the list (or wraps the turn), and nothing
    else about the host changes.  The benchmark's toolset is always first and never
    optional -- an agent that cannot call the domain's tools is not running the task.

    hermes' tool registry is global, so the forwarders for a domain are overwritten by the
    next call to this function: one episode per process at a time, or a per-agent registry.
    """

    from run_agent import AIAgent

    names = register_tau2_toolset(
        environment,
        toolset_name=toolset_name,
        executed=executed,
        hints=retrieval_hints,
    )
    if not names:  # pragma: no cover - register_tau2_toolset already refuses this
        raise Tau2LoopError(f"tau2 toolset {toolset_name!r} registered no tools")

    return AIAgent(
        base_url=base_url,
        api_key=api_key,
        model=model,
        enabled_toolsets=list(dict.fromkeys((toolset_name, *(toolsets or ())))),
        ephemeral_system_prompt=system_prompt
        if system_prompt is not None
        else tau2_agent_system_prompt(environment),
        quiet_mode=quiet_mode,
        max_iterations=max_iterations,
        **agent_kwargs,
    )


#: What hermes reports about one turn's model usage.  Captured rather than discarded
#: because a campaign that cannot cost an episode cannot plan one: retail runs are ~400 s
#: per episode and the difference between a cheap and an expensive arm is invisible in a
#: score.
USAGE_FIELDS = (
    "api_calls",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "total_tokens",
    "estimated_cost_usd",
)


def hermes_agent_turn(agent: Any, usage: list[dict[str, Any]] | None = None) -> AgentTurn:
    """Wrap an ``AIAgent`` as the loop's ``agent_turn``...

    ``run_conversation`` copies the history it is given and appends the new user message,
    so the turn's own messages start one past the history's length.  Only the assistant
    and tool entries are kept: hermes may inject synthetic user/system entries of its own
    (memory nudges, recall prefixes) that tau2's replay has no meaning for, and the model's
    tool calls are recorded from the execution log rather than from these dicts anyway.
    """

    def turn(user_message: str, history: Sequence[Mapping[str, Any]]) -> Sequence[Mapping[str, Any]]:
        result = agent.run_conversation(user_message, conversation_history=list(history))
        if not isinstance(result, Mapping):
            raise Tau2LoopError(
                f"hermes returned {type(result).__name__}, expected the conversation dict"
            )
        if result.get("interrupted"):
            raise Tau2LoopError("hermes turn was interrupted")
        if not result.get("completed"):
            reason = result.get("error") or f"completed=False after {result.get('api_calls')} API call(s)"
            raise Tau2LoopError(f"hermes turn did not complete: {reason}")
        if usage is not None:
            usage.append({field: result.get(field) for field in USAGE_FIELDS})
        messages = result.get("messages") or []
        produced = [
            entry
            for entry in messages[len(history) + 1 :]
            if isinstance(entry, Mapping) and entry.get("role") in {"assistant", "tool"}
        ]
        if not produced:
            raise Tau2LoopError("hermes produced no assistant or tool message this turn")
        return produced

    return turn


__all__ = [
    "build_hermes_tau2_agent",
    "hermes_agent_turn",
    "tau2_agent_system_prompt",
]
