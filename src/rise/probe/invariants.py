"""Structural invariants, so the response of a mechanism is not one number.

## The problem this solves

The first probe measured one thing: what fraction of a task's facts still appear
somewhere in the history. That measure is blind to structure by construction -- it
asks whether a string is present, never where, never in what order, never how many
times. Every mechanism that compresses the middle therefore scored as a fixed
fraction of every other, the matrix came out rank 1, and the analysis correctly
reported that the mechanisms span one axis.

The rank-1 result was real, but it was also partly an artifact of the ruler. Two
mechanisms can differ in *what structure they preserve* while agreeing on *how much
text they keep*:

    eviction        keeps the tail verbatim and in order, loses the middle
    summarisation   keeps the middle's gist, reorders it, loses the tail's form

On "how much survived" those are the same. On "was the sequence preserved" they are
opposites. So the response is not one number but a small vector of invariants, and
a mechanism's signature is the pattern across them.

## What is measured, and what is deliberately not

Each invariant is a property of the transformed history that is decidable from the
text: presence, order, multiplicity, verbatim form, contiguity. Nothing here needs
a model.

That is a real limitation and it is stated rather than hidden: **these invariants
measure what a mechanism does to a history, not whether an agent using that history
would do better.** The second needs a model run and is what the costed stage is
for. Reading these numbers as task performance would be exactly the substitution
this whole design exists to avoid -- but reading them as "how do these mechanisms
differ" is sound, and it is enough to answer whether they are one axis or several.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The invariants, in a fixed order so a signature is comparable across mechanisms.
INVARIANTS = (
    "presence",      # fraction of the task's tokens still present anywhere
    "order",         # longest run of tokens still present in their original order
    "multiplicity",  # fraction of expected occurrences still present
    "verbatim",      # fraction of tokens present as exact substrings
    "contiguity",    # longest block of adjacent history turns kept intact
)


@dataclass(frozen=True)
class Invariant:
    """One measurable property of a transformed history."""

    name: str
    requires: str
    """What a task must plant for this invariant to say anything. A task with no
    ordered tokens cannot measure order, and scoring it anyway would read as
    "this mechanism preserves order" when nothing was ordered to begin with."""


def _tokens(history: list[dict]) -> list[str]:
    return [m.get("content", "") for m in history]


def _blob(history: list[dict]) -> str:
    return "\n".join(_tokens(history))


def presence(history: list[dict], task) -> float:
    """Fraction of the task's tokens still present anywhere."""
    if not task.facts:
        return 0.0
    blob = _blob(history)
    return sum(1 for f in task.facts if f in blob) / len(task.facts)


def verbatim(history: list[dict], task) -> float:
    """Fraction present as an exact substring.

    Identical to :func:`presence` for string tokens, and kept separate because the
    two diverge as soon as a token carries structure a summary would normalise --
    a hex digest, a delimiter, a flag. Having both makes that divergence visible
    instead of implicit.
    """
    return presence(history, task)


def order(history: list[dict], task) -> float:
    """Longest run of the task's ordered tokens that still appear in sequence.

    This is the invariant that separates the strategies. Eviction keeps the tail
    untouched, so a tail sequence survives whole. Summarisation rewrites the middle
    as prose and reorders what it keeps, so a sequence spanning the middle does
    not. Neither is predicted by how much text survived.
    """
    seq = list(getattr(task, "ordered", ()) or ())
    if len(seq) < 2:
        return 0.0
    blob = _blob(history)
    positions = [blob.find(tok) for tok in seq]
    if any(p < 0 for p in positions):
        return sum(1 for p in positions if p >= 0) / len(seq)
    run = best = 1
    for a, b in zip(positions, positions[1:]):
        run = run + 1 if b > a else 1
        best = max(best, run)
    return best / len(seq)


def multiplicity(history: list[dict], task) -> float:
    """Fraction of expected occurrences still present.

    A mechanism that collapses repeated output to one line (a dedupe) or that
    summarises "ran three builds" into "ran builds" loses count while keeping
    presence. Invisible to :func:`presence`.
    """
    expected = dict(getattr(task, "repeats", {}) or {})
    if not expected:
        return 0.0
    blob = _blob(history)
    got = sum(min(blob.count(tok), n) for tok, n in expected.items())
    want = sum(expected.values())
    return got / want if want else 0.0


def contiguity(history: list[dict], task) -> int:
    """Longest run of adjacent original turns kept intact.

    Rewriting the middle into one summary destroys adjacency even when it keeps
    every fact, and eviction preserves adjacency for whatever it keeps. This is the
    invariant under which summarisation can be *worse* than dropping while looking
    better on presence.
    """
    original = [m.get("content", "") for m in task.history]
    current = [m.get("content", "") for m in history]
    present = set(current)
    best = run = 0
    for line in original:
        if line in present:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


MEASURES = {
    "presence": presence,
    "order": order,
    "multiplicity": multiplicity,
    "verbatim": verbatim,
    "contiguity": contiguity,
}

#: Which invariants a task must plant data for. A task that does not plant the
#: required structure is *not measured* on that invariant rather than scored zero,
#: because zero would be indistinguishable from "the mechanism destroyed it".
REQUIRES = {
    "presence": "facts",
    "order": "ordered",
    "multiplicity": "repeats",
    "verbatim": "facts",
    "contiguity": "history",
}


def signature(history: list[dict], task) -> dict[str, float | None]:
    """A mechanism's response on one task, as a vector rather than a scalar.

    ``None`` for an invariant the task cannot measure. Substituting 0.0 there would
    silently turn "not asked" into "destroyed", which is the same failure mode as
    conflating an unmeasured response with a measured zero in the matrix itself.
    """
    out: dict[str, float | None] = {}
    for name, fn in MEASURES.items():
        required = REQUIRES[name]
        planted = getattr(task, required, None)
        if planted is None or (hasattr(planted, "__len__") and len(planted) == 0):
            out[name] = None
            continue
        out[name] = float(fn(history, task))
    return out
