"""RISE: Recursive Improvement Source Evaluation.

An independent measurement layer over harness self-evolution. RISE answers one
question: when a harness evolves, how much of the gain is *self-completion* --
the agent filling in known gaps with known tools -- and how much is genuine
improvement?

It is an instrument, not a method: it proposes no evolution algorithm and
improves no baseline.

See ``docs/rise_architecture.md``. The properties this package must keep are
enforced by ``tests/quality/test_rise_boundaries.py``: RISE reads files and
nothing else. It never imports the subject system (``rrsi``), the frozen legacy
package (``rsimem``), or any method implementation.
"""

__all__: list[str] = []
