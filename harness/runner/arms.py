"""Applying edits under an arm, and the canonicalisation that makes the arm a boundary.

## Why this is not just a membership test

`probe.layers.editable` answers "is this path in the arm's layer", which is necessary and
nowhere near sufficient. A path is a *request*, and the request can be spelled many ways
that all denote a forbidden file:

    proposer/history.py                      the name, refused directly
    ./proposer/history.py                    harmless-looking, same file
    harness/../proposer/history.py           traversal, same file
    harness/link.py  (a symlink)             a different name for the same file
    harness/linkdir/history.py               a directory symlink, same file
    /abs/path/to/proposer/history.py         absolute, same file
    proposer/./history.py                    same file again
    PROPOSER/history.py                      a case-insensitive filesystem's same file

So the check happens **after** canonicalisation and on the *resolved* target, and it
happens on every write rather than at the start of a round. A boundary checked once is a
boundary the second write can walk around.

## Why the editable root is real and not conceptual

The root is a real directory on disk and the check is a `realpath` containment test against
it. That is what closes the symlink and traversal routes at the same time: after
canonicalisation there is no spelling left that resolves outside the root or into a
forbidden layer, because the answer is computed from the file the path denotes rather than
from the string someone wrote.

The residual case is a path whose parent does not exist yet -- `os.path.realpath` resolves
what it can and leaves the rest, which is correct here, because a write to a file in a
forbidden directory still canonicalises its existing ancestors.

## What this file refuses to do

It does not decide whether an edit is *good*. Acceptance is a separate step reading a score
the platform produced, and keeping the two apart is what stops a plausible-looking diff from
also being the thing that judges itself.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from rise.probe.layers import Arm, Layer, editable, layer_of


class Refused(PermissionError):
    """An edit the arm does not permit. Distinct from a failed edit."""


@dataclass(frozen=True)
class Edit:
    """One proposed change: a path relative to the root, and the content to put there."""

    path: str
    content: str

    @property
    def digest(self) -> str:
        return hashlib.sha256(
            f"{self.path}\0{self.content}".encode()).hexdigest()[:12]


@dataclass
class Applied:
    """What happened to one edit, kept so a round can be reconstructed from its record."""

    edit: Edit
    applied: bool
    reason: str = ""

    def as_dict(self) -> dict:
        return {"path": self.edit.path, "digest": self.edit.digest,
                "applied": self.applied, "reason": self.reason}


def canonical(root: Path, path: str) -> Path:
    """The file a requested path denotes, with every spelling resolved.

    `realpath` rather than `abspath` because the interesting case is the symlink: a link
    created inside an editable directory that points at the generator is a *different name*
    for a forbidden file, and only resolution catches it.
    """
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = root / candidate
    return Path(os.path.realpath(candidate))


def refusal_reason(arm: Arm, root: Path, path: str) -> str | None:
    """Why this arm may not write this path, or None.

    Ordered from the outside in, so the message names the first thing that is wrong rather
    than the last: a path outside the root that also lands in a forbidden layer is reported
    as outside the root, because that is the fact that explains it.
    """
    resolved_root = Path(os.path.realpath(root))
    target = canonical(root, path)

    if not _within(target, resolved_root):
        return (f"{path} resolves to {target}, outside the editable root "
                f"{resolved_root}")
    if target == resolved_root:
        return f"{path} resolves to the editable root itself"

    relative = target.relative_to(resolved_root).as_posix()
    if not editable(arm, relative):
        layer = layer_of(relative)
        if layer is None:
            return f"{relative} belongs to no declared layer, and an unclaimed path is not editable"
        return (f"{relative} is a {layer.value} path and {arm.value} may not write "
                f"{layer.value} paths")
    return None


def apply_edit(arm: Arm, root: Path, edit: Edit) -> Applied:
    """Write one edit if the arm permits it, else refuse with the reason.

    Reported rather than raised because a refused edit is an ordinary event in a search loop
    -- a proposer that reaches outside its layer is doing what a proposer does -- and the
    record of *which* path was refused is what makes the arm's boundary auditable after the
    run rather than only during it.
    """
    reason = refusal_reason(arm, root, edit.path)
    if reason:
        return Applied(edit, False, reason)
    target = canonical(root, edit.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(edit.content)
    return Applied(edit, True, f"written, {len(edit.content)} characters")


def _within(target: Path, root: Path) -> bool:
    try:
        target.relative_to(root)
    except ValueError:
        return False
    return True


@dataclass
class Tree:
    """A working copy the arms edit, with the boundary enforced on every write."""

    root: Path
    applied: list[Applied] = field(default_factory=list)

    def write(self, arm: Arm, edit: Edit) -> Applied:
        result = apply_edit(arm, self.root, edit)
        self.applied.append(result)
        return result

    def read(self, path: str) -> str:
        return canonical(self.root, path).read_text()

    def snapshot(self) -> dict[str, str]:
        """Every editable file's content, for a diff at the end of a round.

        The fourth pre-registered decision rule reads the run's own diff, and a snapshot is
        what makes "the wider arm's diff touched the proposal mechanism" a fact about the
        run rather than about the proposer's description of it.
        """
        out: dict[str, str] = {}
        for path in sorted(self.root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                out[path.relative_to(self.root).as_posix()] = path.read_text(
                    errors="replace")
        return out

    @property
    def refusals(self) -> list[Applied]:
        return [a for a in self.applied if not a.applied]

    def touched_layers(self) -> set[Layer]:
        """Which layers the run actually wrote. The manipulation-applied check reads this:
        a wider arm whose diff never reached the generator did not receive its treatment,
        and the comparison is void rather than null."""
        layers = set()
        for result in self.applied:
            if not result.applied:
                continue
            layer = layer_of(Path(result.edit.path).as_posix())
            if layer is not None:
                layers.add(layer)
        return layers
