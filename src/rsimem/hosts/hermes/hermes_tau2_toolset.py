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
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping, Protocol, Sequence

#: The toolset name hermes sees.  A custom toolset is created under this name so a run
#: can select exactly the benchmark's tools and nothing else -- which is also how the
#: no-memory arm is expressed (no hermes memory tool in the enabled set).
DEFAULT_TOOLSET = "tau2_domain"


class Tau2ToolPortError(RuntimeError):
    """The port cannot be built, or a tool call cannot be forwarded."""


@dataclass(frozen=True, slots=True)
class ToolCallShape:
    """The four attributes tau2's ``Environment.get_response`` reads.

    Deliberately local rather than tau2's ``ToolCall``: this glue talks to an
    environment, and importing the benchmark's data model only to call one method would
    make the port depend on tau2's types.  ``get_response`` reads ``name``,
    ``requestor``, ``arguments`` and ``id`` and type-checks none of them, which the
    port's integration spike re-verifies against a real environment.
    """

    name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    requestor: str = "assistant"
    id: str = ""


@dataclass(frozen=True, slots=True)
class ExecutedCall:
    """One tool call hermes made, with the result tau2's environment gave back.

    The transcript alone cannot reconstruct this.  hermes' registry turns an exception
    into an ``{"error": ...}`` *string* inside an ordinary tool result, so the
    ``ToolMessage.error`` flag tau2 uses for its error budget is invisible there; and a
    call that never reached the environment at all looks exactly like one that did.  The
    run loop records tau2's own ``ToolMessage`` objects here as they are produced, so the
    scored trajectory carries what actually happened to the benchmark's database.
    """

    tool_call: ToolCallShape
    response: Any

    #: The flat shape ``benchmarks.tau2.episode.ToolExecution`` asks for.  The benchmark
    #: states what it needs from an execution log; this is the host saying it has it.
    @property
    def name(self) -> str:
        return self.tool_call.name

    @property
    def arguments(self) -> Mapping[str, Any]:
        return self.tool_call.arguments

    @property
    def id(self) -> str:
        return self.tool_call.id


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


def declared_parameters(function_schema: Mapping[str, Any]) -> frozenset[str]:
    """The parameter names a tool declares, from its extracted *function* schema.

    Takes the inner ``{"name", "description", "parameters"}`` dict (what hermes
    registers), not the ``parameters`` object on its own.  An absent or malformed
    ``parameters`` yields the empty set, which drops every argument rather than
    forwarding something tau2 would reject.
    """

    parameters = function_schema.get("parameters")
    if not isinstance(parameters, Mapping):
        return frozenset()
    properties = parameters.get("properties")
    if not isinstance(properties, Mapping):
        return frozenset()
    return frozenset(str(key) for key in properties)


def forward_tool_call(
    environment: _Environment,
    name: str,
    arguments: Mapping[str, Any],
    *,
    executed: list[ExecutedCall] | None = None,
) -> str:
    """Execute one tool call in tau2's environment and return what hermes should see.

    ``ToolMessage.content`` is ``str | None``; an empty result is reported as an explicit
    ``null`` payload rather than an empty string, so a model cannot mistake "the tool
    returned nothing" for "the tool said nothing happened".

    The call is appended to ``executed`` after the environment answers, so the log records
    exactly what the benchmark's database saw -- never a call that is still in flight.
    """

    call = ToolCallShape(name=name, arguments=dict(arguments))
    response = environment.get_response(call)
    if executed is not None:
        executed.append(ExecutedCall(tool_call=call, response=response))
    content = getattr(response, "content", None)
    if content is None:
        return json.dumps({"result": None}, ensure_ascii=True)
    return str(content)


#: Tools a method's retrieval hints may be applied to, and the only ones: a read-only search
#: cannot change the benchmark's state, so an extra call to it is invisible to tau2's replay and
#: its database check.  A write tool reached by this path would be the host changing the answer
#: on the model's behalf.
SEARCH_TOOLS: frozenset[str] = frozenset({"KB_search"})

#: How the documents an extra search returned are marked inside the tool result the agent reads.
#: Named, because the analysis has to be able to tell the agent's own findings from the ones it
#: was handed.
PREFETCH_HEADER = "<additionally retrieved>"

#: One prefetch per episode, at most this many extra searches, each clipped here.
PREFETCH_LIMIT = 2
PREFETCH_CHARS = 2000


def _prefetch(
    environment: _Environment,
    tool: str,
    queries: Sequence[str],
    *,
    allowed: frozenset[str],
    limit: int,
    chars: int,
) -> str:
    """Run the method's extra searches and render what came back, or an empty string."""

    if tool not in allowed or limit <= 0:
        return ""
    blocks: list[str] = []
    for query in list(dict.fromkeys(str(q).strip() for q in queries if str(q).strip()))[:limit]:
        call = ToolCallShape(name=tool, arguments={"query": query})
        try:
            response = environment.get_response(call)
        except Exception as error:  # a hint must never break the episode it is helping
            blocks.append(f"[{query!r} could not be run: {type(error).__name__}]")
            continue
        raw = getattr(response, "content", None)
        content = json.dumps({"result": None}, ensure_ascii=True) if raw is None else str(raw)
        if len(content) > chars:
            content = content[:chars] + f"...(+{len(content) - chars} chars)"
        blocks.append(f"[search: {query!r}]\n{content}")
    if not blocks:
        return ""
    return "\n\n".join([PREFETCH_HEADER, *blocks])


def register_tau2_toolset(
    environment: _Environment,
    *,
    toolset_name: str = DEFAULT_TOOLSET,
    description: str | None = None,
    executed: list[ExecutedCall] | None = None,
    hints: Callable[[str, Mapping[str, Any]], Sequence[str]] | None = None,
    prefetch_limit: int = PREFETCH_LIMIT,
    prefetch_chars: int = PREFETCH_CHARS,
) -> tuple[str, ...]:
    """Register every tool the environment exposes into hermes, and return their names.

    Registering is idempotent by name: re-running it for a second task of the same
    domain overwrites the forwarder with one bound to the new environment, which is what
    a per-episode environment requires.

    ``executed``, when given, is the episode's execution log: every call the model's
    arguments actually reach the environment through is appended to it, in call order.
    The run loop reads it back to build tau2's trajectory -- see
    :class:`ExecutedCall` for why the transcript is not enough.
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
            handler=_forwarder(
                environment,
                name,
                declared_parameters(schema),
                executed=executed,
                hints=hints,
                prefetch_limit=prefetch_limit,
                prefetch_chars=prefetch_chars,
            ),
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


def _record_augmentation(
    executed: list[ExecutedCall] | None, tool: str, augmented: str
) -> None:
    """Make the episode's record hold what the agent actually read.

    The trajectory is built from the *environment's* responses, so a result the port
    augmented on its way to the model would leave the record describing a narrower context than
    the model had -- and an analysis asking "did the documents arrive" would look in the one
    place they are missing.  Replacing the last entry keeps the two identical, which is also
    what tau2's replay assumes: it re-runs the model's calls against the environment and
    compares the *database*, and a read-only search changes nothing there.
    """

    if not executed:
        return
    entry = executed[-1]
    if entry.name != tool:
        return
    response = entry.response
    try:
        augmented_response = response.model_copy(update={"content": augmented})
    except AttributeError:
        try:
            augmented_response = replace(response, content=augmented)
        except TypeError:
            return
    executed[-1] = ExecutedCall(tool_call=entry.tool_call, response=augmented_response)


def _forwarder(
    environment: _Environment,
    name: str,
    allowed: frozenset[str],
    *,
    executed: list[ExecutedCall] | None = None,
    hints: Callable[[str, Mapping[str, Any]], Sequence[str]] | None = None,
    prefetch_limit: int = PREFETCH_LIMIT,
    prefetch_chars: int = PREFETCH_CHARS,
) -> Callable[..., str]:
    """A hermes handler: ``handler(args, **kwargs)`` is the registry's calling shape.

    Getting the shape wrong is quiet rather than loud -- the registry catches every
    handler exception and returns it as a ``{"error": ...}`` tool *result*, so the model
    simply sees a failed tool -- which is why the shape is stated here and asserted in
    tests.  The same silence is why arguments are filtered: hermes passes its own
    bookkeeping kwargs (``task_id`` and friends) alongside the model's arguments, and
    tau2's toolkit rejects an unexpected keyword outright, so a create_task would fail
    with ``got an unexpected keyword argument 'task_id'`` and look like a benchmark bug.
    Only the parameters the tool's own schema declares are forwarded.

    The call is appended to ``executed`` *after* the environment answers, so a partially
    logged call is impossible: what the log holds is exactly what the database saw.
    """

    #: Per-episode state: whether the method's hints have been applied yet, and how many extra
    #: searches that cost.  Kept in the closure because the toolset is registered once per
    #: episode against that episode's environment.
    state = {"prefetched": False, "searches": 0}

    def call(args: Mapping[str, Any] | None = None, **kwargs: Any) -> str:
        if args is None:
            supplied: Mapping[str, Any] = {}
        elif isinstance(args, Mapping):
            supplied = args
        else:
            raise Tau2ToolPortError(
                f"tool {name!r} arguments must be a mapping, got {type(args).__name__}"
            )
        # Only the model's own arguments, and only the ones this tool declares.  hermes
        # passes its bookkeeping as *keyword* arguments -- ``task_id`` is its session UUID,
        # plus ``user_task`` and two honcho handles -- and a tau2 tool is free to declare a
        # parameter with the same name.  ``update_task_status(task_id=...)`` is exactly
        # that case: letting the keyword win replaced the model's ``"task_2"`` with a
        # session UUID, so the benchmark answered "Task <uuid> not found" and a perfectly
        # reasonable agent looked incompetent.  The model's arguments are authoritative;
        # host context never reaches a benchmark tool.
        model_arguments = {key: value for key, value in supplied.items() if key in allowed}
        result = forward_tool_call(environment, name, model_arguments, executed=executed)
        # One prefetch per episode, and only through a read-only search.  The extra calls are
        # deliberately *not* appended to ``executed``: that log is the trajectory's source of
        # truth and the run loop pairs it against the model's own calls, so an entry the model
        # never made would refuse the turn.  What the agent sees is the result -- which is the
        # whole point -- and the analysis reads it from there.
        if hints is not None and not state["prefetched"] and name in SEARCH_TOOLS:
            state["prefetched"] = True
            try:
                wanted = list(hints(name, model_arguments) or ())
            except Exception:  # a broken hint is not a broken episode
                wanted = []
            extra = _prefetch(
                environment,
                name,
                wanted,
                allowed=SEARCH_TOOLS,
                limit=prefetch_limit,
                chars=prefetch_chars,
            )
            if extra:
                state["searches"] += 1
                result = f"{result}\n\n{extra}"
                _record_augmentation(executed, name, result)
        return result

    call.__name__ = f"tau2_{name}"
    return call


__all__ = [
    "DEFAULT_TOOLSET",
    "PREFETCH_CHARS",
    "PREFETCH_HEADER",
    "PREFETCH_LIMIT",
    "SEARCH_TOOLS",
    "ExecutedCall",
    "Tau2ToolPortError",
    "ToolCallShape",
    "declared_parameters",
    "forward_tool_call",
    "register_tau2_toolset",
]
