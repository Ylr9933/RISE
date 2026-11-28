"""tau2 as a benchmark slot: identity, splits, and what it refuses to claim.

The adapter is the boundary where a benchmark's own material must stop.  Three failures
would be invisible in a score and are therefore pinned here: a case ID that carries task
prose, a held-out role silently backed by the full set, and a reward reachable from
somewhere other than the final evaluation.  Each of them produces a plausible number.

Runs against the real tau2 data when it is present (``benchmarks/tau2-bench/setup.sh``
fetches it) and skips otherwise, because the identities are a fact about that data -- the
task files themselves, not tau2's Python package, which is why nothing here imports tau2.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rsimem.benchmarks.tau2.adapter import (
    Tau2AdapterError,
    Tau2BenchmarkAdapter,
    criterion_summary,
    environment_kwargs,
    score_digest,
)
from rsimem.run_contract import AdapterStatus, BenchmarkSplit, BenchmarkTaskRequest

DATA_ROOT = Path(__file__).resolve().parents[2] / "benchmarks" / "tau2-bench"
pytestmark = pytest.mark.skipif(
    not (DATA_ROOT / "data" / "tau2" / "domains" / "mock" / "tasks.json").is_file(),
    reason="tau2 task data is not fetched (run benchmarks/tau2-bench/setup.sh)",
)


def _adapter(domain: str = "retail", **kwargs) -> Tau2BenchmarkAdapter:
    return Tau2BenchmarkAdapter(DATA_ROOT, domain, **kwargs)


# -- identity --------------------------------------------------------------------------


def test_case_ids_are_stable_and_carry_no_task_content() -> None:
    first = _adapter().enumerate_cases(BenchmarkSplit.TRAIN)
    again = _adapter().enumerate_cases(BenchmarkSplit.TRAIN)
    assert [c.case_id for c in first] == [c.case_id for c in again]
    for case in first:
        assert case.case_id.startswith("tau2-case.")
        assert case.case_id.isascii() and " " not in case.case_id


def test_case_ids_differ_between_splits_and_domains() -> None:
    """Identity that ignored the split would let one task's score stand in for another's."""

    retail = _adapter("retail")
    train = {c.case_id for c in retail.enumerate_cases(BenchmarkSplit.TRAIN)}
    final = {c.case_id for c in retail.enumerate_cases(BenchmarkSplit.FINAL)}
    mock = {c.case_id for c in _adapter("mock").enumerate_cases(BenchmarkSplit.TRAIN)}
    assert not (train & final)
    assert not (train & mock)


def test_every_case_carries_the_limits_the_run_layer_needs() -> None:
    case = _adapter("retail", max_turns=42, tool_budget=7).enumerate_cases(BenchmarkSplit.TRAIN)[0]
    assert (case.max_turns, case.tool_budget) == (42, 7)
    assert case.split is BenchmarkSplit.TRAIN


# -- splits ----------------------------------------------------------------------------


def test_the_official_splits_are_the_ones_tau2_ships() -> None:
    adapter = _adapter("retail")
    assert adapter.split_names == ("base", "test", "train")
    assert len(adapter.enumerate_cases(BenchmarkSplit.TRAIN)) == 74
    assert len(adapter.enumerate_cases(BenchmarkSplit.FINAL)) == 40
    assert len(_adapter("airline").enumerate_cases(BenchmarkSplit.FINAL)) == 20


def test_a_held_out_role_is_refused_rather_than_backed_by_the_whole_domain() -> None:
    """``mock`` ships only ``base``; calling that final would report an in-sample number
    as a held-out one, which is the single mistake a benchmark adapter must not make
    quietly."""

    with pytest.raises(Tau2AdapterError, match="none backs final"):
        _adapter("mock").enumerate_cases(BenchmarkSplit.FINAL)


def test_validation_is_refused_because_tau2_ships_none() -> None:
    with pytest.raises(Tau2AdapterError, match="none backs validation"):
        _adapter("retail").enumerate_cases(BenchmarkSplit.VALIDATION)


def test_an_explicit_claim_is_honoured_and_validated() -> None:
    adapter = _adapter("mock", split_case_ids={"final": ["create_task_1", "update_task_1"]})
    assert len(adapter.enumerate_cases(BenchmarkSplit.FINAL)) == 2

    with pytest.raises(Tau2AdapterError, match="do not exist"):
        _adapter("mock", split_case_ids={"final": ["no_such_task"]})
    with pytest.raises(Tau2AdapterError, match="unique"):
        _adapter("mock", split_case_ids={"validation": ["create_task_1", "create_task_1"]})
    with pytest.raises(Tau2AdapterError, match="nonempty"):
        _adapter("mock", split_case_ids={"validation": []})


def test_an_unknown_domain_is_refused_with_the_command_that_fixes_it() -> None:
    with pytest.raises(Tau2AdapterError, match="setup.sh"):
        _adapter("not_a_domain")


# -- the contract ----------------------------------------------------------------------


def test_reset_and_step_accept_only_enumerated_cases() -> None:
    adapter = _adapter("mock")
    case = adapter.enumerate_cases(BenchmarkSplit.TRAIN)[0]
    assert adapter.reset(case).status is AdapterStatus.SUPPORTED
    result, event = adapter.step(case)
    assert result.output_digest == event.public_state_digest
    assert event.case_id == case.case_id

    other = _adapter("retail").enumerate_cases(BenchmarkSplit.TRAIN)[0]
    with pytest.raises(Tau2AdapterError, match="not registered"):
        adapter.reset(other)


def test_no_score_is_reachable_before_the_final_evaluation() -> None:
    """A grader that leaks into reset/step is a grader a method can read."""

    adapter = _adapter("mock")
    case = adapter.enumerate_cases(BenchmarkSplit.TRAIN)[0]
    assert adapter.reset(case).output_digest is None
    event = adapter.step(case)[1]
    assert set(event.attributes) == set()
    with pytest.raises(Tau2AdapterError, match="final score provider is required"):
        adapter.evaluate_final(case)


def test_the_final_record_carries_a_digest_not_the_reward() -> None:
    adapter = _adapter(
        "mock",
        final_score_digest_provider=lambda request: score_digest(1.0, passed=True),
    )
    case = adapter.enumerate_cases(BenchmarkSplit.TRAIN)[0]
    record = adapter.evaluate_final(case)
    assert record.case_id == case.case_id
    assert record.metric_id == "tau2.official_task_metric.v1"
    assert record.score_digest == score_digest(1.0, passed=True)
    assert "1.0" not in record.score_digest


def test_a_different_reward_gives_a_different_digest() -> None:
    assert score_digest(0.0) != score_digest(1.0)
    assert score_digest(1.0, passed=True) != score_digest(1.0, passed=False)


# -- a selection borrowed from another campaign ----------------------------------------


def _recuris_airline():
    path = DATA_ROOT.parent.parent / "experiments" / "tau2" / "splits" / "airline_from0_v3.json"
    if not path.is_file():  # pragma: no cover - the vendored copy is present here
        return None
    return path


def test_a_borrowed_selection_replaces_tau2s_own_split() -> None:
    """The tasks another campaign measured as improvable are not tau2's partition, and
    running them while claiming tau2's held-out set would be two designs in one number."""

    from rsimem.benchmarks.tau2.adapter import load_selection

    path = _recuris_airline()
    if path is None:
        pytest.skip("the borrowed selection is not vendored")
    selection = load_selection(
        path, roles={"train": BenchmarkSplit.TRAIN, "dev": BenchmarkSplit.FINAL}
    )
    adapter = Tau2BenchmarkAdapter(DATA_ROOT, "airline", selection=selection)
    assert len(adapter.enumerate_cases(BenchmarkSplit.TRAIN)) == 11
    assert len(adapter.enumerate_cases(BenchmarkSplit.FINAL)) == 10
    # and tau2's own split says something different, which is why the choice is recorded
    official = Tau2BenchmarkAdapter(DATA_ROOT, "airline")
    assert len(official.enumerate_cases(BenchmarkSplit.TRAIN)) == 30
    assert set(adapter.task_ids_for(BenchmarkSplit.FINAL)) - set(
        official.task_ids_for(BenchmarkSplit.TRAIN)
    )


def test_every_case_of_a_borrowed_selection_resolves_back_to_its_task() -> None:
    """The case-to-task lookup re-enumerates the role, so it has to follow the selection."""

    from rsimem.benchmarks.tau2.adapter import load_selection

    path = _recuris_airline()
    if path is None:
        pytest.skip("the borrowed selection is not vendored")
    selection = load_selection(
        path, roles={"train": BenchmarkSplit.TRAIN, "dev": BenchmarkSplit.FINAL}
    )
    adapter = Tau2BenchmarkAdapter(DATA_ROOT, "airline", selection=selection)
    for role in (BenchmarkSplit.TRAIN, BenchmarkSplit.FINAL):
        for task_id, case in zip(
            adapter.task_ids_for(role), adapter.enumerate_cases(role)
        ):
            assert adapter._task_id_for(case) == task_id


def test_a_selection_naming_a_task_that_does_not_exist_is_refused() -> None:
    with pytest.raises(Tau2AdapterError, match="do not exist"):
        Tau2BenchmarkAdapter(
            DATA_ROOT, "airline", selection={BenchmarkSplit.TRAIN: ["0", "nope"]}
        )
    with pytest.raises(Tau2AdapterError, match="must be nonempty"):
        Tau2BenchmarkAdapter(DATA_ROOT, "airline", selection={BenchmarkSplit.TRAIN: []})


def test_a_selection_file_missing_a_role_is_refused(tmp_path) -> None:
    from rsimem.benchmarks.tau2.adapter import load_selection

    path = tmp_path / "s.json"
    path.write_text('{"train": ["0"]}', encoding="utf-8")
    with pytest.raises(Tau2AdapterError, match="no 'dev' key"):
        load_selection(path, roles={"train": BenchmarkSplit.TRAIN, "dev": BenchmarkSplit.FINAL})


def test_a_task_keeps_one_identity_whichever_role_enumerates_it() -> None:
    """Hashing the role in gave the same task two identities, so a baseline measured in one
    role could not be paired with a candidate measured in another -- which is precisely the
    pairing a headroom check needs."""

    adapter = _adapter("airline")
    train_ids = adapter.task_ids_for(BenchmarkSplit.TRAIN)
    final_ids = adapter.task_ids_for(BenchmarkSplit.FINAL)
    shared = set(train_ids) & set(final_ids)
    if not shared:
        pytest.skip("this domain's roles do not overlap")
    train_cases = {a._task_id_for(c): c.case_id for c in adapter.enumerate_cases(BenchmarkSplit.TRAIN)}
    final_cases = {a._task_id_for(c): c.case_id for c in adapter.enumerate_cases(BenchmarkSplit.FINAL)}
    for task_id in shared:
        assert train_cases[task_id] == final_cases[task_id]


def test_identity_does_not_depend_on_the_role_at_all() -> None:
    adapter = _adapter("retail")
    assert adapter.case_id_for(BenchmarkSplit.TRAIN, "5") == adapter.case_id_for(
        BenchmarkSplit.FINAL, "5"
    )


# -- the product's factors, kept apart --------------------------------------------------


def _fake_reward_info(**checks):
    return type("RewardInfo", (), checks)()


def test_a_criterion_tau2_did_not_apply_is_absent_rather_than_met() -> None:
    """Reporting an unapplied criterion as met would invent a pass out of nothing."""

    assert criterion_summary(_fake_reward_info()) == {}


def test_the_criteria_are_reported_one_by_one_because_the_reward_is_their_product() -> None:
    """Task 7 reached a correct database in 17 of 31 episodes and scored zero in all 31.

    ``reward = 0.0`` cannot distinguish "the agent did the wrong thing" from "the agent did
    the right thing and never said the figure the user asked for", and those two call for
    different fixes.  This is the field that separates them.
    """

    summary = criterion_summary(
        _fake_reward_info(
            db_check=type("DBCheck", (), {"db_match": True})(),
            communicate_checks=[
                type("Check", (), {"met": False}),
                type("Check", (), {"met": True}),
            ],
            nl_assertions=[type("Check", (), {"met": True})],
        )
    )
    assert summary == {"DB": "1/1", "COMMUNICATE": "1/2", "NL_ASSERTION": "1/1"}


def test_action_checks_use_their_own_field_name() -> None:
    """tau2 spells the same idea three ways; reading the wrong attribute would say "0/2"."""

    summary = criterion_summary(
        _fake_reward_info(
            action_checks=[
                type("Check", (), {"action_match": True, "met": False}),
                type("Check", (), {"action_match": True, "met": False}),
            ]
        )
    )
    assert summary == {"ACTION": "2/2"}


# -- how a knowledge domain is handed its corpus ----------------------------------------


def test_a_domain_without_a_corpus_gets_no_constructor_arguments() -> None:
    """airline, retail and telecom build an environment from nothing; passing them a variant
    would be a TypeError at best and a silent no-op at worst."""

    assert environment_kwargs(retrieval_variant=None, task=object()) == {}
    assert environment_kwargs(retrieval_variant="", task=None) == {}


def test_the_variant_and_the_task_travel_together() -> None:
    """``golden_retrieval`` inlines *that task's* required documents, so it needs both.

    The variant is the independent variable of the knowledge-domain comparison; a run that
    silently dropped it would execute every arm under tau2's default and write a results file
    claiming otherwise.
    """

    task = object()
    assert environment_kwargs(retrieval_variant="golden_retrieval", task=task) == {
        "retrieval_variant": "golden_retrieval",
        "task": task,
    }


def test_a_variant_asked_of_a_domain_that_cannot_express_it_is_refused(monkeypatch) -> None:
    """The refusal has to name the variant, because nothing else would show it was dropped.

    Driven through a fake tau2 registry so the check runs in the lean environment too: what is
    being pinned is the adapter's decision, not tau2's constructor.
    """

    import sys
    import types

    adapter = _adapter("airline", retrieval_variant="no_knowledge")
    request = adapter.enumerate_cases(BenchmarkSplit.TRAIN)[0]

    def constructor(**_kwargs):
        raise TypeError("get_environment() got an unexpected keyword argument 'retrieval_variant'")

    tau2 = types.ModuleType("tau2")
    registry_module = types.ModuleType("tau2.registry")
    registry_module.registry = types.SimpleNamespace(
        get_tasks_loader=lambda domain: (lambda _ignored: [types.SimpleNamespace(id="0")]),
        get_env_constructor=lambda domain: constructor,
    )
    user_package = types.ModuleType("tau2.user")
    user_module = types.ModuleType("tau2.user.user_simulator")
    user_module.UserSimulator = object
    monkeypatch.setitem(sys.modules, "tau2", tau2)
    monkeypatch.setitem(sys.modules, "tau2.registry", registry_module)
    monkeypatch.setitem(sys.modules, "tau2.user", user_package)
    monkeypatch.setitem(sys.modules, "tau2.user.user_simulator", user_module)

    with pytest.raises(Tau2AdapterError, match="takes no retrieval variant"):
        adapter.materialize(request)
