"""The move dictionary: published harness mechanisms, at executable granularity.

A *move* is one mechanism, drawn from published work, that can be applied to an
arbitrary harness. ``measure.axes`` turns a set of measured moves into an axis
count; this module is where the set comes from.

## Why the dictionary is built this way

The question the dictionary answers is not "what components exist" -- several
papers already publish component vocabularies, and they are coarse. RRSI's ``K``
has nine labels (``prompt``, ``control_flow``, ``config``, ``output_plumbing``,
``context_mgmt``, ``client_tool``, ``skill``, ``memory``, ``subagent``); AHE has
seven component types; HarnessX has nine dimensions; CHASE has five constraint
levels. Those are places an edit can *land*. They are not mechanisms.

The difference matters for the measurement. Under RRSI's vocabulary, *sliding
window truncation* and *summary compression* are both ``output_plumbing`` and
*proactive summarisation* is ``context_mgmt`` -- three names that may or may not
be three mechanisms. Collapsing them at the vocabulary level would pre-judge the
question ``measure.axes`` exists to answer, so the dictionary starts fine and
lets measurement do the collapsing.

## Granularity rule, fixed before any measurement

A dictionary entry qualifies when:

1. **It is one mechanism, not a family.** "Context management" does not qualify;
   "replace the oldest turns with a running summary" does.
2. **It could be implemented as an edit against a harness that lacks it.** If it
   cannot be stated as a change to a running program, it is not a move.
3. **It has a source.** Every entry names where it came from. An entry whose
   source cannot be checked is marked ``provenance="unverified"`` rather than
   quietly given a plausible citation -- an invented citation would corrupt the
   one thing the dictionary is for.

Rule 3 is the load-bearing one. The residual this dictionary feeds is only
meaningful if the dictionary's *construction rule* is fixed before the
decomposition is computed; a dictionary assembled after seeing the residual can
always explain it away. Treat the source list as part of the method.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

#: Provenance labels, strongest first. Kept coarse on purpose: the point is to
#: let a reader see at a glance which entries could be checked from the pinned
#: sources and which could not.
PROVENANCE_LEVELS = (
    "pinned-text",   # verbatim in a full text pinned in this repository
    "pinned-code",   # verbatim in a source checkout pinned in this repository
    "cited-paper",   # named in a pinned source that cites the originating paper
    "unverified",    # mechanism is real; the citation has not been checked here
)

#: Coarse labels, deliberately borrowed from the published vocabularies rather
#: than invented, so that a move can be cross-referenced against RRSI's ``K``,
#: AHE's seven types or HarnessX's nine dimensions without a translation table.
COARSE_LABELS = (
    "prompt", "control_flow", "config", "output_plumbing", "context_mgmt",
    "client_tool", "skill", "memory", "subagent",
)


@dataclass(frozen=True)
class Move:
    """One published mechanism, at the granularity of an applicable edit."""

    name: str
    """Short identifier, unique in the dictionary. Used as the response-matrix row."""

    coarse: str
    """Which of :data:`COARSE_LABELS` this lands under. One of the published
    vocabularies, so the fine dictionary can be rolled up and compared against
    the coarse taxonomies."""

    description: str
    """What the mechanism does, stated as a change to a running harness.

    The test is whether a reader could implement it from this sentence against a
    harness that lacks it. A description that only names a goal ("improve context
    handling") does not meet the granularity rule."""

    edit_shape: str
    """What is added or changed, in the harness's own terms -- "new prompt
    section", "new tool", "new hook", "changed constant". Recorded because two
    moves that share an edit shape are more likely to be one mechanism than two,
    which is a prediction ``measure.axes`` can check."""

    source: str
    """Where the mechanism was observed. For ``pinned-*`` this is a path plus a
    line or symbol; for ``unverified`` it is the best available lead."""

    provenance: str = "unverified"

    def __post_init__(self) -> None:
        if self.coarse not in COARSE_LABELS:
            raise ValueError(
                f"{self.name!r}: coarse label {self.coarse!r} is not one of "
                f"{COARSE_LABELS}. Mapping to a published vocabulary is the point "
                "of this field; a private label would break the roll-up."
            )
        if self.provenance not in PROVENANCE_LEVELS:
            raise ValueError(
                f"{self.name!r}: unknown provenance {self.provenance!r}"
            )


@dataclass
class Dictionary:
    """A frozen set of moves, with the construction rule that produced it."""

    moves: list[Move] = field(default_factory=list)
    granularity_rule: str = (
        "one mechanism per entry; implementable as an edit against a harness "
        "that lacks it; every entry carries a source"
    )
    #: Free-text note about how this revision was assembled, so a later revision
    #: can be diffed against it rather than silently replacing it.
    revision_note: str = ""

    def by_coarse(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for m in self.moves:
            out.setdefault(m.coarse, []).append(m.name)
        return out

    def provenance_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for m in self.moves:
            counts[m.provenance] = counts.get(m.provenance, 0) + 1
        return counts

    @property
    def names(self) -> list[str]:
        return [m.name for m in self.moves]

    def as_dict(self) -> dict:
        return {
            "granularity_rule": self.granularity_rule,
            "revision_note": self.revision_note,
            "count": len(self.moves),
            "provenance_counts": self.provenance_counts(),
            "by_coarse": self.by_coarse(),
            "moves": [asdict(m) for m in self.moves],
        }

    def save(self, path: Path | str) -> None:
        Path(path).write_text(
            json.dumps(self.as_dict(), indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: Path | str) -> "Dictionary":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            moves=[Move(**m) for m in payload["moves"]],
            granularity_rule=payload.get("granularity_rule", ""),
            revision_note=payload.get("revision_note", ""),
        )
