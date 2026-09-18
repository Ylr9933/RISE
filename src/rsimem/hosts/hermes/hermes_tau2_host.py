"""hermes as a host for tau2 arms: build the agent, apply the method, hand back the turn.

This is the third side of the composition the run layer performs, and it is deliberately
the only place that knows both hermes and tau2.  It answers one question -- "given this
environment and this method contribution, what is the agent turn?" -- and the answer is
where a memory system actually takes effect:

* ``toolsets`` become hermes toolsets alongside the benchmark's own, so a memory arm has
  its memory tool and the baseline does not;
* ``environment`` becomes the process environment hermes reads at construction, which is
  how a memory home outlives a single episode;
* ``wrap_turn`` wraps the turn, so a method can inject before it and observe after it
  without hermes knowing a method exists.

Nothing here decides *which* method an arm uses; that arrives as the contribution.  Adding
MemQ or Recuris is a new contribution in the run layer, not an edit to this file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping, Sequence

from rsimem.campaign.tau2_arm import HostTurn, MethodContribution
from rsimem.hosts.hermes.hermes_tau2_agent import build_hermes_tau2_agent, hermes_agent_turn
from rsimem.hosts.hermes.hermes_tau2_toolset import DEFAULT_TOOLSET


def build_hermes_host(
    *,
    base_url: str | None,
    api_key: str | None,
    model: str,
    max_iterations: int = 20,
    reasoning_config: Mapping[str, Any] | None = None,
    user_llm: str | None = None,
    user_llm_args: Mapping[str, Any] | None = None,
    user_base_url: str | None = None,
    user_api_key: str | None = None,
) -> Any:
    """A :class:`~rsimem.campaign.tau2_arm.HostFactory` bound to one configuration.

    The agent's credentials are passed to hermes explicitly and never through the
    environment, because the *customer simulator* and tau2's NL judge reach their provider
    through litellm, which reads the environment -- so exporting one endpoint for the agent
    would silently move the judge as well.
    """

    def factory(
        environment: Any, *, method: MethodContribution, state_dir: Path, case_id: str
    ) -> HostTurn:
        executed: list[Any] = []
        usage: list[Mapping[str, Any]] = []
        # Every arm gets its own Hermes home, including the baseline.  Two reasons, and the
        # second is the one that would have corrupted a comparison: without it the baseline
        # writes sessions into the developer's real ``~/.hermes``, and -- worse -- it reads
        # whatever memory is already there, so the "no memory" arm would arrive with
        # someone else's memory and the two arms would differ by more than the method.
        environment_vars = {"HERMES_HOME": str(state_dir / "hermes_home"), **method.environment}
        # Applied and restored around construction: hermes reads these while building (its
        # memory home, its tool registry), and a leftover export would leak one arm's
        # configuration into the next.
        previous = {key: os.environ.get(key) for key in environment_vars}
        os.environ.update({key: str(value) for key, value in environment_vars.items()})
        try:
            if user_base_url:
                # litellm reads these; the agent does not, because it is given its own.
                os.environ["OPENAI_BASE_URL"] = user_base_url
            if user_api_key:
                os.environ["OPENAI_API_KEY"] = user_api_key
            agent = build_hermes_tau2_agent(
                environment=environment,
                executed=executed,
                base_url=base_url,
                api_key=api_key,
                model=model,
                toolsets=(DEFAULT_TOOLSET, *method.toolsets),
                max_iterations=max_iterations,
                reasoning_config=dict(reasoning_config or {}),
                # The method says what else to search; the host runs it, through a read-only
                # tool and once per episode.  See ``MethodContribution.retrieval_hints``.
                retrieval_hints=method.retrieval_hints,
            )
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        turn = hermes_agent_turn(agent, usage)
        if method.wrap_turn is not None:
            turn = method.wrap_turn(turn, case_id)
        return HostTurn(turn=turn, executed=executed, usage=usage)

    factory.user_llm = user_llm  # type: ignore[attr-defined]
    factory.user_llm_args = dict(user_llm_args or {})  # type: ignore[attr-defined]
    return factory


def memory_contribution(
    *,
    method_id: str = "hermes_memory",
    toolsets: Sequence[str] = ("memory", "skills", "session_search"),
    wrap_turn: Any = None,
) -> MethodContribution:
    """A method that is hermes' own memory: the tools, and nothing else to configure.

    The home that makes memory outlive an episode is the host's business, not the method's
    -- every arm gets one, and this method's whole contribution is turning its tools on.
    A method that needs more (its own state directory, an injection into the turn) adds it
    here; adding one never means editing a host.
    """

    return MethodContribution(
        method_id=method_id,
        toolsets=tuple(toolsets),
        wrap_turn=wrap_turn,
    )


__all__ = ["build_hermes_host", "memory_contribution"]
