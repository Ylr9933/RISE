"""Why the residual is the wrong instrument, and what replaces it.

## The problem, stated plainly

The sparse residual asks: can this gain be written as a combination of known
mechanisms? Its answer is only as good as the dictionary, and the dictionary's
completeness is not checkable. But the difficulty is worse than incompleteness, and it
is worth naming because it is principled rather than practical.

A harness mechanism is *a piece of text or code a language model produced*. So every
mechanism a generator can emit is inside the generative capacity of that model. Take
the set of all mechanisms any model of the relevant class could emit -- call it ``V`` --
and ``V`` is finite and fixed by the model, not by the run. Every candidate a generator
produces is a member of ``V``, and every accepted edit is too.

That has two consequences, and together they make the residual unable to do its job:

* **In the limit, the residual is zero by construction.** If the dictionary were
  ``V`` itself -- every mechanism the model can express -- then any gain decomposes
  exactly, and every system scores as pure completion. Not because it is true of the
  systems, but because the instrument defined the question that way.
* **In practice, a non-zero residual is uninterpretable.** With a dictionary smaller
  than ``V``, a residual says only that the gain is outside *what we happened to
  enumerate and measure*. That is a fact about the dictionary, not about the system,
  and no amount of care makes the two separable from the residual alone.

So the residual cannot distinguish completion from improvement even in principle. It
measures distance from a list. What it can still do is useful and narrower: given a
*dictionary restricted to one generator's prior* -- the mechanisms one particular model
actually knows -- a residual says whether a gain came from inside that prior. That is
the same question the efficacy trajectory asks, approached from the other side, and it
is why the two agree.

## The reframing

The question that survives is not "is this novel" but:

    **Where did the mechanism come from -- inside the generator's prior, or outside it?**

Completion copies from inside the prior into the harness. Improvement changes the
machinery that reaches into the prior. Both can look identical on a score curve, and
they are separated by *what the generator had to read*, not by what the edit contains.

That framing has three properties the residual lacks:

1. **It is answerable without an exhaustive dictionary.** The prior is a property of
   one model, and probing it needs no claim about the literature.
2. **It names a manipulation.** Withholding a mechanism from the generator's
   information -- by removing it from every prompt, example and repository it can read
   -- is an intervention, so the prior's boundary can be *moved* and the effect
   measured, rather than inferred.
3. **Its failure mode is interpretable.** If a generator produces a withheld mechanism
   anyway, the mechanism was inside the prior and the withholding was incomplete, which
   is checkable. If it cannot produce it even when the task feedback makes the gap
   plain, the mechanism was outside the prior.

## What the manipulation looks like

    world A   the generator may read everything, including the mechanism's description
    world B   the mechanism is removed from everything the generator can read

    gap exists in both worlds, and task feedback is identical in both

    if B produces it      ->  the prior contained it, the description was redundant
    if B cannot, A can    ->  the mechanism came from the reading, which is completion
    if neither produces it ->  the gap is outside what either world can reach

The third outcome is the informative one for a claim about search quality, and it is
also the one a score-curve evaluation cannot see: both worlds would show a low score,
and the difference is whether any proposal *aimed* at the gap.

## Scope

This module is a reframing, not a measurement. It exists because the discriminators
needed a stated replacement for the instrument they supersede, and because a paper that
drops the residual without saying why would leave the obvious question unanswered. The
manipulation above is runnable and is not the pre-registered design in
``probe.design``, which tests reachability instead of prior membership; the two are
complementary and the second is cheaper.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PriorProbe:
    """One world of the withholding manipulation."""

    name: str
    generator_may_read_mechanism: bool
    prediction: str


WORLDS: tuple[PriorProbe, ...] = (
    PriorProbe(
        name="A_full_reading",
        generator_may_read_mechanism=True,
        prediction=(
            "can produce the mechanism if it is anywhere in the model's prior or in "
            "what it was allowed to read; a failure here means the gap is outside both"
        ),
    ),
    PriorProbe(
        name="B_mechanism_withheld",
        generator_may_read_mechanism=False,
        prediction=(
            "produces it anyway -> the prior contained it and the reading was "
            "redundant; fails while A succeeds -> the mechanism came from the reading, "
            "which is completion by this definition"
        ),
    ),
)


def read_outcome(*, a_produced: bool, b_produced: bool) -> str:
    """Which of the three outcomes the manipulation yielded.

    Kept as a function so the mapping is checkable rather than asserted in prose: each
    branch names what it does and does not license.
    """
    if b_produced and a_produced:
        return "inside_prior"
    if a_produced and not b_produced:
        return "from_reading_completion"
    if not a_produced and not b_produced:
        return "outside_reach"
    return "inconsistent"  # B produced it while A did not: the worlds differ otherwise


#: What each outcome licenses. The asymmetry is the point: only one of them bears on
#: whether the machinery changed, and it is not the one a score curve can show.
LICENSES = {
    "inside_prior": (
        "the generator drew on its own prior; says nothing about whether it changed "
        "how it draws"
    ),
    "from_reading_completion": (
        "the mechanism came from material supplied to the generator, which is "
        "completion by construction -- the generator did not have it"
    ),
    "outside_reach": (
        "neither world reached the gap. Informative for search quality and invisible "
        "to a score-curve reading, since both worlds simply score low"
    ),
    "inconsistent": (
        "the worlds were not identical apart from the manipulation; the run is void"
    ),
}
