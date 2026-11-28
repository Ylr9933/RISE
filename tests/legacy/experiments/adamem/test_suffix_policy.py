"""The operator is the variable: two arms differing only in the suffix policy.

An update activates between the prefix and the suffix, so the episodes it can govern are
already the evaluation ones -- which means a gain lands on persistence and retrieval rather
than on the memory system's operator.  Measured on SM01: the +0.32 came from a preference
extracted by ``learn_a``, which runs under the *root* policy, so the update had nothing to
do with it.

``--suffix-policy root`` runs the identical prefix and performs the identical update, then
governs the suffix with the un-updated policy.  Two runs differing only in that flag hold
the prefix memory, the episodes and the sequence fixed, so the difference between them is
the operator and nothing else.
"""

from __future__ import annotations

import json

import yaml
import pytest

from experiments.adamem.adamem_experiment import AdaMemCondition, AdaMemRunSpec
from experiments.adamem.adamem_launcher import FROZEN_MODEL_ID, run_trajectory
from rsimem.memory_systems.adamem.adapter import AdaMemPolicy


def _source() -> dict[str, object]:
    return {
        "name": "fixture",
        "hermes": {},
        "episodes": [
            {"label": "learn-a", "bucket": "learn", "family_id": "SM01", "task": "task.yaml"},
            {"label": "learn-b", "bucket": "learn", "family_id": "SM01", "task": "task.yaml"},
            {"label": "eval-n1", "bucket": "evaluation", "family_id": "SM01", "task": "task.yaml"},
        ],
    }


def _run(tmp_path, *, suffix_policy: str):
    sequence = tmp_path / "sequence.yaml"
    sequence.write_text(yaml.safe_dump(_source()), encoding="utf-8")
    for name in ("past", "config", "registry", "task.yaml"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    return run_trajectory(
        source_sequence=sequence,
        run=AdaMemRunSpec(
            run_id="arm", condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, replicate=1,
            state_directory="state", trace_directory="trace",
            artifact_directory="artifacts", mem0_collection="collection",
        ),
        condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, cutover_label="learn-a",
        output_root=tmp_path, past_bin=tmp_path / "past", past_root=tmp_path,
        config=tmp_path / "config", registry=tmp_path / "registry",
        base_model=FROZEN_MODEL_ID, meta_agent_model=FROZEN_MODEL_ID,
        base_url="https://example.test/v1", api_key=None, update_budget=1,
        temperature=0.0, dry_run=True, suffix_policy=suffix_policy,
    )


def test_an_unknown_suffix_policy_is_refused(tmp_path) -> None:
    """Fail closed rather than silently defaulting to one of the two arms."""

    with pytest.raises(ValueError, match="suffix policy"):
        _run(tmp_path, suffix_policy="whatever")


def test_a_root_suffix_writes_the_root_policy_and_says_so(tmp_path) -> None:
    """The arm must be self-describing: a reader has to see that no update governed it."""

    _run(tmp_path, suffix_policy="root")

    binding = json.loads((tmp_path / "arm" / "policy_binding.json").read_text())
    assert binding["binding_source"] == "static-writeback-root-declared"
    assert binding["adamem_policy_applied"] is False
    assert binding["reason_code"] == "suffix_policy_declared_root"
    # The update still ran -- it is held fixed across the arms, not skipped.
    assert "update_outcome" in binding
    assert "update_candidate_version" in binding

    root_suffix = json.loads(
        (tmp_path / "arm" / "policies" / "policy_root_suffix.json").read_text()
    )
    assert root_suffix == AdaMemPolicy.root().payload()


def test_the_default_arm_is_unchanged(tmp_path) -> None:
    """``updated`` is the historical behaviour, so the default must not move."""

    _run(tmp_path, suffix_policy="updated")

    assert not (tmp_path / "arm" / "policies" / "policy_root_suffix.json").exists()
    binding = json.loads((tmp_path / "arm" / "policy_binding.json").read_text())
    assert binding["binding_source"] != "static-writeback-root-declared"


def test_both_arms_split_the_same_episodes(tmp_path) -> None:
    """The variable is the policy, so the episodes must not differ between arms."""

    _run(tmp_path, suffix_policy="root")
    root_manifest = yaml.safe_load((tmp_path / "arm" / "manifests" / "suffix.yaml").read_text())

    for path in (tmp_path / "arm", tmp_path / "arm2"):
        if path.exists():
            __import__("shutil").rmtree(path)
    _run(tmp_path, suffix_policy="updated")
    updated_manifest = yaml.safe_load(
        (tmp_path / "arm" / "manifests" / "suffix.yaml").read_text()
    )

    assert [item["label"] for item in root_manifest["episodes"]] == [
        item["label"] for item in updated_manifest["episodes"]
    ]


# -- borrowing a trajectory, so both arms inherit one prefix --------------------------------
#
# Extraction and the update are LLM calls, so two runs given identical inputs still write
# different facts: on SM01 the two arms' prefix memories came out 250 and 232 bytes.  The
# premise "two arms differing only in the suffix policy" therefore holds for the
# configuration and not for the prefix they consume, which is what borrowing fixes -- both
# arms seed from one frozen trajectory and the suffix policy is the only difference.


def _frozen_trajectory(tmp_path):
    """A minimal but real trajectory: the three paths a borrowing run requires."""

    reference = tmp_path / "reference"
    (reference / "hermes_home" / "prefix" / "memories").mkdir(parents=True)
    (reference / "hermes_home" / "prefix" / "memories" / "USER.md").write_text(
        "A durable preference.", encoding="utf-8",
    )
    (reference / "prefix").mkdir(parents=True)
    (reference / "policies").mkdir(parents=True)
    policy = AdaMemPolicy(
        general_policy="Borrowed policy.", by_character=(), version="adamem-borrowed-v1",
    )
    (reference / "policies" / "policy_active.json").write_text(
        json.dumps(policy.payload()), encoding="utf-8",
    )
    (reference / "policy_receipt.json").write_text(json.dumps({
        "split_id": "adamem-split." + "0" * 40,
        "feedback_view": "trajectory_only",
        "parent_policy_version": "adamem-root-v1",
        "candidate_policy_version": "adamem-borrowed-v1",
        "request_digest": "a" * 64,
        "patch_digest": "b" * 64,
        "outcome": "updated",
        "reason_code": "patch_applied",
        "activation": "activated",
        "feedback_channels": ["trajectory"],
    }), encoding="utf-8")
    return reference


def _borrowing_run(tmp_path, reference, *, run_id: str, suffix_policy: str):
    sequence = tmp_path / "sequence.yaml"
    sequence.write_text(yaml.safe_dump(_source()), encoding="utf-8")
    for name in ("past", "config", "registry", "task.yaml"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    return run_trajectory(
        source_sequence=sequence,
        run=AdaMemRunSpec(
            run_id=run_id, condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, replicate=1,
            state_directory="state", trace_directory="trace",
            artifact_directory="artifacts", mem0_collection="collection",
        ),
        condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, cutover_label="learn-a",
        output_root=tmp_path, past_bin=tmp_path / "past", past_root=tmp_path,
        config=tmp_path / "config", registry=tmp_path / "registry",
        base_model=FROZEN_MODEL_ID, meta_agent_model=FROZEN_MODEL_ID,
        base_url="https://example.test/v1", api_key=None, update_budget=1,
        temperature=0.0, dry_run=True, suffix_policy=suffix_policy,
        borrow_trajectory=reference,
    )


def test_both_arms_seed_from_the_same_prefix_home(tmp_path) -> None:
    """The whole point: one prefix artifact, two suffix policies."""

    reference = _frozen_trajectory(tmp_path)
    seen = []
    for run_id, policy in (("arm-updated", "updated"), ("arm-root", "root")):
        _borrowing_run(tmp_path, reference, run_id=run_id, suffix_policy=policy)
        manifest = yaml.safe_load(
            (tmp_path / run_id / "manifests" / "suffix.yaml").read_text()
        )
        seen.append(manifest["episodes"][0]["initial_home_fixture_dir"])

    assert seen[0] == seen[1], "both arms must seed from one home"
    assert seen[0] == str(reference / "hermes_home" / "prefix")


def test_a_borrowed_run_records_where_it_came_from(tmp_path) -> None:
    """A number whose prefix came from somewhere else must say so."""

    reference = _frozen_trajectory(tmp_path)
    _borrowing_run(tmp_path, reference, run_id="arm-root", suffix_policy="root")

    record = json.loads((tmp_path / "arm-root" / "borrowed_trajectory.json").read_text())
    assert record["source"] == str(reference)
    assert record["reason_code"] == "suffix_policy_is_the_only_difference"
    for key in ("hermes_home", "policy", "prefix_traces"):
        assert record[key].startswith(str(reference))


def test_a_borrowed_run_reports_the_borrowed_update_not_its_own(tmp_path) -> None:
    """It did not perform the update, so it must not present itself as having done so."""

    reference = _frozen_trajectory(tmp_path)
    receipt = _borrowing_run(tmp_path, reference, run_id="arm-root", suffix_policy="root")

    assert receipt.candidate_policy_version == "adamem-borrowed-v1"
    assert receipt.outcome == "updated"


def test_a_borrowed_run_does_not_run_a_prefix(tmp_path) -> None:
    """No prefix subprocess means no prefix artifacts of its own to confuse the pair."""

    reference = _frozen_trajectory(tmp_path)
    _borrowing_run(tmp_path, reference, run_id="arm-root", suffix_policy="root")

    assert not (tmp_path / "arm-root" / "prefix").exists()
    assert not (tmp_path / "arm-root" / "hermes_home" / "prefix").exists()


def test_a_trajectory_missing_its_policy_is_refused(tmp_path) -> None:
    """Fail closed with the missing part named, rather than borrowing a partial prefix."""

    reference = _frozen_trajectory(tmp_path)
    (reference / "policies" / "policy_active.json").unlink()

    with pytest.raises(ValueError, match="active policy"):
        _borrowing_run(tmp_path, reference, run_id="arm-root", suffix_policy="root")


# -- phase one of a replicate ---------------------------------------------------------------


def _prefix_only_run(tmp_path, *, run_id: str):
    sequence = tmp_path / "sequence.yaml"
    sequence.write_text(yaml.safe_dump(_source()), encoding="utf-8")
    for name in ("past", "config", "registry", "task.yaml"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    return run_trajectory(
        source_sequence=sequence,
        run=AdaMemRunSpec(
            run_id=run_id, condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, replicate=1,
            state_directory="state", trace_directory="trace",
            artifact_directory="artifacts", mem0_collection="collection",
        ),
        condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, cutover_label="learn-a",
        output_root=tmp_path, past_bin=tmp_path / "past", past_root=tmp_path,
        config=tmp_path / "config", registry=tmp_path / "registry",
        base_model=FROZEN_MODEL_ID, meta_agent_model=FROZEN_MODEL_ID,
        base_url="https://example.test/v1", api_key=None, update_budget=1,
        temperature=0.0, dry_run=True, prefix_only=True,
    )


def test_prefix_only_stops_before_the_suffix(tmp_path) -> None:
    """Phase one produces the artifact a suffix pair borrows, and nothing else."""

    _prefix_only_run(tmp_path, run_id="rep-1")

    assert (tmp_path / "rep-1" / "prefix_only.json").is_file()
    assert not (tmp_path / "rep-1" / "manifests" / "suffix.yaml").exists()
    assert not (tmp_path / "rep-1" / "suffix").exists()


def test_prefix_only_names_the_three_paths_a_borrower_needs(tmp_path) -> None:
    """The record is what the two suffix arms are pointed at."""

    _prefix_only_run(tmp_path, run_id="rep-1")

    record = json.loads((tmp_path / "rep-1" / "prefix_only.json").read_text())
    assert record["reason_code"] == "phase_one_of_a_borrowed_pair"
    for key in ("policy", "hermes_home", "prefix_traces"):
        assert record[key].startswith(str(tmp_path / "rep-1"))


def test_prefix_only_and_borrowing_together_are_refused(tmp_path) -> None:
    """A borrowing run has no prefix to stop after, so the combination is a mistake."""

    reference = _frozen_trajectory(tmp_path)
    sequence = tmp_path / "sequence.yaml"
    sequence.write_text(yaml.safe_dump(_source()), encoding="utf-8")
    for name in ("past", "config", "registry", "task.yaml"):
        (tmp_path / name).write_text(name, encoding="utf-8")

    with pytest.raises(ValueError, match="no prefix to stop after"):
        run_trajectory(
            source_sequence=sequence,
            run=AdaMemRunSpec(
                run_id="arm", condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, replicate=1,
                state_directory="state", trace_directory="trace",
                artifact_directory="artifacts", mem0_collection="collection",
            ),
            condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY, cutover_label="learn-a",
            output_root=tmp_path, past_bin=tmp_path / "past", past_root=tmp_path,
            config=tmp_path / "config", registry=tmp_path / "registry",
            base_model=FROZEN_MODEL_ID, meta_agent_model=FROZEN_MODEL_ID,
            base_url="https://example.test/v1", api_key=None, update_budget=1,
            temperature=0.0, dry_run=True, prefix_only=True,
            borrow_trajectory=reference,
        )
