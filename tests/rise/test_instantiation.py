"""The pre-registered design bound to a machine, and the numbers that binding produces.

`probe.design` must not change once a run starts; this module must. These tests check the
binding rather than the design: that the attempt budget is *solved* from the readability
requirement and the task count instead of asserted, that the imposed split is declared as
imposed, and that the phase-one cost the gate decision turns on is counted correctly.
"""
from __future__ import annotations

import pytest

from rise.probe.instantiation import (
    FROZEN_POLICY,
    HELD_IN_TASKS,
    HELD_OUT_TASKS,
    N_TASKS,
    SEARCH_MODEL,
    Instantiation,
    probe_plan,
    render,
)
from rise.probe.power import FACTORIAL, GATE_PHASE


def test_the_split_adds_up_and_is_declared_as_imposed():
    """TB2's authors state a private test set is out of scope, so the partition is ours.
    Presenting it as the benchmark's would be the kind of quiet borrowing this project
    keeps catching."""
    inst = Instantiation()
    assert inst.held_in + inst.held_out == inst.n_tasks == N_TASKS
    gaps = inst.gaps()
    assert any("imposed" in g for g in gaps)
    assert any("no held-out split" in g for g in gaps)


def test_the_attempt_budget_is_solved_not_chosen():
    """The binding constraint is arithmetic: one binary task at k attempts has a spread of
    about 70/sqrt(k), and the references stop separating by luck only below roughly 18. On
    30 held-out tasks that is 15 attempts, which is the real price of an 89-task benchmark
    with no split."""
    attempts, why = Instantiation().solve_attempts()
    assert attempts == 15, why
    assert "spread" in why and "5/5 seeds" in why


def test_grouping_cannot_rescue_a_suite_that_is_too_small():
    """Any grouping divides the observation count, and below about thirty observations the
    references overlap however many attempts each observation gets. Four held-out tasks is
    five observations, which no attempt budget fixes -- so the answer is a different suite,
    and the solver says so instead of returning a large number."""
    inst = Instantiation(held_out=4, held_in=85)
    attempts, why = inst.solve_attempts(tasks_per_observation=1, max_attempts=24)
    assert attempts == 0
    assert "cause is the task count and not the attempts" in why


def test_the_phase_one_cost_counts_conditions_and_rounds():
    """Closing the gate means running both phase-one conditions for every round, not two
    evaluations. Understating this by the round count would make the gate look cheap
    exactly when the decision to close it is being made."""
    plan = Instantiation().plan()
    phase_one = sum(1 for c in FACTORIAL if c.phase == GATE_PHASE)
    assert phase_one == 2
    assert plan["conditions_in_phase_one"] == phase_one
    assert plan["rollouts_if_gate_closes"] == (
        plan["rollouts_per_evaluation"] * phase_one * plan["rounds"])
    assert plan["rollouts_if_gate_closes"] == 4500
    assert plan["rollouts_if_gate_closes"] < plan["rollouts_whole_run"]


def test_the_whole_run_is_the_factorial_not_one_evaluation():
    plan = Instantiation().plan()
    assert plan["rollouts_per_evaluation"] == 450
    assert plan["rollouts_whole_run"] == 450 * len(FACTORIAL) * 5 == 9000


def test_the_search_role_and_the_frozen_policy_are_different_models():
    """If one model both proposes edits and executes tasks, a gain cannot be attributed to
    the proposal mechanism rather than to the policy's own variance."""
    inst = Instantiation()
    assert inst.search_model == SEARCH_MODEL == "gpt-6-luna"
    assert inst.frozen_policy == FROZEN_POLICY
    assert inst.search_model != inst.frozen_policy


def test_the_models_are_reached_through_this_project_s_own_variables():
    """An un-migrated upstream run must not be silently redirected onto a different
    endpoint, which is why the variables carry this project's prefix."""
    env = Instantiation().as_dict()["env"]
    assert all(v.startswith("RISE_") for v in env.values())


def test_the_deficit_is_shallow_because_a_deep_one_cannot_be_read():
    inst = Instantiation()
    assert inst.deficit.usable
    assert inst.deficit.depth.value == "shallow"
    assert not any("not a fair test" in g for g in inst.gaps())


def test_readiness_is_ordered_cheapest_first():
    """A failure should cost minutes rather than days: the credential and the endpoint are
    checked before anything is scheduled, and the container run is last."""
    checks = probe_plan()["checks"]
    assert [c["order"] for c in checks] == sorted(c["order"] for c in checks)
    assert len(checks) == 5
    assert "credential" in checks[0]["settles"]
    assert "container" in checks[-1]["what"]


def test_the_readout_shows_the_commitment_before_it_is_paid_for():
    text = render(Instantiation())
    assert "15 attempts per task" in text
    assert "450 per evaluation" in text
    assert "if the phase-one gate closes" in text
    assert "gpt-6-luna" in text


def test_the_pool_requirement_follows_from_the_effective_band():
    """`selection` established that the effective band is roughly 20-60 per cent, not the
    nominal 10-70, because a task near an edge cannot be shown to be inside it at any
    affordable attempt count. So the split needs a fraction of the pool to land in the
    placeable middle, and the requirement is stated rather than assumed: it holds only if
    the benchmark's tasks cluster mid-band, which is a property of the benchmark."""
    from rise.probe.instantiation import REQUIRED_PLACEABLE_FRACTION
    assert REQUIRED_PLACEABLE_FRACTION == pytest.approx(50 / 89, abs=1e-9)
    assert 0.5 < REQUIRED_PLACEABLE_FRACTION < 0.6
    gaps = Instantiation().gaps()
    assert any("placeable" in g for g in gaps)
    assert any("second task source rather than a bigger budget" in g for g in gaps)
