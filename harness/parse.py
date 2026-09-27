"""Turning a model reply into an action, and a tool result into the next turn's input.

Two rules run through this file, and both come from failures that are quiet rather than
loud:

**An unparseable reply is a turn, not an exception.** A model that emits prose around its
object, or an object missing an argument, has to be answered with a specific complaint it
can act on. Raising ends the episode and scores zero for a reason that has nothing to do
with the task.

**A truncated observation must say it was truncated.** Tool output that is silently cut
looks to the model like a complete answer, and it will reason confidently from half a file.
The marker is part of the observation rather than a separate note, because the model reads
the observation and not the notes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from harness.tools import ACTIONS, REQUIRED_ARGS, Action

#: Characters of tool output kept per turn. Chosen so a full task instruction and a test
#: failure both survive: the failures that matter are at the end of pytest output, so the
#: tail is kept and the head is dropped, which is the opposite of the usual default.
OBSERVATION_LIMIT = 2500
TAIL_KEPT = 1800
HEAD_KEPT = OBSERVATION_LIMIT - TAIL_KEPT


@dataclass(frozen=True)
class Parsed:
    """Either an action or a complaint that can be sent back to the model."""

    action: Action | None
    complaint: str | None = None

    @property
    def ok(self) -> bool:
        return self.action is not None


def first_object(text: str) -> dict | None:
    """The first JSON object in a reply, or None.

    Scans for the first `{` and tries to decode from each subsequent candidate position
    rather than trusting the first brace, because a model that writes "looking at step[1]"
    before its object has a bracket that is not the start of anything. Decoding from every
    candidate is what makes the difference between recovering that reply and returning two
    characters of it.
    """
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def parse(reply: str) -> Parsed:
    """A reply into an action, or into the complaint to send back."""
    obj = first_object(reply)
    if obj is None:
        return Parsed(None, "Your reply did not contain a JSON object. Reply with one "
                            "object and nothing else.")
    kind = obj.get("action")
    if kind not in ACTIONS:
        return Parsed(None, f"{kind!r} is not an action. Use one of {list(ACTIONS)}.")
    for argument in REQUIRED_ARGS[kind]:
        if not str(obj.get(argument, "")).strip():
            return Parsed(None, f"action {kind!r} needs a non-empty {argument!r}.")
    return Parsed(Action(kind=kind, command=str(obj.get("command", "")),
                         content=str(obj.get("content", "")),
                         thought=str(obj.get("thought", ""))))


def observe(output: str, *, limit: int = OBSERVATION_LIMIT) -> str:
    """Tool output as the model will see it, with truncation made explicit."""
    if len(output) <= limit:
        return output
    head = output[:HEAD_KEPT]
    tail = output[-TAIL_KEPT:]
    dropped = len(output) - len(head) - len(tail)
    return (f"{head}\n\n[... {dropped} characters dropped from the middle; the tail "
            f"follows ...]\n\n{tail}")


def problem_turn(complaint: str) -> str:
    """A complaint formatted as the user turn that follows a malformed reply."""
    return (f"Your last reply could not be used: {complaint}\n\n"
            "Reply with a single JSON object.")


def result_turn(action: Action, exit_code: int | None, stdout: str, stderr: str) -> str:
    """A tool result formatted as the user turn that follows it.

    The exit code is stated before the output because a model reading a wall of text
    otherwise has to infer success from the content, and it infers wrong on output that
    looks like an error but exited zero.
    """
    parts = [f"action: {action.kind}"]
    if exit_code is not None:
        parts.append(f"exit code: {exit_code}")
    if stdout.strip():
        parts.append(f"stdout:\n{stdout}")
    if stderr.strip():
        parts.append(f"stderr:\n{stderr}")
    if not stdout.strip() and not stderr.strip():
        parts.append("(no output)")
    return "\n".join(parts)
