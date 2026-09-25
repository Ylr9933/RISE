"""The probe task set, and the paired comparisons measured on it.

Where the other modules decide *what* to measure, this one decides *how much
resolution the measurement has*. Two constraints shape it:

* Absolute scores on a small suite quantise badly. On PAST-Bench five of seven
  memory families hold two evaluation episodes worth 0.5 each, so an observed
  noise band of +-0.15 is structural rather than a sampling artifact -- the same
  family's sign flips between replicates. Paired comparisons on the same tasks
  cost far fewer samples for the same power.
* Repeated measurement of one distribution, not many tasks from many
  distributions, is what lets a small effect be seen at all. RRSI reports a
  noise band of 0.017 because it measures 89 tasks x k=2 rather than a handful
  of unrelated episodes.

The probe set is fixed before measurement for the same reason ``M`` is.
"""

__all__: list[str] = []
