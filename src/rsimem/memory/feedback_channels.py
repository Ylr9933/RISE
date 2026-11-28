"""The feedback-channel vocabulary: the primitive of the input-side design.

A method is not handed "a rung of a ladder"; it is handed a *subset of channels*.
That is what makes necessity measurable one channel at a time (add-one /
leave-one-out) instead of only along a nested walk, and it is why the seven names
below -- not the ``F0``-``F5`` conveniences derived from them -- are the
primitive.

They live here, in the host-neutral memory layer, rather than in the PAST-Bench
adapter: the method adapters under ``memory_systems`` need the vocabulary, and a
domain package reaching up into ``rsimem.benchmarks`` would invert the layering
the architecture test enforces.  ``rsimem.benchmarks.past.adapter_contracts``
re-exports this name for the callers that already import it from there.
"""

from __future__ import annotations

#: The legal feedback channels.  ``terminal_outcome`` .. ``counterfactual_replay``
#: are the task-evidence channels the ``F0``-``F5`` names cover;
#: ``update_process_memory`` and ``resource_telemetry`` are deliberately outside
#: every named level because they answer different questions (about the update
#: process itself, and about cost).  A channel absent from this set is a
#: programming error; a channel present here but without a producer in a given
#: method adapter is information starvation, and must be reported as such.
FEEDBACK_CHANNELS: frozenset[str] = frozenset({
    "terminal_outcome",
    "trajectory",
    "canonical_events",
    "provenance_joins",
    "counterfactual_replay",
    "update_process_memory",
    "resource_telemetry",
})

__all__ = ["FEEDBACK_CHANNELS"]
