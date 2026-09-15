from __future__ import annotations

from experiments.adamem.hermes_native_formal_launcher import _batch_id
from experiments.adamem.adamem_experiment import AdaMemCondition


def test_formal_batch_names_are_disjoint_by_family_and_condition() -> None:
    assert _batch_id(1, "SM01_preference_adoption", AdaMemCondition.MEM0_STATIC) != _batch_id(1, "SM01_preference_adoption", AdaMemCondition.ADAMEM_FULL_TRAJECTORY)
