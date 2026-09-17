"""The hermes x tau2 episode loop: message conversion, turn-taking, and termination.

Everything here runs without tau2 and without hermes.  The loop takes its environment,
user simulator, message factory and agent turn as injections precisely so it can be
pinned this way: those four are where a tau2-version difference would show up, and the
part that is ours -- which message goes where, and why the episode ends -- is the part a
wrong answer scores as zero instead of failing loudly.

``evaluate_simulation`` returns 0.0 for every termination reason except ``AGENT_STOP``
and ``USER_STOP``, so an off-by-one in the budget or a missed stop token does not produce
an error: it produces a plausible low score.  That is what most of these tests are for.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

import pytest

from rsimem.benchmarks.tau2.episode import (
    AGENT_STOP_TOKEN,
    EpisodeResult,
    Tau2LoopError,
    hermes_turn_to_tau2,
    run_episode,
    tau2_history_to_hermes,
)
from rsimem.hosts.hermes.hermes_tau2_toolset import ExecutedCall, ToolCallShape


# -- the fake tau2 data model ----------------------------------------------------------


@dataclass
class FakeToolCall:
    id: str
    name: str
    arguments: Mapping[str, Any]
    requestor: str = "assistant"


@dataclass
class FakeMessage:
    role: str
    content: str | None = None
    tool_calls: list[Any] = field(default_factory=list)
    id: str = ""
    requestor: str = ""
    error: bool = False
    timestamp: str | None = None
    turn_idx: int | None = None

    def validate(self) -> None:
        if not self.content and not self.tool_calls:
            raise ValueError(f"{self.role} message has neither content nor tool calls")


@dataclass(frozen=True)
class FakeMultiToolMessage:
    role: str
    tool_messages: list[FakeMessage]


class FakeFactory:
    def assistant(self, *, content, tool_calls=None):
        return FakeMessage(role="assistant", content=content, tool_calls=list(tool_calls or []))

    def tool(self, *, id, content, requestor, error):
        return FakeMessage(role="tool", content=content, id=id, requestor=requestor, error=error)

    def tool_call(self, *, id, name, arguments):
        return FakeToolCall(id=id, name=name, arguments=arguments)

    def tool_results(self, results):
        if len(results) == 1:
            return results[0]
        return FakeMultiToolMessage(role="tool", tool_messages=list(results))


@dataclass(frozen=True)
class FakeTerminations:
    """Stands in for ``tau2.data_model.simulation.TerminationReason``."""

    AGENT_STOP: str = "agent_stop"
    USER_STOP: str = "user_stop"
    MAX_STEPS: str = "max_steps"
    TOO_MANY_ERRORS: str = "too_many_errors"
    USER_ERROR: str = "user_error"
    TIMEOUT: str = "timeout"
    AGENT_ERROR: str = "agent_error"
    USER_ERROR: str = "user_error"


class FakeEnvironment:
    def __init__(self, responses: Mapping[str, Any] | None = None) -> None:
        self.responses = dict(responses or {})
        self.states: list[dict[str, Any]] = []
        self.calls: list[FakeToolCall] = []

    def set_state(self, *, initialization_data, initialization_actions, message_history):
        self.states.append(
            {
                "initialization_data": initialization_data,
                "initialization_actions": initialization_actions,
                "message_history": list(message_history),
            }
        )

    def get_response(self, call: Any) -> FakeMessage:
        self.calls.append(call)
        answer = self.responses.get(call.name, {"ok": True})
        if isinstance(answer, FakeMessage):
            return answer
        return FakeMessage(role="tool", content=str(answer), id=call.id, requestor="assistant")


class FakeUser:
    """A scripted user: replies are consumed in order, then it stops."""

    def __init__(self, replies: Sequence[str]) -> None:
        self.replies = list(replies)
        self.sent: list[str] = []
        self.stopped: list[Any] = []
        self.histories: list[list[Any]] = []

    def get_init_state(self, message_history=()):
        self.histories.append(list(message_history))
        return {"seen": []}

    def generate_next_message(self, message, state):
        self.sent.append(getattr(message, "content", None) or "")
        text = self.replies.pop(0) if self.replies else AGENT_STOP_TOKEN
        return FakeMessage(role="user", content=text), state

    def is_stop(self, message) -> bool:
        return AGENT_STOP_TOKEN in (message.content or "")

    def stop(self, message=None, state=None) -> None:
        self.stopped.append(message)


@dataclass
class FakeTask:
    id: str = "task-1"
    initial_state: Any = None


def _turn(*assistant_and_tool_entries: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [dict(entry) for entry in assistant_and_tool_entries]


def _tool_call_entry(name: str, arguments: Mapping[str, Any], *, id: str = "call-1") -> dict:
    import json

    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": id, "function": {"name": name, "arguments": json.dumps(arguments)}}
        ],
    }


def _plain_assistant(text: str) -> dict:
    return {"role": "assistant", "content": text}


# -- conversion ------------------------------------------------------------------------


def test_a_hermes_tool_call_becomes_a_tau2_call_with_its_id_intact() -> None:
    """The id is what pairs a call with its result in tau2's evaluator replay."""

    produced = hermes_turn_to_tau2(
        _turn(_tool_call_entry("create_task", {"title": "x"}, id="call-7")),
        factory=FakeFactory(),
        executed=[
            ExecutedCall(
                tool_call=ToolCallShape(name="create_task", arguments={"title": "x"}),
                response=FakeMessage(role="tool", content='{"task_id": "1"}', id="call-7"),
            )
        ],
    )
    assert [m.role for m in produced] == ["assistant", "tool"]
    assert produced[0].tool_calls[0].name == "create_task"
    assert produced[0].tool_calls[0].arguments == {"title": "x"}
    assert produced[1].id == "call-7"
    assert produced[1].content == '{"task_id": "1"}'
    assert produced[1].error is False


def test_the_recorded_tool_result_keeps_tau2s_error_flag() -> None:
    """hermes' transcript shows an error as ordinary text; the flag comes from tau2."""

    produced = hermes_turn_to_tau2(
        _turn(_tool_call_entry("get_user", {"user_id": "nobody"})),
        factory=FakeFactory(),
        executed=[
            ExecutedCall(
                tool_call=ToolCallShape(name="get_user", arguments={"user_id": "nobody"}),
                response=FakeMessage(
                    role="tool", content="Error: user not found", error=True
                ),
            )
        ],
    )
    assert produced[1].error is True


def test_a_call_hermes_rejected_is_recorded_as_an_errored_tool_message() -> None:
    """The call never reached tau2, so there is no execution -- but tau2's replay skips
    unknown tools and must still see the call, and its error budget must still count it."""

    produced = hermes_turn_to_tau2(
        _turn(_tool_call_entry("no_such_tool", {})),
        factory=FakeFactory(),
        executed=[],
    )
    assert produced[0].tool_calls[0].name == "no_such_tool"
    assert produced[1].error is True
    assert "not executed" in produced[1].content


def test_an_execution_missing_from_the_transcript_refuses_the_turn() -> None:
    """A call that hit the database but is absent from the transcript would make the
    replay score a database the agent never saw, so the turn is refused instead."""

    with pytest.raises(Tau2LoopError, match="never appeared in the agent's transcript"):
        hermes_turn_to_tau2(
            _turn(_plain_assistant("done")),
            factory=FakeFactory(),
            executed=[
                ExecutedCall(
                    tool_call=ToolCallShape(name="create_task", arguments={}),
                    response=FakeMessage(role="tool", content="{}"),
                )
            ],
        )


def test_a_turns_tool_results_are_matched_in_order_not_by_argument() -> None:
    """Two identical calls in one turn are two executions; pairing is positional."""

    produced = hermes_turn_to_tau2(
        _turn(
            _tool_call_entry("create_task", {"title": "x"}, id="a"),
            _tool_call_entry("create_task", {"title": "x"}, id="b"),
        ),
        factory=FakeFactory(),
        executed=[
            ExecutedCall(
                tool_call=ToolCallShape(name="create_task", arguments={"title": "x"}),
                response=FakeMessage(role="tool", content="first"),
            ),
            ExecutedCall(
                tool_call=ToolCallShape(name="create_task", arguments={"title": "x"}),
                response=FakeMessage(role="tool", content="second"),
            ),
        ],
    )
    assert [m.content for m in produced if m.role == "tool"] == ["first", "second"]


def test_malformed_tool_arguments_refuse_the_turn() -> None:
    with pytest.raises(Tau2LoopError, match="not valid JSON"):
        hermes_turn_to_tau2(
            _turn(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "c1", "function": {"name": "create_task", "arguments": "{oops"}}
                    ],
                }
            ),
            factory=FakeFactory(),
            executed=[],
        )


def test_hermes_bookkeeping_messages_never_reach_the_trajectory() -> None:
    """hers injects nudges and synthetic prefixes; tau2's replay would not know them."""

    produced = hermes_turn_to_tau2(
        [{"role": "system", "content": "nudge"}, {"role": "user", "content": "prefix"}] + _turn(_plain_assistant("hi")),
        factory=FakeFactory(),
        executed=[],
    )
    assert [m.role for m in produced] == ["assistant"]


def test_history_conversion_preserves_the_call_and_result_ids() -> None:
    """hermes matches a result to its call by id, so a lost id orphans the result."""

    call = FakeMessage(
        role="assistant",
        content=None,
        tool_calls=[FakeToolCall(id="call-3", name="get_user", arguments={"user_id": "u1"})],
    )
    result = FakeMessage(role="tool", content="{}", id="call-3", requestor="assistant")
    history = tau2_history_to_hermes([FakeMessage(role="user", content="hi"), call, result])
    assert history[0] == {"role": "user", "content": "hi"}
    assert history[1]["tool_calls"][0]["id"] == "call-3"
    assert history[1]["tool_calls"][0]["call_id"] == "call-3"
    assert history[2] == {"role": "tool", "tool_call_id": "call-3", "content": "{}"}


# -- the episode -----------------------------------------------------------------------


def _run(agent_turn, user_replies=("I need help",), user_simulator=None, **kwargs) -> EpisodeResult:
    environment = FakeEnvironment()
    return run_episode(
        domain="mock",
        task=FakeTask(),
        environment=environment,
        user_simulator=user_simulator or FakeUser(user_replies),
        agent_turn=agent_turn,
        factory=FakeFactory(),
        terminations=FakeTerminations(),
        **kwargs,
    )


def test_one_hermes_turn_becomes_tool_calls_plus_results_plus_a_reply() -> None:
    """The shape tau2's evaluator replays: call, result, call, result, ... then text."""

    executed: list[ExecutedCall] = []

    def agent_turn(user_message, history):
        assert user_message == "I need a new task"
        executed.append(
            ExecutedCall(
                tool_call=ToolCallShape(name="create_task", arguments={"title": "x"}),
                response=FakeMessage(role="tool", content='{"task_id": "1"}'),
            )
        )
        return _turn(
            _tool_call_entry("create_task", {"title": "x"}, id="call-1"),
            {"role": "tool", "tool_call_id": "call-1", "content": '{"task_id": "1"}'},
            _plain_assistant("Created it. Anything else?"),
        )

    result = _run(
        agent_turn,
        user_replies=("I need a new task", "Thank you. ###STOP###"),
        executed=executed,
    )
    assert [m.role for m in result.messages] == [
        "assistant",  # tau2's canned greeting
        "user",
        "assistant",  # the tool call
        "tool",  # its result
        "assistant",  # the reply hermes ended the turn with
        "user",  # the stop
    ]
    assert result.termination_reason == "user_stop"
    assert result.harness_error is None
    assert result.num_errors == 0
    assert [m.id for m in result.messages if m.role == "tool"] == ["call-1"]


def test_timestamps_are_strictly_increasing_so_the_recorded_order_is_the_scored_order() -> None:
    """tau2 sorts the trajectory by timestamp before scoring it."""

    def agent_turn(user_message, history):
        return _turn(_plain_assistant("hello"))

    result = _run(agent_turn, user_replies=("hi", f"{AGENT_STOP_TOKEN}"))
    stamps = [m.timestamp for m in result.messages]
    assert stamps == sorted(stamps)
    assert len(set(stamps)) == len(stamps)


def test_the_agent_stop_token_ends_the_episode_as_agent_stop() -> None:
    def agent_turn(user_message, history):
        return _turn(_plain_assistant(f"All done. {AGENT_STOP_TOKEN}"))

    result = _run(agent_turn)
    assert result.termination_reason == "agent_stop"


def test_a_user_stop_is_not_an_agent_error() -> None:
    """tau2 scores only the two stop reasons; anything else is 0.0 regardless of DB state."""

    def agent_turn(user_message, history):
        return _turn(_plain_assistant("here you go"))

    result = _run(agent_turn, user_replies=("###STOP###",))
    assert result.termination_reason == "user_stop"


def test_the_step_budget_ends_the_episode_as_max_steps() -> None:
    def agent_turn(user_message, history):
        return _turn(_plain_assistant("still working"))

    result = _run(agent_turn, user_replies=("a", "b", "c"), max_steps=2)
    assert result.termination_reason == "max_steps"


class _TruncatingUser(FakeUser):
    """A user simulator whose model ran out of tokens: no content, no tool calls."""

    def __init__(self, empties: int, replies: Sequence[str] = ()) -> None:
        super().__init__(replies)
        self.empties = empties

    def generate_next_message(self, message, state):
        if self.empties > 0:
            self.empties -= 1
            self.sent.append(getattr(message, "content", None) or "")
            return FakeMessage(role="user", content=None), state
        return super().generate_next_message(message, state)


def test_a_truncated_user_turn_is_asked_for_again_instead_of_ending_the_episode() -> None:
    """A ``finish_reason=length`` reply is not an API error, so tau2's retries never see it.

    On retail it surfaced as a ``UserMessage`` with neither text nor tool calls, tau2's own
    ``validate`` refused it, and the episode -- 264 seconds of work already spent -- was
    recorded as a harness failure indistinguishable from a broken host.
    """

    def agent_turn(user_message, history):
        return _turn(_plain_assistant(f"done. {AGENT_STOP_TOKEN}"))

    environment = FakeEnvironment()
    result = run_episode(
        domain="mock", task=FakeTask(), environment=environment,
        user_simulator=_TruncatingUser(empties=1, replies=("carry on",)),
        agent_turn=agent_turn, factory=FakeFactory(), terminations=FakeTerminations(),
    )
    assert result.termination_reason == "agent_stop"
    assert result.user_retries == 1
    assert [m.role for m in result.messages][:2] == ["assistant", "user"]


def test_a_user_simulator_that_never_answers_is_a_harness_error_not_a_score() -> None:
    """Asked again is not asked forever: an unusable half of the conversation is unmeasured."""

    def agent_turn(user_message, history):
        return _turn(_plain_assistant("still here"))

    result = _run(agent_turn, user_simulator=_TruncatingUser(empties=99))
    assert result.termination_reason == "user_error"
    assert result.harness_error and "no usable turn" in result.harness_error
    assert result.user_retries == 2  # two asks that never produced a turn


def test_errored_tool_results_are_counted_towards_the_error_budget() -> None:
    """The budget is what stops an agent that hallucinates tool names forever."""

    executed: list[ExecutedCall] = []

    def agent_turn(user_message, history):
        executed.append(
            ExecutedCall(
                tool_call=ToolCallShape(name="get_user", arguments={"user_id": "nobody"}),
                response=FakeMessage(role="tool", content="Error: not found", error=True),
            )
        )
        return _turn(
            _tool_call_entry("get_user", {"user_id": "nobody"}, id="c"),
            _plain_assistant("Sorry, I could not find that user."),
        )

    result = _run(agent_turn, user_replies=("a", "b", "c", "d"), max_errors=2)
    assert result.termination_reason == "too_many_errors"
    assert result.num_errors == 2


def test_a_turn_that_cannot_be_recorded_is_a_harness_error_not_a_silent_zero() -> None:
    """An unrecordable turn is indistinguishable from a bad agent once tau2 scores it,
    which is why the episode carries the reason itself."""

    def agent_turn(user_message, history):
        raise RuntimeError("HTTP 429 from the provider")

    result = _run(agent_turn)
    assert result.termination_reason == "agent_error"
    assert "429" in result.harness_error
    assert result.num_errors == 0


def test_an_execution_the_transcript_omits_is_also_a_harness_error() -> None:
    executed: list[ExecutedCall] = []

    def agent_turn(user_message, history):
        executed.append(
            ExecutedCall(
                tool_call=ToolCallShape(name="create_task", arguments={}),
                response=FakeMessage(role="tool", content="{}"),
            )
        )
        return _turn(_plain_assistant("done"))

    result = _run(agent_turn, executed=executed)
    assert result.termination_reason == "agent_error"
    assert "never appeared in the agent's transcript" in result.harness_error


def test_the_environment_is_initialized_from_the_task_before_the_first_turn() -> None:
    """The evaluator replays from the task's initial state; a live environment that was
    never initialized would still score, but every tool result would be wrong."""

    environment = FakeEnvironment()
    task = FakeTask(initial_state=type("S", (), {"initialization_data": {"x": 1}, "initialization_actions": None, "message_history": None})())
    run_episode(
        domain="mock",
        task=task,
        environment=environment,
        user_simulator=FakeUser((AGENT_STOP_TOKEN,)),
        agent_turn=lambda user_message, history: _turn(_plain_assistant("hi")),
        factory=FakeFactory(),
        terminations=FakeTerminations(),
    )
    assert environment.states[0]["initialization_data"] == {"x": 1}


def test_the_user_simulator_never_sees_the_agents_tool_chatter() -> None:
    """tau2's user history drops assistant tool calls; a user that saw them would react
    to the agent's plumbing instead of to the conversation."""

    def agent_turn(user_message, history):
        assert [entry["role"] for entry in history] == ["assistant", "user"]
        return _turn(_plain_assistant("all set"))

    _run(agent_turn, user_replies=("do it", AGENT_STOP_TOKEN))


# -- the hermes binding ----------------------------------------------------------------


class FakeAgent:
    """Stands in for ``AIAgent``: only ``run_conversation``'s return shape matters here."""

    def __init__(self, result) -> None:
        self.result = result
        self.calls: list[tuple[str, list]] = []

    def run_conversation(self, user_message, conversation_history=None):
        self.calls.append((user_message, list(conversation_history or [])))
        return self.result


def _hermes_result(messages, **overrides):
    result = {"messages": messages, "completed": True, "api_calls": 1, "final_response": "ok"}
    result.update(overrides)
    return result


def test_the_turn_returns_only_what_hermes_added_and_never_its_own_nudges() -> None:
    """``run_conversation`` echoes the history it was given plus the user message, so the
    slice has to skip both -- and hermes' synthetic entries are not benchmark messages."""

    from rsimem.hosts.hermes.hermes_tau2_agent import hermes_agent_turn

    history = [{"role": "assistant", "content": "Hi! How can I help you today?"}]
    agent = FakeAgent(
        _hermes_result(
            history
            + [
                {"role": "user", "content": "create a task"},
                {"role": "system", "content": "memory nudge"},
                {"role": "assistant", "content": "working on it"},
                {"role": "user", "content": "recall prefix"},
                {"role": "tool", "tool_call_id": "c1", "content": "{}"},
            ]
        )
    )
    produced = hermes_agent_turn(agent)("create a task", history)
    assert [entry["role"] for entry in produced] == ["assistant", "tool"]
    assert produced[0]["content"] == "working on it"
    assert agent.calls == [("create a task", history)]


def test_a_turn_that_did_not_complete_is_a_loop_error_not_a_short_transcript() -> None:
    """A provider failure must not be scored as an agent that gave up."""

    from rsimem.hosts.hermes.hermes_tau2_agent import hermes_agent_turn

    agent = FakeAgent(_hermes_result([], completed=False, error="HTTP 429"))
    with pytest.raises(Tau2LoopError, match="HTTP 429"):
        hermes_agent_turn(agent)("hello", [])


def test_an_interrupted_turn_is_a_loop_error_too() -> None:
    from rsimem.hosts.hermes.hermes_tau2_agent import hermes_agent_turn

    agent = FakeAgent(_hermes_result([], interrupted=True))
    with pytest.raises(Tau2LoopError, match="interrupted"):
        hermes_agent_turn(agent)("hello", [])


def test_a_turn_that_ends_on_a_tool_result_is_recorded_as_a_harness_failure() -> None:
    """An exhausted iteration budget leaves hermes mid-loop; the user cannot reply to a
    tool result, and tau2's evaluator would replay a conversation that never happened."""

    def agent_turn(user_message, history):
        return _turn(
            _tool_call_entry("create_task", {"title": "x"}, id="c1"),
            {"role": "tool", "tool_call_id": "c1", "content": "{}"},
        )

    executed: list[ExecutedCall] = []

    def recording_turn(user_message, history):
        executed.append(
            ExecutedCall(
                tool_call=ToolCallShape(name="create_task", arguments={"title": "x"}),
                response=FakeMessage(role="tool", content="{}"),
            )
        )
        return agent_turn(user_message, history)

    result = _run(recording_turn, executed=executed)
    assert result.termination_reason == "agent_error"
    assert "instead of a reply" in result.harness_error


# -- the opening turn, and what a failed turn leaves behind ----------------------------


def _task_with_history(*entries) -> FakeTask:
    """A task carrying its own conversation, the way tau2's mock domain encodes one."""

    state = SimpleNamespace(
        initialization_data=None,
        initialization_actions=None,
        message_history=list(entries),
    )
    return FakeTask(id="with-history", initial_state=state)


def test_a_task_with_its_own_history_is_not_greeted_again() -> None:
    """tau2 only opens with the canned greeting when the task has no history.

    Appending it anyway puts a turn the model never saw into the middle of the recorded
    conversation, and the evaluator rebuilds the database from that same trajectory -- so
    the replay would describe a different world than the run produced.
    """

    history = [
        FakeMessage(role="user", content="please create the task"),
        FakeMessage(
            role="assistant",
            tool_calls=[FakeToolCall(id="call_1", name="create_task", arguments={})],
        ),
        FakeMessage(role="tool", content='{"task_id": "task_2"}', id="call_1", requestor="assistant"),
        FakeMessage(role="assistant", content="Done -- anything else?"),
    ]

    def agent_turn(user_message, hermes_history):
        return _turn(_plain_assistant("I have marked it complete."))

    environment = FakeEnvironment()
    result = run_episode(
        domain="mock",
        task=_task_with_history(*history),
        environment=environment,
        user_simulator=FakeUser(("mark task_2 complete", AGENT_STOP_TOKEN)),
        agent_turn=agent_turn,
        factory=FakeFactory(),
        terminations=FakeTerminations(),
    )
    texts = [message.content for message in result.messages]
    assert "Hi! How can I help you today?" not in texts
    assert texts[:4] == [message.content for message in history]
    assert texts[4] == "mark task_2 complete"


def test_a_task_whose_history_does_not_end_with_a_reply_is_refused() -> None:
    """The agent would have to act before the user speaks; this loop does not model that,
    and guessing would record an opening the benchmark never defined."""

    history = [
        FakeMessage(role="user", content="hi"),
        FakeMessage(role="tool", content="{}", id="call_1", requestor="assistant"),
    ]
    with pytest.raises(Tau2LoopError, match="does not end with the agent's reply"):
        run_episode(
            domain="mock",
            task=_task_with_history(*history),
            environment=FakeEnvironment(),
            user_simulator=FakeUser((AGENT_STOP_TOKEN,)),
            agent_turn=lambda user_message, hermes_history: _turn(_plain_assistant("hi")),
            factory=FakeFactory(),
            terminations=FakeTerminations(),
        )


def test_a_turn_that_dies_after_touching_the_benchmark_still_records_what_it_did() -> None:
    """The evaluator rebuilds the database from the trajectory, so a call that changed it
    and is missing from the record makes the replay describe a different world -- which
    ``Environment.set_state`` refuses outright rather than scoring."""

    executed: list[ExecutedCall] = []

    def agent_turn(user_message, hermes_history):
        # the tool runs, and then the turn dies before any transcript exists
        executed.append(
            ExecutedCall(
                tool_call=ToolCallShape(name="create_task", arguments={"title": "x"}),
                response=FakeMessage(role="tool", content='{"task_id": "task_2"}'),
            )
        )
        raise RuntimeError("HTTP 503 from the provider")

    result = _run(agent_turn, executed=executed)
    assert result.termination_reason == "agent_error"
    assert "503" in result.harness_error
    tail = result.messages[-2:]
    assert [message.role for message in tail] == ["assistant", "tool"]
    assert tail[0].tool_calls[0].name == "create_task"
    assert tail[1].id == tail[0].tool_calls[0].id
    assert tail[1].content == '{"task_id": "task_2"}'


def test_a_failed_turn_with_nothing_executed_adds_nothing() -> None:
    result = _run(lambda user_message, hermes_history: (_ for _ in ()).throw(RuntimeError("boom")))
    assert result.termination_reason == "agent_error"
    assert [message.role for message in result.messages] == ["assistant", "user"]


def test_an_assistant_message_with_nothing_in_it_never_enters_the_trajectory() -> None:
    """tau2 asserts on such a message, and the assertion fires somewhere else entirely.

    On telecom an empty assistant entry -- no text, no tool calls -- reached the user
    simulator's history and came back as ``AssertionError: Message must have content or tool
    calls. got AssistantMessage``, from inside tau2, 325 seconds into an episode that had
    looked like a tau2 bug rather than like an empty reply from the agent.
    """

    class _Executed(list):
        pass

    produced = hermes_turn_to_tau2(
        [
            {"role": "assistant", "content": ""},
            {"role": "assistant", "content": "here is your answer"},
        ],
        factory=FakeFactory(),
        executed=_Executed(),
    )
    assert [message.content for message in produced] == ["here is your answer"]


def test_a_turn_that_was_only_empty_is_still_no_message_at_all() -> None:
    """Dropping the empty entry must not turn "the agent said nothing" into "it answered"."""

    def agent_turn(user_message, history):
        return [{"role": "assistant", "content": ""}]

    result = _run(agent_turn)
    assert result.termination_reason == "agent_error"
    assert result.harness_error == "the agent produced no message for this turn"


def test_a_user_who_acts_twice_has_both_batches_executed() -> None:
    """tau2 returns to the user after *every* batch of tool results, not just the first.

    One round only was handled here, so the user's second batch stayed unanswered inside the
    simulator's own history and the user's next turn died at the provider with
    ``No tool output found for function call fc_...`` -- two telecom episodes lost at 112 and
    267 seconds in, recorded as apparatus failures with no hint of what was wrong.
    """

    class TwoBatchUser(FakeUser):
        def __init__(self) -> None:
            super().__init__(replies=())
            self.rounds = 0

        def generate_next_message(self, message, state):
            self.rounds += 1
            self.sent.append(getattr(message, "content", None) or "")
            if self.rounds == 1:
                return FakeMessage(
                    role="user", tool_calls=[FakeToolCall(id="u1", name="act_one", arguments={})]
                ), state
            if self.rounds == 2:
                return FakeMessage(
                    role="user", tool_calls=[FakeToolCall(id="u2", name="act_two", arguments={})]
                ), state
            return FakeMessage(role="user", content=f"done. {AGENT_STOP_TOKEN}"), state

    environment = FakeEnvironment()
    result = run_episode(
        domain="telecom", task=FakeTask(), environment=environment,
        user_simulator=TwoBatchUser(), agent_turn=lambda *_: _turn(_plain_assistant("ok")),
        factory=FakeFactory(), terminations=FakeTerminations(),
    )

    assert [call.name for call in environment.calls] == ["act_one", "act_two"]
    assert [message.id for message in result.messages if message.role == "tool"] == ["u1", "u2"]
    assert result.termination_reason == "user_stop"


def test_a_whitespace_only_reply_is_empty_too() -> None:
    """tau2 strips before deciding whether a message says anything; truthiness does not.

    The first version of this guard tested ``if content``, so a reply of ``" "`` became an
    AssistantMessage that tau2's own validation rejects -- and a telecom episode died at 103
    seconds with the assertion surfacing inside the user simulator, nowhere near the cause.
    """

    class _Executed(list):
        pass

    produced = hermes_turn_to_tau2(
        [
            {"role": "assistant", "content": "   \n "},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "function": {"name": "noop", "arguments": "{}"}}
            ]},
        ],
        factory=FakeFactory(),
        executed=_Executed(),
    )
    # One assistant message plus the errored tool result for the call that never reached tau2:
    # what matters is that the whitespace reply is not the first of them.
    assert [message.role for message in produced] == ["assistant", "tool"]
    assert produced[0].tool_calls and produced[0].content is None
