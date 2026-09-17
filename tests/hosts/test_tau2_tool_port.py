"""The hermes x tau2 tool port: schema shape, forwarding, and argument filtering.

The port is small but two of its failures are quiet, which is why both are pinned here.
A wrongly shaped handler is swallowed by hermes' registry into an ``{"error": ...}``
tool result, so the model just sees a failed tool.  And an unfiltered argument reaches
tau2's toolkit as an unexpected keyword -- a ``create_task`` failing with "got an
unexpected keyword argument 'task_id'" looks like a benchmark bug, not a port bug.

These tests need neither tau2 nor hermes: the port takes its environment structurally
and forwards a local call shape, so a fake is enough to exercise all of it -- which is
also why it can live in the main suite rather than only in the tau2 venv.
"""

from __future__ import annotations

from typing import Any, Mapping

import pytest

from rsimem.hosts.hermes.hermes_tau2_toolset import (
    Tau2ToolPortError,
    _forwarder,
    declared_parameters,
    forward_tool_call,
)


class _Tool:
    """Stands in for tau2's ``Tool``: a name and an OpenAI function schema."""

    def __init__(self, name: str, parameters: dict, description: str = "") -> None:
        self.name = name
        self._parameters = parameters
        self._description = description

    @property
    def openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self._description,
                "parameters": self._parameters,
            },
        }


class _Response:
    def __init__(self, content: str | None) -> None:
        self.content = content


class _Environment:
    def __init__(self, tools: list[_Tool], content: str | None = '{"ok": true}') -> None:
        self._tools = tools
        self._content = content
        self.calls: list[Any] = []

    def get_tools(self) -> list[_Tool]:
        return list(self._tools)

    def get_response(self, message: Any) -> _Response:
        self.calls.append(message)
        return _Response(self._content)


_PARAMETERS = {
    "type": "object",
    "properties": {"user_id": {"type": "string"}, "title": {"type": "string"}},
    "required": ["user_id", "title"],
}
#: What hermes registers: the inner dict of tau2's ``{"type": "function", "function": …}``.
_FUNCTION_SCHEMA = {
    "name": "create_task",
    "description": "Create a task.",
    "parameters": _PARAMETERS,
}


# -- the schema shape ----------------------------------------------------------


def test_declared_parameters_reads_the_function_schema() -> None:
    assert declared_parameters(_FUNCTION_SCHEMA) == frozenset({"user_id", "title"})
    # An absent or malformed parameters object yields the empty set, which drops every
    # argument rather than forwarding something tau2 would reject.
    assert declared_parameters({}) == frozenset()
    assert declared_parameters({"parameters": None}) == frozenset()
    assert declared_parameters({"parameters": {"properties": None}}) == frozenset()


def test_a_registered_tool_gets_the_inner_function_schema() -> None:
    """hermes wraps ``{"type": "function", "function": entry.schema}``, so the inner
    dict -- not tau2's outer wrapper -- is what must be registered."""

    tool = _Tool("create_task", _PARAMETERS, description="Create a task.")
    inner = tool.openai_schema["function"]
    assert inner["name"] == "create_task"
    assert inner["parameters"] == _PARAMETERS
    assert inner["description"] == "Create a task."


# -- forwarding ----------------------------------------------------------------


def test_forwarding_builds_a_tau2_tool_call_and_returns_the_content() -> None:
    environment = _Environment([_Tool("create_task", _PARAMETERS)])
    result = forward_tool_call(environment, "create_task", {"user_id": "u1", "title": "t"})
    assert result == '{"ok": true}'
    call = environment.calls[0]
    assert call.name == "create_task"
    assert call.arguments == {"user_id": "u1", "title": "t"}
    assert call.requestor == "assistant"


def test_an_empty_tool_result_is_reported_as_explicit_null() -> None:
    """An empty string would read as "the tool said nothing happened"."""

    environment = _Environment([_Tool("noop", _PARAMETERS)], content=None)
    assert forward_tool_call(environment, "noop", {}) == '{"result": null}'


def test_forwarding_requires_an_environment_that_can_respond() -> None:
    with pytest.raises(AttributeError):
        forward_tool_call(object(), "create_task", {})


# -- argument filtering: the failure that looks like a benchmark bug -----------


def test_bookkeeping_kwargs_never_reach_the_benchmark_tool() -> None:
    """hermes passes ``task_id`` and friends; tau2's toolkit rejects unknown keywords."""

    environment = _Environment([_Tool("create_task", _PARAMETERS)])
    handler = _forwarder(environment, "create_task", declared_parameters(_FUNCTION_SCHEMA))
    handler(
        {"user_id": "u1", "title": "t"},
        task_id="hermes-session-task",
        session_id="s1",
        __internal__="dropped",
    )
    assert environment.calls[0].arguments == {"user_id": "u1", "title": "t"}


def test_a_model_invented_argument_is_dropped_too() -> None:
    environment = _Environment([_Tool("create_task", _PARAMETERS)])
    handler = _forwarder(environment, "create_task", declared_parameters(_FUNCTION_SCHEMA))
    handler({"user_id": "u1", "title": "t", "priority": "high"})
    assert environment.calls[0].arguments == {"user_id": "u1", "title": "t"}


def test_the_models_argument_wins_over_a_keyword_of_the_same_name() -> None:
    """This assertion used to be the other way round, and that was the bug.

    hermes calls handlers as ``handler(args, task_id=<session uuid>, ...)``: the keyword
    is host context, ``args`` is the model's tool input.  Letting the keyword win meant any
    tau2 tool declaring ``task_id`` silently received a session UUID instead.
    """

    environment = _Environment([_Tool("create_task", _PARAMETERS)])
    handler = _forwarder(environment, "create_task", declared_parameters(_FUNCTION_SCHEMA))
    handler({"user_id": "from-args", "title": "t"}, user_id="from-kwargs")
    assert environment.calls[0].arguments["user_id"] == "from-args"


def test_a_non_mapping_positional_argument_is_refused() -> None:
    environment = _Environment([_Tool("create_task", _PARAMETERS)])
    handler = _forwarder(environment, "create_task", declared_parameters(_FUNCTION_SCHEMA))
    with pytest.raises(Tau2ToolPortError, match="must be a mapping"):
        handler("not-a-mapping")


def test_an_optional_parameter_the_schema_declares_is_kept() -> None:
    schema = {
        "name": "create_task",
        "description": "Create a task.",
        "parameters": {
            "type": "object",
            "properties": {"user_id": {"type": "string"}, "description": {"type": "string"}},
        },
    }
    environment = _Environment([_Tool("create_task", schema["parameters"])])
    handler = _forwarder(environment, "create_task", declared_parameters(schema))
    handler({"user_id": "u1", "description": None})
    assert environment.calls[0].arguments == {"user_id": "u1", "description": None}


def test_host_bookkeeping_never_overrides_the_models_own_argument() -> None:
    """hermes passes ``task_id`` (its session UUID) as a handler keyword.

    A tau2 tool may declare a parameter with that same name -- mock's
    ``update_task_status(task_id=...)`` does -- and letting the keyword win replaced the
    model's ``"task_2"`` with a session UUID.  The benchmark then answered "Task <uuid>
    not found" and the agent looked incompetent for a bug in the port.
    """

    parameters = {
        "type": "object",
        "properties": {"task_id": {"type": "string"}, "status": {"type": "string"}},
        "required": ["task_id", "status"],
    }
    schema = {"name": "update_task_status", "description": "Update.", "parameters": parameters}
    environment = _Environment([_Tool("update_task_status", parameters)])
    handler = _forwarder(environment, "update_task_status", declared_parameters(schema))

    handler(
        {"task_id": "task_2", "status": "completed"},
        task_id="9f1c-session-uuid",
        user_task="something",
        honcho_manager=object(),
        honcho_session_key="key",
    )
    assert environment.calls[0].arguments == {"task_id": "task_2", "status": "completed"}


def test_an_argument_the_model_omits_is_not_invented_from_host_context() -> None:
    """Only the model's arguments are forwarded, so a missing one stays missing.

    Filling ``task_id`` from hermes' session UUID would send a value the benchmark cannot
    resolve, which reads as a hallucinated id rather than as an omission.
    """

    parameters = {
        "type": "object",
        "properties": {"task_id": {"type": "string"}, "status": {"type": "string"}},
    }
    schema = {"name": "update_task_status", "description": "Update.", "parameters": parameters}
    environment = _Environment([_Tool("update_task_status", parameters)])
    handler = _forwarder(environment, "update_task_status", declared_parameters(schema))

    handler({"status": "completed"}, task_id="9f1c-session-uuid")
    assert environment.calls[0].arguments == {"status": "completed"}
