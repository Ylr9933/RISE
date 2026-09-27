"""Falsifiable discriminators between self-completion and self-improvement.

## The problem with one measure

The sparse residual asks whether a gain can be explained by published mechanisms.
That is a *composition* question, and composition is only one of the ways the two
things differ. A method could install nothing published and still be completion --
for instance by fitting benchmark-specific patterns, which is not a published
mechanism and not an improvement either. So the residual alone cannot separate the
two, and neither can any single number.

What separates them is not one signature but several, and they fail differently.
A claim that survives all of them is worth more than a claim that survives one, and
each is reported with what it can and cannot refute.

## The three, cheapest first

**1. Modal reachability -- no experiment needed.** If the machinery that produces
edits is outside the editable surface, then no edit can have changed how edits are
produced, so *nothing the system does can be self-improvement*. Any gain it shows is
completion, memorisation, or benchmark fitting -- the discriminator cannot say which,
but it can rule improvement out. This is a statement about a program's reachable
states, provable by reading it, and it is the only one of the three that is not
empirical.

**2. The headroom signature -- computable from published numbers.** Completion fills
a gap, so its gain should be large where the starting point is weak and vanish as the
starting point approaches the ceiling. An improvement to the machinery should not care
how much room the starting point had. The discriminator is therefore the slope of
gain against baseline across configurations, and it is checkable today against numbers
other papers already published.

**3. The search-does-not-compound signature -- needs a modest run.** If a system is
learning to search better, its later proposals should land better than its earlier
ones at a fixed task set and a fixed proposal budget, and denying it its own history
should hurt. If it is completing, proposal efficacy should be flat or declining and
its history should barely matter.

## Scope, stated up front

None of these proves self-improvement. They are one-sided: 1 can *rule it out*, 2 and
3 can raise or lower the prior. The reason is structural -- "this mechanism is not in
the literature" is not decidable, so no measurement can establish improvement
positively. What the discriminators can do is make the *completion* reading expensive
to hold, and name exactly which observation would falsify it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Layer(str, Enum):
    """The three layers a self-modifying system can edit.

    The split is what makes "is this RSI?" answerable at all. Asking whether a system
    "modifies itself" is too coarse: every harness-evolution method does. The
    question is *which layer*, and the layers differ in kind rather than degree.
    """

    PRODUCT = "product"
    """What the agent does: prompts, control flow, tools, memory, skills, subagents."""

    POLICY = "policy"
    """What counts as an improvement: the acceptance rule, the noise band, the cost
    rule. Editing this changes which future edits survive."""

    GENERATOR = "generator"
    """How the next edit is produced: the proposer, the critic, the selector, the
    search-rule parameters, and the model that drives them. Editing this changes what
    future edits *are*."""


#: The layers whose modification can make a gain self-improvement. Editing PRODUCT
#: changes the agent; editing POLICY changes what survives; only editing GENERATOR
#: changes the process that finds improvements, which is what "recursive" means.
GENERATIVE_LAYERS = (Layer.POLICY, Layer.GENERATOR)


@dataclass(frozen=True)
class Surface:
    """One system's editable surface, as reachability rather than as a claim."""

    name: str
    editable: tuple[Layer, ...]
    source: str = ""
    note: str = ""

    @property
    def admits_generative_edit(self) -> bool:
        """Can any edit touch a layer that produces future edits?"""
        return any(layer in self.editable for layer in GENERATIVE_LAYERS)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "editable": [l.value for l in self.editable],
            "admits_generative_edit": self.admits_generative_edit,
            "source": self.source,
            "note": self.note,
        }


@dataclass
class ReachabilityReport:
    """What a surface implies about attribution, before any run."""

    surface: Surface
    admissible_verdicts: tuple[str, ...] = ()
    excluded_verdicts: tuple[str, ...] = ()
    reasoning: str = ""

    def as_dict(self) -> dict:
        return {
            "surface": self.surface.as_dict(),
            "admissible_verdicts": list(self.admissible_verdicts),
            "excluded_verdicts": list(self.excluded_verdicts),
            "reasoning": self.reasoning,
        }


#: What a gain can possibly be, given where edits can land. Ordered from "requires
#: the system to have changed its own search" to "requires nothing of the system".
VERDICTS = (
    "self_improvement",   # needs a GENERATOR edit
    "self_completion",    # needs a PRODUCT edit that replicates something known
    "overfitting",        # needs only that the gain is measured on what was searched
    "baseline_drift",     # needs nothing; the measurement moved
)


def reachability(surface: Surface) -> ReachabilityReport:
    """Which verdicts a surface makes possible, and which it rules out.

    The useful output is the *exclusion*. A system whose editable surface stops at
    PRODUCT has not necessarily failed -- it may show large and real gains -- but no
    result it produces can be attributed to self-improvement, because the thing that
    would have to change is unreachable. Stating that up front is what keeps a
    later "our method improves itself" from being unfalsifiable.
    """
    if surface.admits_generative_edit:
        admissible = VERDICTS
        excluded: tuple[str, ...] = ()
        why = (
            "the surface reaches "
            + ", ".join(l.value for l in surface.editable if l in GENERATIVE_LAYERS)
            + "; a gain could in principle come from a changed search process, so no "
            "verdict is excluded by structure alone -- settling it needs measurement"
        )
    else:
        admissible = tuple(v for v in VERDICTS if v != "self_improvement")
        excluded = ("self_improvement",)
        why = (
            "the editable surface stops at "
            + (", ".join(l.value for l in surface.editable) or "<nothing>")
            + ", so no edit can have altered how edits are produced. Any gain is "
            "therefore completion, overfitting or drift, and the discriminator cannot "
            "say which -- only that it is not self-improvement"
        )
    return ReachabilityReport(
        surface=surface, admissible_verdicts=admissible,
        excluded_verdicts=excluded, reasoning=why,
    )


#: Published systems, keyed by where their editable surface stops. Each entry names
#: the file that fixes it, so a reader can check the reading rather than trust it.
#: A registry that is wrong here would make every downstream verdict wrong, which is
#: why every entry carries a source and the tests check the RRSI ones against code.
KNOWN_SURFACES: tuple[Surface, ...] = (
    Surface(
        name="RRSI",
        editable=(Layer.PRODUCT,),
        source=(
            "RRSI/domains/coding/adapter.py:108 sets harness_path to the vendored "
            "Terminus-2 directory; the 16 search-rule parameters live in "
            "RRSI/rrsi.py:61 OVERRIDES as command-line flags. Both verified in the "
            "checked-out source."
        ),
        note=(
            "The generator is a frozen external model reached over an API, and the "
            "critic/selector are in rrsi/, outside the editable path. The parameter "
            "table is not merely unused by the search -- it is unreachable, and its "
            "only writer is the human-facing CLI."
        ),
    ),
    Surface(
        name="HyperAgents",
        editable=(Layer.PRODUCT, Layer.GENERATOR),
        source=(
            "Limitations, quoted: components of the open-ended exploration loop "
            "(parent selection, evaluation protocols) remain fixed; they cannot alter "
            "the outer process that determines which agents are selected or how they "
            "are evaluated."
        ),
        note=(
            "The most self-modifying system in the field, and its own text places the "
            "boundary: the meta-level modification procedure is editable, the "
            "selection and evaluation it is judged by is not."
        ),
    ),
    Surface(
        name="Meta-Harness",
        editable=(Layer.PRODUCT,),
        source=(
            "meta-harness.txt: 'search over full harness implementations rather than a "
            "predefined space'; the search loop, its skill file and its stopping rule "
            "are supplied by the authors and not edited."
        ),
        note=(
            "A coding agent with wide latitude over the harness, but the loop that "
            "calls it -- and the human-written skill file that steers it, which the "
            "paper says matters more than the iteration count -- sit outside."
        ),
    ),
    Surface(
        name="AHE",
        editable=(Layer.PRODUCT,),
        source=(
            "ahe.txt:231-235 fixes seven component types as explicit files at mount "
            "points; ahe.txt:1180 marks one read-only. The evolve agent, the debugger "
            "and the acceptance step are the authors' harness and are not among them."
        ),
        note="Seven declared surfaces, all of them the product layer.",
    ),
    Surface(
        name="TTHE",
        editable=(Layer.PRODUCT,),
        source=(
            "tthe.txt: 'the search space is the space of executable agent programs'; "
            "the population/judge structure and the hand-assigned roles are fixed."
        ),
        note="Wide within the product layer, nothing outside it.",
    ),
    Surface(
        name="HarnessX",
        editable=(Layer.PRODUCT,),
        source=(
            "harnessx.txt:304-310 names nine dimensions, all of them behaviour of the "
            "running agent; the four-stage pipeline is 'arranged in a predefined "
            "workflow' and the reputation rule is hard-written."
        ),
        note="Nine dimensions of the product layer.",
    ),
    Surface(
        name="HarnessGrad-style two-mode platform",
        editable=(Layer.PRODUCT, Layer.GENERATOR),
        source=(
            "the platform's own contract: methods live outside the harness and may "
            "edit any file in it, so they can reach their own implementation if it is "
            "placed inside -- but the platform will not read or write that file."
        ),
        note=(
            "Included as the reference point for what an RSI-capable surface looks "
            "like, not as a published result."
        ),
    ),
)


def by_name(name: str) -> Surface:
    for s in KNOWN_SURFACES:
        if s.name == name:
            return s
    raise KeyError(f"no recorded surface for {name!r}")


def census() -> dict:
    """The structural claim, as counts over the recorded systems.

    This is the finding the discriminator produces today, and it is worth stating
    plainly because it is stronger than the resolution argument that motivated the
    whole project: it needs no benchmark, no run and no noise estimate.
    """
    reports = [reachability(s) for s in KNOWN_SURFACES]
    excluded = [r for r in reports if r.excluded_verdicts]
    return {
        "systems": len(reports),
        "admitting_generative_edit": [r.surface.name for r in reports
                                      if r.surface.admits_generative_edit],
        "excluding_self_improvement": [r.surface.name for r in excluded],
        "self_improvement_excluded_by_structure": len(excluded),
        "details": [r.as_dict() for r in reports],
    }
