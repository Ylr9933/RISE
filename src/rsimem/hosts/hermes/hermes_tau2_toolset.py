"""hermes x tau2 pair glue: expose tau2's domain tools as a hermes toolset.

This file is one of the few places allowed to know two concrete slots at once.  The
layering is ``benchmark x host x method``, each internally swappable and otherwise
independent, so ``hosts/<host>/`` may import the neutral core and its own host, and a
*registered* pair bridge is where a host and one benchmark meet.  Naming it after the
pair (``hermes_past_bridge.py``, ``hermes_tau2_toolset.py``) is what keeps the
exception visible; the architecture test enforces that the list cannot grow silently.

The work itself is mechanical: hermes keeps driving its own loop, and every tool call
it makes is forwarded into tau2's `Environment`, so the benchmark's database is the
thing that actually changes and tau2 remains the judge of the outcome.

The two sides line up almost exactly, which is why this is a port and not a rewrite:

* tau2's ``Tool.openai_schema`` is ``{"type": "function", "function": {...}}`` and
  hermes' ``ToolRegistry`` wraps each registration as
  ``{"type": "function", "function": entry.schema}`` -- so the inner dict is what gets
  registered, and nothing is translated;
* tau2 executes through ``Environment.get_response(ToolCall) -> ToolMessage``, so a
  forwarder only has to build the call and hand back the content string hermes expects.

What this module deliberately does **not** do is own the conversation: tool-call ids,
message assembly, the user simulator and termination belong to the run loop, because
those are the parts that must match tau2's own semantics exactly (a wrong
``termination_reason`` silently scores zero).
"""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping, Protocol, Sequence

#: The toolset name hermes sees.  A custom toolset is created under this name so a run
#: can select exactly the benchmark's tools and nothing else -- which is also how the
#: no-memory arm is expressed (no hermes memory tool in the enabled set).
DEFAULT_TOOLSET = "tau2_domain"


class Tau2ToolPortError(RuntimeError):
    """The port cannot be built, or a tool call cannot be forwarded."""


class _Tool(Protocol):  # pragma: no cover - structural typing only
    name: str

    @property
    def openai_schema(self) -> Mapping[str, Any]: ...


class _Environment(Protocol):  # pragma: no cover - structural typing only
    def get_tools(self) -> Sequence[_Tool]: ...

    def get_response(self, message: Any) -> Any: ...


def _function_schema(tool: _Tool) -> dict[str, Any]:
    """The inner ``function`` dict hermes registers, taken from tau2's own schema."""

    schema = tool.openai_schema
    if not isinstance(schema, Mapping):
        raise Tau2ToolPortError(f"tool {tool.name!r} has no mapping schema")
    inner = schema.get("function")
    if not isinstance(inner, Mapping):
        raise Tau2ToolPortError(
            f"tool {tool.name!r} schema is not an OpenAI function schema"
        )
    name = str(inner.get("name") or "").strip()
    if not name:
        raise Tau2ToolPortError(f"tool {tool.name!r} schema carries no name")
    parameters = inner.get("parameters")
    if not isinstance(parameters, Mapping):
        raise Tau2ToolPortError(f"tool {name!r} schema carries no parameters object")
    return {
        "name": name,
        "description": str(inner.get("description") or "") or name,
        "parameters": dict(parameters),
    }


def forward_tool_call(environment: _Environment, name: str, arguments: Mapping[str, Any]) -> str:
    """Execute one tool call in tau2's environment and return what hermes should see.

    ``ToolMessage.content`` is ``str | None``; an empty result is reported as an explicit
    ``null`` payload rather than an empty string, so a model cannot mistake "the tool
    returned nothing" for "the tool said nothing happened".
    """

    from tau2.data_model.message import ToolCall  # imported lazily: tau2 is optional

    call = ToolCall(id="", name=name, arguments=dict(arguments), requestor="assistant")
    response = environment.get_response(call)
    content = getattr(response, "content", None)
    if content is None:
        return json.dumps({"result": None}, ensure_ascii=True)
    return str(content)


def register_tau2_toolset(
    environment: _Environment,
    *,
    toolset_name: str = DEFAULT_TOOLSET,
    description: str | None = None,
) -> tuple[str, ...]:
    """Register every tool the environment exposes into hermes, and return their names.

    Registering is idempotent by name: re-running it for a second task of the same
    domain overwrites the forwarder with one bound to the new environment, which is what
    a per-episode environment requires.
    """

    from tools.registry import registry  # hermes owns this registry
    from toolsets import create_custom_toolset

    tools = tuple(environment.get_tools())
    if not tools:
        raise Tau2ToolPortError("the tau2 environment exposes no tools")

    names: list[str] = []
    for tool in tools:
        schema = _function_schema(tool)
        name = schema["name"]
        registry.register(
            name=name,
            toolset=toolset_name,
            schema=schema,
            handler=_forwarder(environment, name),
            description=schema["description"],
        )
        names.append(name)
    if len(set(names)) != len(names):
        raise Tau2ToolPortError(f"duplicate tool names in the environment: {names}")

    create_custom_toolset(
        toolset_name,
        description or f"tau2-Bench domain tools ({len(names)} tools)",
        tools=names,
    )
    return tuple(names)


def _forwarder(environment: _Environment, name: str) -> Callable[..., str]:
    """A hermes handler: ``handler(args, **kwargs)`` is the registry's calling shape.

    Getting this wrong is quiet rather than loud -- the registry catches every handler
    exception and returns it as a ``{"error": ...}`` tool *result*, so the model simply
    sees a failed tool -- which is why the shape is stated here and asserted in tests.
    """

    def call(args: Mapping[str, Any] | None = None, **kwargs: Any) -> str:
        arguments: dict[str, Any] = {}
        if isinstance(args, Mapping):
            arguments.update(args)
        elif args is not None:
            raise Tau2ToolPortError(
                f"tool {name!r} arguments must be a mapping, got {type(args).__name__}"
            )
        # hermes may pass its own bookkeeping keys; only the model's arguments belong
        # to the benchmark tool.
        arguments.update(
            {key: value for key, value in kwargs.items() if not key.startswith("__")}
        )
        return forward_tool_call(environment, name, arguments)

    call.__name__ = f"tau2_{name}"
    return call


__all__ = [
    "DEFAULT_TOOLSET",
    "Tau2ToolPortError",
    "forward_tool_call",
    "register_tau2_toolset",
]
