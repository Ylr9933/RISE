"""Finer structure inside the generator: reachable, adaptive, and compounding.

## What the coarse discriminator misses

Asking whether the editable surface reaches the generator returns a binary, and the
binary is too coarse. Reading the recorded systems turns up a case it cannot describe:
RRSI's generator *does* read its own search history -- it computes a stall flag from
previous rounds and excludes already-tried components from its exploration set -- so it
adapts. What it cannot do is change the parameter table that governs how it adapts,
because the table sits outside its editable surface.

So there are two separable conditions, not one, and a system can meet either without
the other:

    **Adaptive**  the generator's input includes its own search history
    **Writable**  the generator's own implementation is inside the editable surface

RRSI is adaptive and not writable. A method whose proposer is a fixed prompt over task
outcomes alone is neither. HyperAgents reports itself writable, and its own text says
the selection and evaluation it is judged by are not.

## Why the split matters for the verdict

They fail differently:

* **Not writable** caps what the search can become. It can still improve *within* its
  fixed form -- RRSI's stall detection is a real adaptation -- but it can never become
  a different kind of search, so any gain is bounded by the space that form defines.
* **Not adaptive** caps what the search can learn. A generator that reads only task
  outcomes and its own prior cannot respond to its own history at all, so its proposals
  cannot compound: each round is the first round, conditioned on a different harness.

A system that is neither cannot compound and cannot change form, which is the same
conclusion the coarse discriminator reached -- but a system that is adaptive and not
writable is a genuinely different case, and reporting it as "structurally excluded"
would be overstating the evidence.

## Third condition: does the update change the search, or only its position?

Even a writable, adaptive generator can be doing something weaker than improving its
search. A generator that only chooses which of several fixed tactics to apply next is
adapting its *position* in a fixed space, not its *rules*. The distinction is between

    selection over a fixed candidate set   ->  the set was defined outside
    generation of new candidates           ->  the rules themselves moved

and it is not decidable from whether parameters changed. It is decidable from whether
the space of reachable next-edits changed, which is a property of the code and can be
read: if every candidate the generator can emit is a member of a set fixed before the
run, the search is selecting; if candidates can fall outside that set, it is generating.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Condition(str, Enum):
    ADAPTIVE = "adaptive"
    """The generator's input includes its own search history."""

    WRITABLE = "writable"
    """The generator's implementation is inside the editable surface."""

    GENERATIVE = "generative"
    """The generator can emit candidates outside any pre-fixed candidate set."""


@dataclass(frozen=True)
class GeneratorProfile:
    """What a system's generator can do, condition by condition."""

    name: str
    conditions: tuple[Condition, ...]
    source: str = ""
    note: str = ""

    def has(self, condition: Condition) -> bool:
        return condition in self.conditions

    @property
    def can_compound(self) -> bool:
        """Can the search's own record change what it does next?

        Without ADAPTIVE, each round conditions on a different harness and nothing
        else, so proposals cannot build on proposals.
        """
        return self.has(Condition.ADAPTIVE)

    @property
    def can_change_form(self) -> bool:
        """Can the search become a different kind of search?

        Without WRITABLE, the generator's rules are fixed; it may improve within
        them, but the space they define is a ceiling set from outside.
        """
        return self.has(Condition.WRITABLE)

    @property
    def can_generate_novel(self) -> bool:
        """Can the search reach beyond a candidate set fixed before the run?"""
        return self.has(Condition.GENERATIVE)

    @property
    def verdict(self) -> str:
        if self.can_change_form and self.can_generate_novel:
            return "structurally_capable"
        if self.can_change_form or self.can_generate_novel:
            return "partially_capable"
        if self.can_compound:
            return "adaptive_only"
        return "fixed"

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "conditions": [c.value for c in self.conditions],
            "can_compound": self.can_compound,
            "can_change_form": self.can_change_form,
            "can_generate_novel": self.can_generate_novel,
            "verdict": self.verdict,
            "source": self.source,
            "note": self.note,
        }


#: Read from the sources, one entry per system, each naming where the reading came
#: from. Every entry is a claim about code or about a paper's own statement, so a
#: reader can check it; a wrong entry here would mis-grade every downstream verdict.
PROFILES: tuple[GeneratorProfile, ...] = (
    GeneratorProfile(
        name="RRSI",
        conditions=(Condition.ADAPTIVE, Condition.GENERATIVE),
        source=(
            "Adaptive: rrsi/history.py computes a stall flag from previous rounds and "
            "rrsi/loop.py excludes already-tried components (U_t = K \\ T_t). "
            "Generative: the proposer is a language model editing source, so "
            "candidates are not drawn from a fixed set. Not writable: the 16 "
            "search-rule parameters live in rrsi/config.py and rrsi.py:61 and are "
            "reachable only from the CLI."
        ),
        note=(
            "The case the coarse discriminator cannot describe. RRSI's search really "
            "does respond to its own history, and it still cannot change what its "
            "search is, because the table governing the response is out of reach."
        ),
    ),
    GeneratorProfile(
        name="HyperAgents",
        conditions=(Condition.ADAPTIVE, Condition.WRITABLE, Condition.GENERATIVE),
        source=(
            "'hyperagents can modify their self-improvement mechanisms'; Limitations "
            "adds that parent selection and evaluation protocols remain fixed."
        ),
        note=(
            "Meets all three, and is the only recorded system that does. Its own "
            "limitation is about the *evaluation* layer rather than the generator, "
            "which the profile does not model -- noted rather than scored."
        ),
    ),
    GeneratorProfile(
        name="Meta-Harness",
        conditions=(Condition.GENERATIVE,),
        source=(
            "meta-harness.txt: the proposer 'decides which prior artifacts to inspect', "
            "so it can read prior artifacts -- but 'prior artifacts' there means prior "
            "harnesses and their scores, and the loop, skill file and stopping rule are "
            "the authors'."
        ),
        note=(
            "Generative and not writable. Whether its proposer conditions on its own "
            "search history as opposed to task outcomes is not stated in terms the "
            "paper fixes, so ADAPTIVE is withheld rather than assumed."
        ),
    ),
    GeneratorProfile(
        name="AHE",
        conditions=(Condition.GENERATIVE,),
        source=(
            "ahe.txt: the evolve agent reads a 'Change Attribution Report' comparing "
            "predicted with actual task flips, and its feedback is task outcomes."
        ),
        note="Attribution is edit-to-task-outcome, not search-history.",
    ),
    GeneratorProfile(
        name="HarnessX",
        conditions=(Condition.GENERATIVE,),
        source=(
            "harnessx.txt:1789 has a hard-written reputation rule over the last three "
            "rounds, which is search history, but it is a constant in the pipeline "
            "rather than something the generator may rewrite."
        ),
        note=(
            "ADAPTIVE withheld: the history is read by the *pipeline*, not by the "
            "generator, and the pipeline is not the thing under evolution."
        ),
    ),
    GeneratorProfile(
        name="TTHE",
        conditions=(Condition.GENERATIVE,),
        source=(
            "tthe.txt: fixed lineages with hand-assigned conservative / exploratory / "
            "adversarial roles; the judge commits one branch."
        ),
        note="The population structure reads scores, not its own proposal history.",
    ),
)


def by_name(name: str) -> GeneratorProfile:
    for p in PROFILES:
        if p.name == name:
            return p
    raise KeyError(f"no recorded generator profile for {name!r}")


def census() -> dict:
    """The finer reading, as counts.

    The headline is the row the coarse discriminator could not produce: systems that
    adapt to their own history and still cannot change their form. Reporting them as
    "structurally excluded" would overstate the evidence; reporting them as capable
    would understate it.
    """
    return {
        "systems": len(PROFILES),
        "writable": [p.name for p in PROFILES if p.can_change_form],
        "adaptive_only": [p.name for p in PROFILES
                          if p.can_compound and not p.can_change_form],
        "fixed": [p.name for p in PROFILES if not p.can_compound],
        "structurally_capable": [p.name for p in PROFILES
                                 if p.verdict == "structurally_capable"],
        "details": [p.as_dict() for p in PROFILES],
    }
