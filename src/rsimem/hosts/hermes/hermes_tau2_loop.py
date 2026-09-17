"""hermes x tau2 pair glue: run one tau2 episode with hermes as the agent.

``hermes_tau2_toolset`` gives hermes tau2's domain tools.  This module owns the other
half of the same pair: the turn-taking between hermes and tau2's user simulator, and the
recording of the trajectory tau2's evaluator scores.

Division of responsibility, which is also why this is pair glue and not core:

* **tau2 owns the episode.**  The task, its initial state, the user simulator, the stop
  tokens, the error budget and the final scoring are all tau2's.  ``evaluate_simulation``
  rebuilds the environment from this module's recorded trajectory, so that trajectory --
  not the live database -- is what gets scored.
* **hermes owns each agent turn.**  ``AIAgent.run_conversation`` runs its own inner loop
  until the model stops calling tools, and the tools it calls *are* tau2's environment
  (through ``hermes_tau2_toolset``).  One hermes turn therefore becomes several tau2
  messages: each assistant tool call plus the tool result it produced.
* **This module owns only the seam.**  It converts messages both ways, hands the user
  simulator the last message and stores what it replies, and decides when the episode is
  over.

Two consequences are worth stating plainly, because both are places where a plausible
shortcut would silently change the numbers.

The first is that the recorded tool results are the ones hermes actually executed, taken
from the port's execution log rather than re-derived from the transcript text.  A tau2
``ToolMessage`` carries an ``error`` flag that the transcript cannot show -- hermes'
registry turns a raised exception into an ``{"error": ...}`` string inside an otherwise
ordinary tool result -- and that flag is what feeds tau2's ``max_errors`` budget.  Reading
it off the execution log keeps both the contents and the error count exact.

The second is that this module never re-executes a call to "check" it.  Under tau2's own
orchestrator the agent returns one message per turn and the *orchestrator* executes it;
here hermes has already executed it by the time the turn returns, so a second execution
would mutate the database twice and, worse, record a tool result that the evaluator's
replay cannot reproduce.  Where the two diverge the episode is abandoned loudly instead:
a trajectory that cannot be replayed would otherwise score as an agent's failure.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping, Protocol, Sequence

from rsimem.hosts.hermes.hermes_tau2_toolset import ExecutedCall

#: The token that ends an episode, one per side.  tau2 keeps these as separate constants
#: (``LLMAgent.STOP_TOKEN`` and ``user_simulator_base.STOP``/``TRANSFER``/``OUT_OF_SCOPE``);
#: they are copied here because a missing token would not fail, it would quietly run the
#: episode to ``max_steps`` and score zero.
AGENT_STOP_TOKEN = "###STOP###"
USER_STOP_TOKENS = ("###STOP###", "###TRANSFER###", "###OUT-OF-SCOPE###")

#: tau2's orchestrator opens every episode with this canned assistant turn rather than
#: asking the agent to generate a greeting, and then lets the *user* speak first.  hermes
#: is entered with the user's reply, so the greeting never costs a model call -- but it
#: must still be in the trajectory, or the replay and the user simulator both see a
#: conversation that starts differently from every other tau2 run.
FIRST_AGENT_MESSAGE = "Hi! How can I help you today?"


class Tau2LoopError(RuntimeError):
    """The episode cannot be recorded faithfully, so it must not be scored."""


# --------------------------------------------------------------------------------------
# message conversion
# --------------------------------------------------------------------------------------


def _tool_calls_of(message: Any) -> Sequence[Any]:
    calls = getattr(message, "tool_calls", None)
    return calls if isinstance(calls, (list, tuple)) else ()


def tau2_history_to_hermes(messages: Sequence[Any]) -> list[dict[str, Any]]:
    """Convert tau2 messages into the dicts hermes keeps in ``conversation_history``.

    Only the agent-visible messages belong here.  hermes reads ``tool_calls[].id`` and
    ``function.arguments`` and matches tool results by ``tool_call_id``, so all three are
    written explicitly rather than left to a default -- a missing id would make hermes
    invent a fresh one and orphan the result.
    """

    history: list[dict[str, Any]] = []
    for message in messages:
        role = getattr(message, "role", None)
        content = getattr(message, "content", None)
        if role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": content or ""}
            calls = _tool_calls_of(message)
            if calls:
                entry["tool_calls"] = [
                    {
                        "id": call.id,
                        "call_id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(dict(call.arguments or {})),
                        },
                    }
                    for call in calls
                ]
            history.append(entry)
        elif role == "user":
            history.append({"role": "user", "content": content or ""})
        elif role == "tool":
            for one in getattr(message, "tool_messages", None) or [message]:
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": getattr(one, "id", "") or "",
                        "content": getattr(one, "content", None) or "",
                    }
                )
        else:
            raise Tau2LoopError(f"cannot convert tau2 message with role {role!r} for hermes")
    return history


def _parse_arguments(raw: Any, *, tool_name: str) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    if raw in (None, ""):
        return {}
    if not isinstance(raw, str):
        raise Tau2LoopError(
            f"tool {tool_name!r} got non-string arguments of type {type(raw).__name__}"
        )
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as error:
        raise Tau2LoopError(
            f"tool {tool_name!r} arguments are not valid JSON ({error}); tau2 requires a "
            "replayable call, so this turn cannot be recorded"
        ) from error
    if not isinstance(parsed, Mapping):
        raise Tau2LoopError(f"tool {tool_name!r} arguments are not an object: {raw!r}")
    return dict(parsed)


def hermes_turn_to_tau2(
    turn: Sequence[Mapping[str, Any]],
    *,
    factory: "MessageFactory",
    executed: Sequence[ExecutedCall],
) -> list[Any]:
    """Convert one hermes turn into tau2 messages, resolving tool results by execution.

    ``turn`` holds the messages hermes produced during this turn in order, tool results
    included.  Each tool result is matched to the ``ExecutedCall`` that produced it, by
    position within its own assistant message: hermes emits a result for every call it
    attempted, in call order, so the k-th result of a message belongs to the k-th logged
    execution.  A call with no logged execution never reached tau2 -- hermes' registry
    rejects unknown tools and malformed arguments itself -- and is recorded as an errored
    tool message, which is what tau2's own environment does for a hallucinated tool and
    what its evaluator skips during replay.

    Everything is checked rather than assumed: a turn whose shape does not line up raises,
    because the alternative is a trajectory that the evaluator's replay silently mangles.
    """

    log = list(executed)
    consumed = 0
    produced: list[Any] = []
    for entry in turn:
        role = entry.get("role")
        if role == "user" or role == "system":
            # hermes' own bookkeeping (memory nudges, synthetic prefixes) is not part of
            # the benchmark conversation; tau2's replay would not know what to do with it.
            continue
        if role == "assistant":
            raw_calls = entry.get("tool_calls") or []
            content = entry.get("content") or None
            if not raw_calls:
                produced.append(factory.assistant(content=content))
                continue
            calls = []
            for raw in raw_calls:
                function = raw.get("function") or {}
                name = function.get("name")
                if not isinstance(name, str) or not name.strip():
                    raise Tau2LoopError(f"hermes emitted a tool call without a name: {raw!r}")
                calls.append(
                    factory.tool_call(
                        id=str(raw.get("id") or raw.get("call_id") or ""),
                        name=name,
                        arguments=_parse_arguments(function.get("arguments"), tool_name=name),
                    )
                )
            produced.append(factory.assistant(content=content, tool_calls=calls))
            for call in calls:
                if consumed < len(log) and log[consumed].matches(call):
                    response = log[consumed].response
                    consumed += 1
                    produced.append(
                        factory.tool(
                            id=call.id,
                            content=getattr(response, "content", None),
                            requestor="assistant",
                            error=bool(getattr(response, "error", False)),
                        )
                    )
                else:
                    produced.append(
                        factory.tool(
                            id=call.id,
                            content=(
                                f"Tool {call.name!r} was not executed against the benchmark: "
                                "hermes rejected it before it reached tau2."
                            ),
                            requestor="assistant",
                            error=True,
                        )
                    )
        elif role == "tool":
            # Already represented by the execution log of the assistant message above;
            # hermes repeats them here, tau2 records them there.
            continue
        else:
            raise Tau2LoopError(f"unexpected role {role!r} in a hermes turn")
    if consumed != len(log):
        raise Tau2LoopError(
            f"{len(log) - consumed} tool call(s) were executed against the benchmark but "
            "never appeared in the hermes transcript; the trajectory would be incomplete"
        )
    return produced


# --------------------------------------------------------------------------------------
# injection points
# --------------------------------------------------------------------------------------


class MessageFactory(Protocol):  # pragma: no cover - structural typing only
    """Constructs tau2 messages, so the loop can be exercised without tau2 installed."""

    def assistant(self, *, content: str | None, tool_calls: Sequence[Any] | None = None) -> Any: ...

    def tool(self, *, id: str, content: str | None, requestor: str, error: bool) -> Any: ...

    def tool_call(self, *, id: str, name: str, arguments: Mapping[str, Any]) -> Any: ...

    def tool_results(self, results: Sequence[Any]) -> Any: ...


def tau2_message_factory() -> MessageFactory:
    """The real factory, imported late so this module stays importable without tau2."""

    from tau2.data_model.message import AssistantMessage, MultiToolMessage, ToolCall, ToolMessage

    @dataclass(frozen=True, slots=True)
    class _Factory:
        def assistant(self, *, content, tool_calls=None):
            return AssistantMessage(role="assistant", content=content, tool_calls=tool_calls)

        def tool(self, *, id, content, requestor, error):
            return ToolMessage(
                role="tool", id=id, content=content, requestor=requestor, error=error
            )

        def tool_call(self, *, id, name, arguments):
            return ToolCall(id=id, name=name, arguments=arguments, requestor="assistant")

        def tool_results(self, results):
            if len(results) == 1:
                return results[0]
            return MultiToolMessage(role="tool", tool_messages=list(results))

    return _Factory()


class UserSimulatorLike(Protocol):  # pragma: no cover - structural typing only
    def get_init_state(self, message_history: Sequence[Any] = ...) -> Any: ...

    def generate_next_message(self, message: Any, state: Any) -> tuple[Any, Any]: ...

    def is_stop(self, message: Any) -> bool: ...

    def stop(self, message: Any = None, state: Any = None) -> None: ...


#: One hermes turn: the user's text plus the hermes-format history so far, returning the
#: messages hermes produced during the turn (assistant and tool entries, in order).
AgentTurn = Callable[[str, Sequence[Mapping[str, Any]]], Sequence[Mapping[str, Any]]]


# --------------------------------------------------------------------------------------
# the episode
# --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EpisodeResult:
    """What one episode produced, before tau2 attaches a reward to it."""

    domain: str
    task_id: str
    messages: tuple[Any, ...]
    termination_reason: Any
    step_count: int
    num_errors: int
    duration: float = 0.0
    #: Set when the *host* failed rather than the agent: a provider error, a malformed
    #: tool call, a turn that could not be recorded.  tau2 scores such an episode as an
    #: agent error (reward 0.0), which is indistinguishable from a bad agent -- this field
    #: is how a campaign tells the two apart instead of averaging a broken run into a
    #: condition's score.
    harness_error: str | None = None

    def to_simulation_run(self, *, simulation_id: str | None = None, trial: int = 0) -> Any:
        """Build the ``SimulationRun`` that ``tau2.evaluator.evaluate_simulation`` wants.

        Only the fields the evaluator reads are populated from the episode; the rest keep
        tau2's defaults.  ``start_time``/``end_time`` are derived from the message
        timestamps so a stored result file stays self-consistent.
        """

        from tau2.data_model.simulation import SimulationRun

        timestamps = [m.timestamp for m in self.messages if getattr(m, "timestamp", None)]
        return SimulationRun(
            id=simulation_id or f"{self.domain}-{self.task_id}-trial{trial}",
            task_id=self.task_id,
            trial=trial,
            start_time=timestamps[0] if timestamps else None,
            end_time=timestamps[-1] if timestamps else None,
            duration=self.duration,
            termination_reason=self.termination_reason,
            messages=list(self.messages),
        )


def _now_after(messages: Sequence[Any]) -> str:
    """A timestamp strictly after every timestamp already in the trajectory.

    tau2 sorts the trajectory by timestamp before scoring, so two messages sharing one are
    ordered arbitrarily; the offset makes the recorded order the scored order.
    """

    base = datetime.now()
    return (base + timedelta(seconds=len(messages))).isoformat()


def _stamp(message: Any, messages: Sequence[Any]) -> Any:
    if hasattr(message, "timestamp"):
        message.timestamp = _now_after(messages)
    return message


def _stop_tokens_hit(content: Any) -> bool:
    return isinstance(content, str) and AGENT_STOP_TOKEN in content


def _user_stop(user_simulator: UserSimulatorLike, message: Any) -> bool:
    try:
        return bool(user_simulator.is_stop(message))
    except Exception:
        # ``is_stop`` is a classmethod on tau2's simulator and a fake may not implement it;
        # fall back to the documented tokens rather than ending the episode early.
        return any(token in (getattr(message, "content", None) or "") for token in USER_STOP_TOKENS)


def run_episode(
    *,
    domain: str,
    task: Any,
    environment: Any,
    user_simulator: UserSimulatorLike,
    agent_turn: AgentTurn,
    executed: Sequence[ExecutedCall] | None = None,
    factory: MessageFactory | None = None,
    max_steps: int = 100,
    max_errors: int = 10,
    timeout: float | None = None,
    clock: Callable[[], float] | None = None,
    terminations: Any | None = None,
) -> EpisodeResult:
    """Run one tau2 episode, with hermes answering every agent turn.

    ``executed`` is the tool-port log for this episode (``hermes_tau2_toolset`` fills it as
    hermes calls tools); it may be a live list that grows while the episode runs, which is
    why it is re-read each turn rather than snapshotted here.

    Termination mirrors tau2's half-duplex orchestrator: the stop token ends the episode
    from either side, and ``max_steps``/``max_errors``/``timeout`` end it otherwise.  Those
    three are the reasons ``evaluate_simulation`` refuses to score, so being off by one
    here is the difference between a low score and a zero.
    """

    TerminationReason = terminations or _tau2_termination_reasons()
    factory = factory or tau2_message_factory()
    clock = clock or __import__("time").perf_counter
    started = clock()

    initial_history = _prepare_initial_history(task)
    messages: list[Any] = list(initial_history)
    _initialize_environment(environment, task, messages)

    user_state = user_simulator.get_init_state(_valid_user_history(messages))
    num_errors = sum(
        1
        for message in messages
        if getattr(message, "role", None) == "tool" and getattr(message, "error", False)
    )
    step_count = 0
    termination_reason = TerminationReason.MAX_STEPS
    harness_error: str | None = None

    # tau2's orchestrator opens with that greeting only when the task carries no history of
    # its own; with one, it continues the conversation the task describes and lets the user
    # speak next.  Appending the greeting anyway would put a turn the model never saw into
    # the middle of the recorded conversation -- and the evaluator, which rebuilds the
    # database from that same trajectory, would then disagree with the live run.
    if not initial_history:
        messages.append(_stamp(factory.assistant(content=FIRST_AGENT_MESSAGE), messages))
    elif not _history_hands_the_turn_to_the_user(initial_history):
        raise Tau2LoopError(
            "this task's message history does not end with the agent's reply, so the "
            "agent must act before the user speaks; the loop does not model that opening"
        )

    def check_budget() -> bool:
        """True when a budget ended the episode, having set the reason."""

        nonlocal termination_reason
        if step_count >= max_steps:
            termination_reason = TerminationReason.MAX_STEPS
            return True
        if num_errors >= max_errors:
            termination_reason = TerminationReason.TOO_MANY_ERRORS
            return True
        if timeout is not None and clock() - started >= timeout:
            termination_reason = TerminationReason.TIMEOUT
            return True
        return False

    while True:
        # -- the user's turn: reply to the last agent message -------------------------
        user_message, user_state = user_simulator.generate_next_message(messages[-1], user_state)
        user_message.validate()
        messages.append(_stamp(user_message, messages))
        step_count += 1
        if _user_stop(user_simulator, user_message):
            termination_reason = TerminationReason.USER_STOP
            break
        if _tool_calls_of(user_message):
            # The user simulator has its own tools in the retail and airline domains; tau2
            # asks the environment for their results and sends them back to the user.
            results = [environment.get_response(call) for call in _tool_calls_of(user_message)]
            for result in results:
                if getattr(result, "error", False):
                    num_errors += 1
                messages.append(_stamp(result, messages))
            step_count += 1
            user_message, user_state = user_simulator.generate_next_message(
                factory.tool_results(results), user_state
            )
            user_message.validate()
            messages.append(_stamp(user_message, messages))
            step_count += 1
            if _user_stop(user_simulator, user_message):
                termination_reason = TerminationReason.USER_STOP
                break
        if check_budget():
            break

        # -- the agent's turn: one hermes call, several tau2 messages -----------------
        history = tau2_history_to_hermes(messages)
        before = len(executed) if executed is not None else 0
        try:
            turn = agent_turn(getattr(user_message, "content", "") or "", history)
            produced = hermes_turn_to_tau2(
                turn,
                factory=factory,
                executed=executed[before:] if executed is not None else (),
            )
        except Tau2LoopError as error:
            harness_error = str(error)
            termination_reason = TerminationReason.AGENT_ERROR
            recovered = _recover_executions(executed, before, factory, messages)
            messages.extend(recovered)
            step_count += len(recovered)
            break
        except Exception as error:  # the provider, the harness, or the model's shape
            harness_error = f"{type(error).__name__}: {error}"
            termination_reason = TerminationReason.AGENT_ERROR
            recovered = _recover_executions(executed, before, factory, messages)
            messages.extend(recovered)
            step_count += len(recovered)
            break
        if not produced:
            harness_error = "hermes produced no message for this turn"
            termination_reason = TerminationReason.AGENT_ERROR
            break
        if getattr(produced[-1], "role", None) != "assistant":
            # Ending on a tool result means hermes stopped mid-loop (an exhausted
            # iteration budget).  The user simulator cannot reply to a tool result, and
            # tau2's own agent cannot end a turn that way either.  A tool-call assistant
            # message can never be last: every call it makes is followed by its result.
            harness_error = (
                "hermes ended its turn on a "
                f"{getattr(produced[-1], 'role', None)!r} message instead of a reply"
            )
            termination_reason = TerminationReason.AGENT_ERROR
            break
        for message in produced:
            messages.append(_stamp(message, messages))
            step_count += 1
            if getattr(message, "role", None) == "tool" and getattr(message, "error", False):
                num_errors += 1
        if _stop_tokens_hit(getattr(messages[-1], "content", None)):
            termination_reason = TerminationReason.AGENT_STOP
            break
        if check_budget():
            break

    try:
        user_simulator.stop(messages[-1], user_state)
    except Exception:
        pass  # mirroring tau2, where a failing stop() is logged and ignored

    return EpisodeResult(
        domain=domain,
        task_id=str(getattr(task, "id", "")),
        messages=tuple(messages),
        termination_reason=termination_reason,
        step_count=step_count,
        num_errors=num_errors,
        duration=clock() - started,
        harness_error=harness_error,
    )


def _history_hands_the_turn_to_the_user(history: Sequence[Any]) -> bool:
    """Whether a task's own history ends where the user speaks next.

    Mirrors tau2's ``initialize``: a history ending in the agent's reply (an assistant
    message that is not a tool call) means the agent has just spoken, so the user is next.
    """

    last = history[-1]
    return getattr(last, "role", None) == "assistant" and not _tool_calls_of(last)


def _recover_executions(
    executed: Sequence[ExecutedCall] | None,
    before: int,
    factory: "MessageFactory",
    messages: Sequence[Any],
) -> list[Any]:
    """The calls that reached the benchmark before a turn failed, as tau2 messages.

    A turn can die after hermes has already changed the database -- a provider error, an
    exhausted iteration budget, a transcript that cannot be recorded.  The trajectory is
    what tau2's evaluator rebuilds the database from, so dropping those calls leaves the
    replay describing a different world than the one the run produced, and
    ``Environment.set_state`` then refuses the run outright.  The calls did happen and this
    is the only record of them.

    The ids are synthetic because hermes' registry never sees the model's call id; the
    evaluator only needs each call paired with its own result, which they are.
    """

    if not executed:
        return []
    recovered: list[Any] = []
    for ordinal, entry in enumerate(executed[before:], start=1):
        call_id = f"recovered-{ordinal}"
        call = factory.tool_call(
            id=call_id, name=entry.tool_call.name, arguments=dict(entry.tool_call.arguments)
        )
        recovered.append(_stamp(factory.assistant(content=None, tool_calls=[call]), messages))
        recovered.append(
            _stamp(
                factory.tool(
                    id=call_id,
                    content=getattr(entry.response, "content", None),
                    requestor="assistant",
                    error=bool(getattr(entry.response, "error", False)),
                ),
                list(messages) + recovered,
            )
        )
    return recovered


def _valid_user_history(messages: Sequence[Any]) -> list[Any]:
    """tau2's ``is_valid_user_history_message``: the user simulator only sees its own side.

    An assistant message that is a tool call is dropped from the user's history: the user
    is a language model whose transcript is the conversation, not the agent's tool chatter.
    """

    kept = []
    for message in messages:
        role = getattr(message, "role", None)
        if role == "user":
            kept.append(message)
        elif role == "assistant" and not _tool_calls_of(message):
            kept.append(message)
        elif role == "tool" and getattr(message, "requestor", None) == "user":
            kept.append(message)
    return kept


def _tau2_termination_reasons() -> Any:
    from tau2.data_model.simulation import TerminationReason

    return TerminationReason


def _prepare_initial_history(task: Any) -> list[Any]:
    """The task's own message history, with timestamps that precede everything we add."""

    initial_state = getattr(task, "initial_state", None)
    history = getattr(initial_state, "message_history", None) if initial_state else None
    if not history:
        return []
    ordered = copy.deepcopy(list(history))
    offset = datetime.now() - timedelta(seconds=len(ordered))
    for index, message in enumerate(ordered):
        if hasattr(message, "timestamp"):
            message.timestamp = (offset + timedelta(seconds=index)).isoformat()
        if hasattr(message, "turn_idx"):
            message.turn_idx = None
    return ordered


def _initialize_environment(environment: Any, task: Any, messages: Sequence[Any]) -> None:
    """Point the environment at the task's starting state, as tau2's orchestrator does."""

    initial_state = getattr(task, "initial_state", None)
    environment.set_state(
        initialization_data=getattr(initial_state, "initialization_data", None),
        initialization_actions=getattr(initial_state, "initialization_actions", None),
        message_history=list(messages),
    )


__all__ = [
    "AGENT_STOP_TOKEN",
    "AgentTurn",
    "EpisodeResult",
    "ExecutedCall",
    "FIRST_AGENT_MESSAGE",
    "MessageFactory",
    "Tau2LoopError",
    "USER_STOP_TOKENS",
    "hermes_turn_to_tau2",
    "run_episode",
    "tau2_history_to_hermes",
    "tau2_message_factory",
]
