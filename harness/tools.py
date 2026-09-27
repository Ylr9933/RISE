"""Tool definitions the agent is shown, and the action vocabulary it may emit.

Kept as data rather than prose inside the prompt so that a PRODUCT-layer edit can change
the tool set without changing code. That is the point of this file being in the editable
tree: the search role writes text, so the parts of the harness it can meaningfully change
have to be text.

Four actions is deliberate. A terminal agent's whole interface is "run something, read
something, write something, stop", and every action beyond those four is a way for a
failure to be ambiguous about which capability was missing.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Action:
    """One thing the agent asked to do, after parsing."""

    kind: str
    command: str = ""
    content: str = ""
    thought: str = ""

    @property
    def is_terminal(self) -> bool:
        return self.kind == "done"


#: The vocabulary. `done` is not described to the model as a tool because it is not one:
#: it ends the episode.
ACTIONS: tuple[str, ...] = ("exec", "write", "read", "done")


#: What each action needs, checked before anything is executed. A missing argument is the
#: most common malformed turn, and catching it here produces a specific complaint the model
#: can act on instead of a shell error it will misread.
REQUIRED_ARGS: dict[str, tuple[str, ...]] = {
    "exec": ("command",),
    "write": ("command", "content"),
    "read": ("command",),
    "done": (),
}


TOOL_SPECS: tuple[dict, ...] = (
    {
        "name": "exec",
        "description": "Run a shell command in the container with bash -lc. Returns "
                       "stdout, stderr and the exit code.",
        "argument": "command",
        "example": {"action": "exec", "command": "python -m pytest -x -q"},
    },
    {
        "name": "read",
        "description": "Print a file's contents. Use this rather than guessing what a "
                       "file contains.",
        "argument": "command",
        "example": {"action": "read", "command": "/app/solution.py"},
    },
    {
        "name": "write",
        "description": "Write content to a path, replacing the file. Parent directories "
                       "are created.",
        "argument": "command",
        "example": {"action": "write", "command": "/app/solution.py",
                    "content": "def solve():\n    return 42\n"},
    },
    {
        "name": "done",
        "description": "Finish the episode. Only after the task's tests pass.",
        "argument": None,
        "example": {"action": "done", "thought": "tests pass"},
    },
)


def describe() -> str:
    """The tool block appended to the system prompt.

    Rendered from TOOL_SPECS rather than written out twice, so an edit to the specs cannot
    leave the prompt describing a tool the parser does not accept.
    """
    lines = ["## Tools", ""]
    for spec in TOOL_SPECS:
        lines.append(f"- **{spec['name']}** — {spec['description']}")
        lines.append(f"  ```json\n  {_json(spec['example'])}\n  ```")
    return "\n".join(lines)


def _json(obj: dict) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False)
