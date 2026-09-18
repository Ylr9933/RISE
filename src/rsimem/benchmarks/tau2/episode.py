"""tau2's episode protocol, driven by whatever agent the host supplies.

tau2 owns the episode: the task, its initial state, the customer simulator, the stop
tokens, the error budget and the final scoring.  This module owns the *turn-taking* that
protocol implies -- who speaks when, what a turn becomes in the trajectory, and when the
episode is over -- because that is tau2's definition, not any host's.

It used to live in ``hosts/hermes/``, which made one host the owner of a benchmark's
conversation rules: a second host would have had to reimplement them, and could have got
the termination semantics subtly wrong without anything noticing.  What moved out with it
is the only thing that was ever host-specific -- how an agent turn is produced -- which
arrives as the ``agent_turn`` callable, and how a tool execution is recorded, which
arrives as objects satisfying :class:`ToolExecution`.

Two consequences are worth stating plainly, because both are places where a plausible
shortcut would silently change the numbers.

The recorded tool results are the ones the agent's tool call actually produced, taken from
the host's execution log rather than re-derived from the transcript text.  A tau2
``ToolMessage`` carries an ``error`` flag that a transcript cannot show -- hermes' registry
turns a raised exception into an ``{"error": ...}`` string inside an otherwise ordinary
result -- and that flag is what feeds tau2's ``max_errors`` budget.

And nothing is ever re-executed to "check" it.  Under tau2's own orchestrator the agent
returns one message per turn and the *orchestrator* runs it; here the host has already run
it by the time the turn returns, so a second run would mutate the database twice and record
a tool result that the evaluator's replay cannot reproduce.  Where the two diverge the
episode is abandoned loudly instead: a trajectory that cannot be replayed would otherwise
score as the agent's failure.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping, Protocol, Sequence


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


class ToolExecution(Protocol):  # pragma: no cover - structural typing only
    """One tool call that reached the benchmark, with the result tau2 returned.

    Stated by the benchmark rather than imported from a host, so any host can satisfy it:
    only what the trajectory needs is required, and the flat shape keeps tau2's own
    ``ToolCall``/``ToolMessage`` types out of the host's way.
    """

    @property
    def name(self) -> str: ...

    @property
    def arguments(self) -> Mapping[str, Any]: ...

    @property
    def response(self) -> Any: ...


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
    executed: Sequence[ToolExecution],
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
            # Whitespace is nothing.  tau2's ``has_text_content`` strips before deciding
            # whether a message says anything, so a reply of ``" "`` is an empty message to
            # tau2 while looking non-empty to a truthiness test -- and the assertion it then
            # trips fires inside the *user simulator's* next call, where it reads as a tau2
            # bug.  That is how a telecom episode died at 103 seconds after the first version
            # of this guard had already been written for exactly this failure.
            content = entry.get("content") or None
            speaks = bool(content and content.strip())
            if not raw_calls:
                # An assistant message with neither text nor tool calls is not a tau2 message.
                # Dropping it loses nothing -- there is nothing in it to record -- and a turn
                # that was *only* empty is still caught below as "no message for this turn".
                if speaks:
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
            produced.append(
                factory.assistant(content=content if speaks else None, tool_calls=calls)
            )
            for call in calls:
                if consumed < len(log) and _is_same_call(log[consumed], call):
                    response = log[consumed].response
                    consumed += 1
                    produced.append(
                        factory.tool(
                            id=call.id,
                            content=getattr(response, "content", None),
                            requestor="assistant",
                            error=tool_result_errored(
                                error=getattr(response, "error", False),
                                content=getattr(response, "content", None),
                            ),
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
            "never appeared in the agent's transcript; the trajectory would be incomplete"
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
    #: User turns the simulator had to be asked for more than once, summed over the episode.
    #: Zero on a healthy run; a run where it is not zero is still a valid reading -- the
    #: retried turn is the turn the simulator would have produced -- but the rate belongs in
    #: the record rather than in nobody's memory.
    user_retries: int = 0

    def to_json(self) -> dict[str, Any]:
        """The episode, serialisable, so it can be scored again later.

        Scoring is the step that fails for reasons the episode had nothing to do with -- a
        judge outage, a provider refusal -- and it is also the step whose *judge* may need to
        be changed after the fact, such as when the model a benchmark pins is not one the
        endpoints serve.  Neither is possible if the trajectory only ever existed in the
        process that ran it, so the recorded episode is written down rather than kept.
        """

        return {
            "domain": self.domain,
            "task_id": self.task_id,
            "termination_reason": getattr(self.termination_reason, "value", str(self.termination_reason)),
            "step_count": self.step_count,
            "num_errors": self.num_errors,
            "harness_error": self.harness_error,
            "user_retries": self.user_retries,
            "messages": [message.model_dump() for message in self.messages],
        }

    @classmethod
    def from_json(cls, payload: Mapping[str, Any]) -> "EpisodeResult":
        """Rebuild an episode from :meth:`to_json`, for scoring in another process."""

        from tau2.data_model.message import (
            AssistantMessage,
            Message,
            MultiToolMessage,
            ToolMessage,
            UserMessage,
        )
        from tau2.data_model.simulation import TerminationReason

        constructors = {
            "assistant": AssistantMessage,
            "user": UserMessage,
            "tool": ToolMessage,
            "multi_tool": MultiToolMessage,
        }
        messages = []
        for entry in payload.get("messages") or ():
            role = str(entry.get("role"))
            constructor = constructors.get(role)
            if constructor is None:
                raise Tau2LoopError(f"a stored message has an unknown role {role!r}")
            messages.append(constructor.model_validate(entry))
        return cls(
            domain=str(payload["domain"]),
            task_id=str(payload["task_id"]),
            messages=tuple(messages),
            termination_reason=TerminationReason(str(payload["termination_reason"])),
            step_count=int(payload.get("step_count") or 0),
            num_errors=int(payload.get("num_errors") or 0),
            harness_error=payload.get("harness_error"),
            user_retries=int(payload.get("user_retries") or 0),
        )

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


#: How many times one user turn is asked for again when the simulator hands back a message tau2
#: refuses to accept.
USER_TURN_ATTEMPTS = 3


class EmptyUserTurn(Tau2LoopError):
    """The user simulator would not produce a turn, so the episode cannot continue."""

    def __init__(self, message: str, *, attempts: int) -> None:
        super().__init__(message)
        #: How many times the simulator was asked.  Carried because the episode ends here and
        #: the retry count is the only trace of how hard the apparatus tried before giving up.
        self.attempts = attempts


def _ask_user(
    user_simulator: UserSimulatorLike,
    message: Any,
    state: Any,
    *,
    attempts: int = USER_TURN_ATTEMPTS,
) -> tuple[Any, Any, int]:
    """One user turn, retried while the simulator returns a message tau2 rejects.

    A truncated generation is not an API error, so tau2's own retries never see it: the model
    comes back with ``finish_reason=length`` and no content, the simulator wraps that in a
    ``UserMessage`` with neither text nor tool calls, and ``validate()`` refuses it.  That
    ended a retail episode as a harness failure after 264 seconds of work -- the whole episode
    spent, no reading, and the cause indistinguishable in the results file from a broken host.

    Retrying asks for the turn that was never produced, with the same state and the same
    history: it adds no information to the simulator and changes nothing about the task.  The
    count is returned rather than swallowed, because a benchmark whose user model truncates
    often is a fact about the measurement.
    """

    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        candidate, new_state = user_simulator.generate_next_message(message, state)
        try:
            candidate.validate()
        except Exception as error:  # tau2's own check, kept as the definition of "a turn"
            last = error
            continue
        return candidate, new_state, attempt - 1
    raise EmptyUserTurn(
        f"the user simulator produced no usable turn in {attempts} attempts "
        f"({type(last).__name__}: {last})",
        attempts=attempts,
    )


def run_episode(
    *,
    domain: str,
    task: Any,
    environment: Any,
    user_simulator: UserSimulatorLike,
    agent_turn: AgentTurn,
    executed: Sequence[ToolExecution] | None = None,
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
    #: How many times the user simulator had to be asked again for a turn it could produce.
    #: Counted because a benchmark whose user model truncates often is a fact about the
    #: measurement, and because a silent retry is the kind of apparatus detail that later
    #: looks like a difference between arms.
    user_retries = 0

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
        try:
            user_message, user_state, retries = _ask_user(user_simulator, messages[-1], user_state)
        except EmptyUserTurn as error:
            # The apparatus could not produce the other half of the conversation.  Recorded as
            # a harness failure, which is what it is: the episode is unmeasured, not scored
            # zero, so it never becomes evidence about the agent or the method.
            user_retries += error.attempts - 1
            harness_error = str(error)
            termination_reason = TerminationReason.USER_ERROR
            break
        user_retries += retries
        messages.append(_stamp(user_message, messages))
        step_count += 1
        if _user_stop(user_simulator, user_message):
            termination_reason = TerminationReason.USER_STOP
            break
        if _tool_calls_of(user_message):
            # The user simulator has its own tools in the retail, airline and telecom domains:
            # the customer acts on their own phone or account, tau2 asks the environment for
            # the result and hands it back.  It is a *loop*, not one round -- after seeing a
            # result the user may act again -- and tau2's own state machine returns to the user
            # after every batch.  Handling a single round left the second batch's calls
            # unanswered inside the simulator's own history, and the user's *next* turn then
            # died at the provider with ``No tool output found for function call fc_...``:
            # two telecom episodes lost that way, at 112 and 267 seconds in.
            while _tool_calls_of(user_message) and not check_budget():
                results = [
                    environment.get_response(call) for call in _tool_calls_of(user_message)
                ]
                for result in results:
                    if tool_result_errored(
                        error=getattr(result, "error", False),
                        content=getattr(result, "content", None),
                    ):
                        num_errors += 1
                    messages.append(_stamp(result, messages))
                step_count += 1
                try:
                    user_message, user_state, retries = _ask_user(
                        user_simulator, factory.tool_results(results), user_state
                    )
                except EmptyUserTurn as error:
                    user_retries += error.attempts - 1
                    harness_error = str(error)
                    termination_reason = TerminationReason.USER_ERROR
                    break
                user_retries += retries
                messages.append(_stamp(user_message, messages))
                step_count += 1
                if _user_stop(user_simulator, user_message):
                    termination_reason = TerminationReason.USER_STOP
                    break
            if termination_reason == TerminationReason.USER_STOP or harness_error:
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
            harness_error = "the agent produced no message for this turn"
            termination_reason = TerminationReason.AGENT_ERROR
            break
        if getattr(produced[-1], "role", None) != "assistant":
            # Ending on a tool result means hermes stopped mid-loop (an exhausted
            # iteration budget).  The user simulator cannot reply to a tool result, and
            # tau2's own agent cannot end a turn that way either.  A tool-call assistant
            # message can never be last: every call it makes is followed by its result.
            harness_error = (
                "the agent ended its turn on a "
                f"{getattr(produced[-1], 'role', None)!r} message instead of a reply"
            )
            termination_reason = TerminationReason.AGENT_ERROR
            break
        for message in produced:
            messages.append(_stamp(message, messages))
            step_count += 1
            if getattr(message, "role", None) == "tool" and tool_result_errored(
                error=getattr(message, "error", False),
                content=getattr(message, "content", None),
            ):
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
        user_retries=user_retries,
    )


#: What a tool result looks like when the tool refused the call.  tau2's own environment raises
#: and sets the flag; a domain is free to answer with a string instead.
_ERROR_PREFIX = "Error:"


def tool_result_errored(*, error: Any = False, content: Any = None) -> bool:
    """Whether one tool result represents a failure, flag and content together.

    The flag alone is not enough, and the gap is not hypothetical: on ``banking_knowledge`` the
    discoverable-tool wrapper answers ``Error: Tool ... has not been unlocked`` while raising
    nothing, so the message carries ``error=False``.  Recuris' own postmortem records what that
    costs -- "a receipt that must never ground a DONE" -- and on this side the same gap would
    count a refused call as a success in the error budget and render it as ``ok=true`` in the
    event channel: a run reporting a clean episode whose every action was refused.
    """

    if bool(error):
        return True
    return isinstance(content, str) and content.lstrip().startswith(_ERROR_PREFIX)


def _is_same_call(execution: ToolExecution, call: Any) -> bool:
    """Whether a logged execution is the call the transcript is describing.

    Matched on the name, which is the invariant that catches a dropped or duplicated
    execution shifting every later pairing by one; the id is compared only when both sides
    have one, because a host's registry need not expose the model's call id.
    """

    if execution.name != getattr(call, "name", None):
        return False
    mine = str(getattr(execution, "id", "") or "")
    theirs = str(getattr(call, "id", "") or "")
    return not (mine and theirs) or mine == theirs


def _history_hands_the_turn_to_the_user(history: Sequence[Any]) -> bool:
    """Whether a task's own history ends where the user speaks next.

    Mirrors tau2's ``initialize``: a history ending in the agent's reply (an assistant
    message that is not a tool call) means the agent has just spoken, so the user is next.
    """

    last = history[-1]
    return getattr(last, "role", None) == "assistant" and not _tool_calls_of(last)


def _recover_executions(
    executed: Sequence[ToolExecution] | None,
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

    The ids are synthetic because a host's tool registry need not expose the model's call id; the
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
                    error=tool_result_errored(
                        error=getattr(entry.response, "error", False),
                        content=getattr(entry.response, "content", None),
                    ),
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
    "ToolExecution",
    "FIRST_AGENT_MESSAGE",
    "MessageFactory",
    "Tau2LoopError",
    "USER_STOP_TOKENS",
    "hermes_turn_to_tau2",
    "run_episode",
    "tau2_history_to_hermes",
    "tau2_message_factory",
]
