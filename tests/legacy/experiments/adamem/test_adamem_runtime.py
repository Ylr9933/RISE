from pathlib import Path

import pytest

from rsimem.memory_systems.adamem.adapter import AdaMemFeedbackView, AdaMemPolicy, update_policy
from experiments.adamem.adamem_experiment import AdaMemCondition, AdaMemRunSpec
from experiments.adamem.adamem_launcher import (
    FROZEN_MODEL_ID,
    _past_environment,
    _past_command,
    _require_accepted_phase,
    compare_run_manifests,
    run_trajectory,
)
from experiments.adamem.adamem_runtime import (
    AdaMemPolicyReceipt,
    build_pure_process_feedback,
    materialize_phase_manifest,
    split_family_manifest,
)


def _source() -> dict[str, object]:
    return {
        "name": "fixture",
        "hermes": {},
        "episodes": [
            {"label": "learn-a", "bucket": "learn", "family_id": "SM01"},
            {"label": "learn-b", "bucket": "learn", "family_id": "SM01"},
            {"label": "eval-n1", "bucket": "evaluation", "family_id": "SM01"},
            {"label": "control", "bucket": "control", "family_id": "SM01"},
        ],
    }


def test_split_requires_explicit_learning_cutover_and_filters_controls() -> None:
    split = split_family_manifest(_source(), cutover_label="learn-a")
    assert [item["label"] for item in split.prefix_episodes] == ["learn-a"]
    assert [item["label"] for item in split.suffix_episodes] == ["learn-b", "eval-n1"]
    suffix = materialize_phase_manifest(_source(), split=split, phase="suffix", initial_home_fixture_dir="seed")
    assert suffix["episodes"][0]["initial_home_fixture_dir"] == "seed"
    assert suffix["hermes"]["reasoning_effort"] == "none"
    assert all(item["shared_cold_run"] is False for item in suffix["episodes"])
    with pytest.raises(ValueError, match="cutover"):
        split_family_manifest(_source(), cutover_label="control")


def test_static_manifest_accepts_an_evaluation_only_suffix() -> None:
    source = _source()
    source["episodes"] = source["episodes"][:3]
    split = split_family_manifest(
        source, cutover_label="learn-b", require_post_update_learning=False,
    )
    assert [item["label"] for item in split.suffix_episodes] == ["eval-n1"]
    assert split.require_post_update_learning is False
    with pytest.raises(ValueError, match="post-update"):
        split_family_manifest(source, cutover_label="learn-b")


def test_feedback_is_trajectory_only_and_excludes_grading(tmp_path: Path) -> None:
    trace = tmp_path / "trace.jsonl"
    trace.write_text(
        '{"type":"message","message":{"role":"user","content":[{"type":"text","text":"hello"}]}}\n'
        '{"type":"message","message":{"role":"assistant","content":[{"type":"text","text":"visible"}]}}\n'
        '{"type":"runtime_request","payload":{"name":"memory"}}\n'
        '{"type":"grading_result","scores":{"official_score":1}}\n',
        encoding="utf-8",
    )
    feedback = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        trace_paths=[trace],
    )
    assert set(feedback) == {"messages", "tool_calls", "visible_output"}
    assert feedback["visible_output"] == ["visible"]
    assert "grading_result" not in str(feedback)


def test_feedback_rejects_non_trajectory_views(tmp_path: Path) -> None:
    trace = tmp_path / "trace.jsonl"
    trace.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="trajectory_only"):
        build_pure_process_feedback(
            feedback_view=AdaMemFeedbackView.FULL_TRAJECTORY,
            trace_paths=[trace],
        )


def test_feedback_rejects_forbidden_content_keys(tmp_path: Path) -> None:
    trace = tmp_path / "trace.jsonl"
    trace.write_text(
        '{"type":"message","message":{"role":"tool","content":'
        '[{"type":"text","text":"ok","task_score":1}]}}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="forbidden"):
        build_pure_process_feedback(
            feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
            trace_paths=[trace],
        )


def test_policy_receipt_binds_update_to_split() -> None:
    split = split_family_manifest(_source(), cutover_label="learn-a")
    parent = AdaMemPolicy.root()
    result = update_policy(
        parent=parent,
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        feedback={"messages": [], "tool_calls": [], "visible_output": []},
        reflect=lambda _: '{"general_policy":"Keep durable preferences."}',
    )
    receipt = AdaMemPolicyReceipt.from_update(split=split, result=result)
    assert receipt.split_id == split.split_id
    assert receipt.activation == "activated"
    assert receipt.payload()["schema"] == "rsimem-adamem-runtime-v1"


def test_launcher_rejects_incomplete_usage_and_preserves_port_isolation(tmp_path: Path) -> None:
    root = tmp_path / "phase"
    root.mkdir()
    (root / "sequence_results.json").write_text(
        '{"episodes":[{"task_id":"SM01","token_usage":{"model_usage_complete":true}}]}',
        encoding="utf-8",
    )
    _require_accepted_phase(root)
    (root / "sequence_results.json").write_text(
        '{"episodes":[{"task_id":"SM01","token_usage":{"model_usage_complete":false}}]}',
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="incomplete model usage for SM01"):
        _require_accepted_phase(root)
    command = _past_command(
        past_bin=Path("past-bench"), past_root=Path("past-root"),
        sequence=Path("phase.yaml"), trace_dir=Path("trace"), config=Path("config"),
        registry=Path("registry"), model="model", api_key="test-key",
        base_url="https://example.test/v1",
        policy_path=None, port_offset=1000,
    )
    assert command[command.index("--agent") + 1] == "hermes"
    assert "--compare-no-persistence" in command
    assert "--persistence-variant" not in command
    assert command[command.index("--api-key") + 1] == "test-key"
    assert command[command.index("--port-offset") + 1] == "1000"
    isolated = _past_command(
        past_bin=Path("past-bench"), past_root=Path("past-root"), sequence=Path("phase.yaml"),
        trace_dir=Path("trace"), config=Path("config"), registry=Path("registry"), model="model",
        api_key="test-key", base_url="https://example.test/v1", policy_path=None,
        port_offset=1000,
        state_dir=Path("state"), hermes_home_dir=Path("home"), artifact_dir=Path("artifacts"),
    )
    assert "--rsimem-state-dir" in isolated


def test_past_environment_routes_session_search_to_frozen_luna_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GPT_LUNA_API_KEY", "agent-key")
    environment = _past_environment(
        base_url="https://provider.example/v1", api_key="run-key",
    )
    assert environment["AUXILIARY_SESSION_SEARCH_BASE_URL"] == "https://provider.example/v1"
    assert environment["AUXILIARY_SESSION_SEARCH_MODEL"] == FROZEN_MODEL_ID
    assert environment["AUXILIARY_SESSION_SEARCH_API_KEY"] == "run-key"
    assert environment["ANTHROPIC_API_KEY"] == "run-key"


def test_launcher_rejects_base_meta_model_drift_before_execution(tmp_path: Path) -> None:
    sequence = tmp_path / "sequence.yaml"
    sequence.write_text("name: fixture\nepisodes: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="matching base/meta models"):
        run_trajectory(
            source_sequence=sequence,
            run=AdaMemRunSpec(
                run_id="run", condition=AdaMemCondition.MEM0_STATIC, replicate=1,
                state_directory="state", trace_directory="trace", artifact_directory="artifacts",
                mem0_collection="collection",
            ),
            condition=AdaMemCondition.MEM0_STATIC, cutover_label="learn", output_root=tmp_path,
            past_bin=tmp_path / "past", past_root=tmp_path, config=tmp_path / "config",
            registry=tmp_path / "registry", base_model="gpt-5.6-terra",
            # deliberately a different model: this test asserts the launcher
            # refuses a base/meta mismatch before it executes anything
            meta_agent_model="gpt-5.4", base_url="https://example.test/v1", api_key=None,
            update_budget=1, temperature=0.0, dry_run=True,
        )


def test_static_manifest_uses_one_complete_family_manifest(tmp_path: Path) -> None:
    source = _source()
    for episode in source["episodes"]:
        episode["task"] = "task.yaml"
    sequence = tmp_path / "sequence.yaml"
    sequence.write_text(__import__("yaml").safe_dump(source), encoding="utf-8")
    for name in ("past", "config", "registry"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    run = AdaMemRunSpec(
        run_id="static-b0", condition=AdaMemCondition.MEM0_STATIC, replicate=1,
        state_directory="state", trace_directory="trace", artifact_directory="artifacts",
        mem0_collection="collection",
    )
    receipt = run_trajectory(
        source_sequence=sequence, run=run, condition=AdaMemCondition.MEM0_STATIC,
        cutover_label="learn-a", output_root=tmp_path, past_bin=tmp_path / "past",
        past_root=tmp_path, config=tmp_path / "config", registry=tmp_path / "registry",
        base_model=FROZEN_MODEL_ID, meta_agent_model=FROZEN_MODEL_ID,
        base_url="https://example.test/v1", api_key=None, update_budget=1,
        temperature=0.0, dry_run=True,
    )
    manifest = __import__("yaml").safe_load(
        (tmp_path / "static-b0" / "manifests" / "static.yaml").read_text()
    )
    assert receipt.outcome == "static"
    assert [item["label"] for item in manifest["episodes"]] == [
        "learn-a", "learn-b", "eval-n1", "control",
    ]
    assert not (tmp_path / "static-b0" / "manifests" / "prefix.yaml").exists()


def _native_attempt(tmp_path: Path, *, run_id: str) -> tuple[AdaMemPolicyReceipt, dict[str, object], dict[str, object]]:
    import json

    run = AdaMemRunSpec(
        run_id=run_id, condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY,
        replicate=1, state_directory="state", trace_directory="trace",
        artifact_directory="artifacts", mem0_collection="collection",
    )
    receipt = run_trajectory(
        source_sequence=tmp_path / "sequence.yaml", run=run, condition=run.condition,
        cutover_label="learn-a", output_root=tmp_path, past_bin=tmp_path / "past",
        past_root=tmp_path, config=tmp_path / "config", registry=tmp_path / "registry",
        base_model=FROZEN_MODEL_ID, meta_agent_model=FROZEN_MODEL_ID,
        base_url="https://example.test/v1", api_key=None, update_budget=1,
        temperature=0.0, dry_run=True, native_hermes=True,
    )
    binding = json.loads((tmp_path / run.run_id / "policy_binding.json").read_text(encoding="utf-8"))
    manifest = json.loads((tmp_path / run.run_id / "run_manifest.json").read_text(encoding="utf-8"))
    return receipt, binding, manifest


def _write_native_sequence(tmp_path: Path, signals: list[str]) -> None:
    import yaml

    source = _source()
    for episode, signal in zip(source["episodes"], signals):
        episode["task"] = "task.yaml"
        episode["expected_persistence_signal"] = signal
    (tmp_path / "sequence.yaml").write_text(yaml.safe_dump(source), encoding="utf-8")
    for name in ("past", "config", "registry"):
        (tmp_path / name).write_text(name, encoding="utf-8")


def test_native_trajectory_attempts_update_for_nonsemantic_surface(tmp_path: Path) -> None:
    """A non-semantic declared surface is a label, never an abstention trigger."""
    _write_native_sequence(tmp_path, ["session_search"] * 4)
    receipt, binding, manifest = _native_attempt(tmp_path, run_id="native-nonsemantic")
    assert receipt.outcome == "no_update"
    assert binding["binding_source"] == "hermes-native-adamem"
    assert binding["adamem_policy_applied"] is True
    assert manifest["declared_persistence_surfaces"] == ["session_search"]
    assert manifest["declared_surface_is_semantic_only"] is False
    assert manifest["output_decision_gate"] == "none"


def test_native_trajectory_attempts_update_for_mixed_surface(tmp_path: Path) -> None:
    """Mixed declared surfaces cannot split replicates into abstain/attempt."""
    _write_native_sequence(tmp_path, ["memory", "session_search", "memory", "session_search"])
    receipt, binding, manifest = _native_attempt(tmp_path, run_id="native-mixed")
    assert receipt.outcome == "no_update"
    assert binding["binding_source"] == "hermes-native-adamem"
    assert binding["adamem_policy_applied"] is True
    assert manifest["declared_persistence_surfaces"] == ["memory", "session_search"]
    assert manifest["declared_surface_is_semantic_only"] is False


def test_native_semantic_dry_run_uses_trajectory_only_feedback(tmp_path: Path) -> None:
    source = _source()
    for episode in source["episodes"]:
        episode["task"] = "task.yaml"
        episode["expected_persistence_signal"] = "memory"
    sequence = tmp_path / "sequence.yaml"
    sequence.write_text(__import__("yaml").safe_dump(source), encoding="utf-8")
    for name in ("past", "config", "registry"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    run = AdaMemRunSpec(
        run_id="native-semantic-dry-run", condition=AdaMemCondition.ADAMEM_FULL_TRAJECTORY,
        replicate=1, state_directory="state", trace_directory="trace",
        artifact_directory="artifacts", mem0_collection="collection",
    )
    receipt = run_trajectory(
        source_sequence=sequence, run=run, condition=run.condition,
        cutover_label="learn-a", output_root=tmp_path, past_bin=tmp_path / "past",
        past_root=tmp_path, config=tmp_path / "config", registry=tmp_path / "registry",
        base_model=FROZEN_MODEL_ID, meta_agent_model=FROZEN_MODEL_ID,
        base_url="https://example.test/v1", api_key=None, update_budget=1,
        temperature=0.0, dry_run=True, native_hermes=True,
    )
    feedback = __import__("json").loads(
        (tmp_path / run.run_id / "feedback_request.json").read_text(encoding="utf-8")
    )
    assert receipt.outcome == "no_update"
    assert feedback["feedback_view"] == AdaMemFeedbackView.TRAJECTORY_ONLY.value


def test_suffix_materialization_does_not_require_process_local_history_anchor() -> None:
    source = _source()
    source["episodes"][1]["history_mode"] = "from_anchor"
    source["episodes"][1]["history_load_anchor"] = "anchor"
    split = split_family_manifest(source, cutover_label="learn-a")
    suffix = materialize_phase_manifest(source, split=split, phase="suffix", initial_home_fixture_dir="prefix-home")
    assert suffix["episodes"][0]["history_mode"] == "continue"
    assert suffix["episodes"][0]["history_load_anchor"] == ""


def test_no_update_retains_static_root_binding(tmp_path: Path) -> None:
    split = split_family_manifest(_source(), cutover_label="learn-a")
    parent = AdaMemPolicy.root()
    result = update_policy(
        parent=parent, feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        feedback={"messages": [], "tool_calls": [], "visible_output": []},
        reflect=lambda _: "{}",
    )
    receipt = AdaMemPolicyReceipt.from_update(split=split, result=result)
    assert receipt.outcome == "no_update"
    assert receipt.candidate_policy_version == receipt.parent_policy_version


def test_run_manifest_allows_only_condition_identity_differences(tmp_path: Path) -> None:
    common = {
        "schema": "rsimem-adamem-run-manifest-v1", "protocol_id": "adamem-trajectory-baseline-v1",
        "run_id": "a", "condition": "B0_mem0_static", "feedback_view": None,
        "source_sequence_digest": "a" * 64, "split_id": "split", "base_model": "gpt-5.6-terra",
        "meta_agent_model": "gpt-5.6-terra", "temperature": 0.0, "update_budget": 1,
        "policy_update_space": "versioned_semantic_extraction_policy_only",
        "mem0_backend": "static-writeback-hermes-v1", "past_bin_digest": "b" * 64,
        "config_digest": "c" * 64, "registry_digest": "d" * 64, "port_offset": 1000,
    }
    left = tmp_path / "left.json"; right = tmp_path / "right.json"
    left.write_text(__import__("json").dumps(common), encoding="utf-8")
    other = dict(common); other.update(run_id="b", condition="B2_mem0_adamem_full_trajectory", feedback_view="full_trajectory", port_offset=1100)
    right.write_text(__import__("json").dumps(other), encoding="utf-8")
    assert set(compare_run_manifests(left, right)) == {"run_id", "condition", "feedback_view", "port_offset"}
    other["base_model"] = "gpt-5.4"
    right.write_text(__import__("json").dumps(other), encoding="utf-8")
    with pytest.raises(ValueError, match="identity drift"):
        compare_run_manifests(left, right)
