from __future__ import annotations

from experiments.adamem.hermes_native_formal_materialization import _CONDITIONS
from experiments.adamem.adamem_experiment import AdaMemCondition


def test_formal_materialization_conditions_are_b0_b2_only() -> None:
    assert tuple(condition for condition, _ in _CONDITIONS) == (
        AdaMemCondition.MEM0_STATIC,
        AdaMemCondition.ADAMEM_FULL_TRAJECTORY,
    )
