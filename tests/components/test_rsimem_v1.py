"""Comprehensive unit and integration tests for RSIMem v1 (SOTA-upgraded).

Exercises every module under ``rsimem.memory_systems.rsimem_v1`` (schema, diagnosis,
retrieval, compiler, consolidation, verifier, runtime, tau2 contribution) plus
``experiments.rsimem_v1`` comparison and launcher utilities, including all SOTA
mechanisms synthesized from audited open-source systems.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.rsimem_v1.compare_v0_v1 import (
    compare_past_reports,
    compare_tau2_arms,
    mcnemar_exact_p,
    render_markdown,
)
from experiments.rsimem_v1.past_v1_launcher import (
    SUITES,
    VARIANT_SPECS,
    build_agent_registry_payload,
    build_evolve_command,
    resolve_agent_name,
    resolve_families,
)
from rsimem.memory_systems.registry import RSIMEM_V1_CAPABILITY, capability_for
from rsimem.memory_systems.rsimem_v1 import (
    CardCompileError,
    CardOperation,
    CardOperationKind,
    CardStatus,
    CardStore,
    CardTag,
    CardTagKind,
    ConsolidationAction,
    EpisodeTraceInput,
    FailureMode,
    HeuristicCardCompiler,
    HttpCardCompiler,
    HttpCatalogReranker,
    HybridRetriever,
    LifecycleDiagnoser,
    LocalHashEmbedder,
    MemoryCard,
    MemoryCardKind,
    RSIMemV1Config,
    RSIMemV1Runtime,
    ReplayVerificationGate,
    V1AblationConfig,
    assert_pure_process_payload,
    rsimem_v1_contribution,
)
from rsimem.memory_systems.rsimem_v1.compiler import (
    build_compiler_payload,
    extract_first_json_object,
    parse_compile_output,
    parse_compiled_cards,
)
from rsimem.memory_systems.rsimem_v1.consolidation import CardStore as ConsolidationCardStore
from rsimem.memory_systems.rsimem_v1.diagnosis import LifecycleDiagnoser as M1Diagnoser
from rsimem.memory_systems.rsimem_v1.retrieval import cosine_similarity, tokenize
from rsimem.memory_systems.rsimem_v1.runtime import RSIMemV1Runtime as V1Runtime
from rsimem.memory_systems.rsimem_v1.schema import RSIMEM_V1_SCHEMA
from rsimem.memory_systems.rsimem_v1.verifier import ReplayVerificationGate as M4Verifier


def test_registry_declares_rsimem_v1_multi_kind_capability() -> None:
    cap = capability_for("rsimem_v1")
    assert cap == RSIMEM_V1_CAPABILITY
    assert cap.supports("semantic")
    assert cap.supports("episodic")
    assert cap.supports("procedural")
    assert RSIMEM_V1_SCHEMA == "rsimem-v1-memory-card-v1"


def test_pure_process_guard_blocks_singular_and_plural_forbidden_keys() -> None:
    assert_pure_process_payload({"case_id": "c1", "messages": [{"role": "user", "content": "hi"}]})
    for bad_key in ("score", "scores", "gold_answer", "grader", "required_documents"):
        with pytest.raises(ValueError, match="forbidden field"):
            assert_pure_process_payload({"nested": {bad_key: 1}})


def test_m1_diagnoser_routes_each_failure_breakpoint_and_memskill_retrieval_miss() -> None:
    diagnoser = M1Diagnoser()

    # 1. Episodic pull miss -> episodic_cue (never semantic)
    ep = diagnoser.diagnose(
        EpisodeTraceInput(
            case_id="ep1",
            prompt="Check our prior session approval decision for the staging pilot.",
            tools=(),
            outcome_status="failed",
        )
    )
    assert ep.failure_mode is FailureMode.EPISODIC_PULL_MISS
    assert ep.target_kinds == (MemoryCardKind.EPISODIC_CUE,)
    assert ep.root_cause_bucket == "storage_failure"

    # 2. tau2 Task-7 style application/communicate error -> procedural_skill
    app = diagnoser.diagnose(
        EpisodeTraceInput(
            case_id="air7",
            prompt="Tell me the total cost of my upcoming flights.",
            tools=("get_user_details", "get_reservation_details"),
            outcome_status="failed",
            reward=0.0,
            db_match=True,
            criteria={"DB": "1/1", "COMMUNICATE": "0/1"},
        )
    )
    assert app.failure_mode is FailureMode.RULE_APPLICATION_ERROR
    assert app.target_kinds == (MemoryCardKind.PROCEDURAL_SKILL,)

    # 3. MemSkill retrieval-failure separation: relevant card ALREADY exists in store,
    #    was NOT injected -> RETRIEVAL_MISS_EXISTING_CARD targeting in-place REFINE!
    existing_sop = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Data pipeline triage workflow",
        entity="pipeline-alpha",
        trigger="narrow legacy cron trigger",
        content="Inspect upstream dependency health before restarting stalled data pipeline stages.",
        steps=("Check upstream dependency health", "Restart stalled stage"),
        source_case="old_case",
    )
    ret_miss = diagnoser.diagnose(
        EpisodeTraceInput(
            case_id="pc_miss",
            prompt="Inspect upstream dependency health for stalled data pipeline stages.",
            injected_card_ids=(),
            outcome_status="failed",
        ),
        active_cards=(existing_sop,),
    )
    assert ret_miss.failure_mode is FailureMode.RETRIEVAL_MISS_EXISTING_CARD
    assert ret_miss.root_cause_bucket == "retrieval_failure"
    assert ret_miss.refine_target_ids == (existing_sop.card_id,)

    # 4. MemP memory-quality failure: injected procedural card failed -> refine_target_ids set
    qual_fail = diagnoser.diagnose(
        EpisodeTraceInput(
            case_id="pc_fail_with_card",
            prompt="Run pipeline triage SOP before restarting stage.",
            injected_card_ids=(existing_sop.card_id,),
            outcome_status="failed",
            num_errors=1,
        ),
        active_cards=(existing_sop,),
    )
    assert qual_fail.root_cause_bucket == "memory_quality_failure"
    assert qual_fail.refine_target_ids == (existing_sop.card_id,)

    # 5. Diagnosis ablation disabled -> collapses blindly to semantic_rule (v0)
    abl = diagnoser.diagnose(
        EpisodeTraceInput(
            case_id="ep1",
            prompt="Check prior session exception decision.",
            outcome_status="failed",
        ),
        enable_diagnosis=False,
    )
    assert abl.target_kinds == (MemoryCardKind.SEMANTIC_RULE,)


def test_m2_compiler_surgical_ops_ace_tags_and_fail_closed_validation() -> None:
    # Legacy cards format remains backwards-compatible
    noisy = 'Looking at step [1], here is the card:\n```json\n{"cards": [{"kind": "procedural_skill", "title": "Verify totals", "trigger": "multiple reservations total cost", "content": "Sum every active reservation", "prechecks": ["fetch all reservations"], "steps": ["filter upcoming", "sum with calculate"], "verification_checks": ["confirm count matches"]}]}\n```'
    obj = extract_first_json_object(noisy)
    assert len(obj["cards"]) == 1

    cards = parse_compiled_cards(
        raw_content=noisy,
        source_case="air_7",
        allowed_kinds=(MemoryCardKind.PROCEDURAL_SKILL,),
        limit=2,
        structured=True,
    )
    assert len(cards) == 1
    assert cards[0].kind is MemoryCardKind.PROCEDURAL_SKILL
    assert "Verify before answering:" in cards[0].render_compact()

    with pytest.raises(CardCompileError):
        extract_first_json_object("no json here [1]")

    # New SOTA format: ACE card_tags + surgical operations + ALTK-Evolve fail-closed ID filtering
    sota_reply = json.dumps({
        "card_tags": [
            {"card_id": "v1.real_injected", "tag": "harmful", "reason": "missed fee check"},
            {"card_id": "v1.hallucinated_id", "tag": "helpful", "reason": "should be dropped"},
        ],
        "operations": [
            {
                "op": "refine",
                "target_id": "v1.real_injected",
                "reason": "add fee verification step",
                "card": {
                    "kind": "procedural_skill",
                    "title": "Verify totals and fees",
                    "trigger": "multiple reservations total cost calculation",
                    "negative_trigger": "single cancelled booking",
                    "content": "Sum every active reservation including fees",
                    "rationale": "Previous run omitted baggage fees",
                    "predicted_effect": "Exact total matches policy",
                    "steps": ["Fetch reservations", "Include fees", "Sum with calculate"],
                    "supersedes": ["v1.fake_super_id"],
                },
            },
            {
                "op": "retire",
                "target_id": "v1.nonexistent_target",
                "reason": "fabricated target must fail closed",
            },
        ],
    })
    parsed = parse_compile_output(
        raw_content=sota_reply,
        source_case="air_7",
        allowed_kinds=(MemoryCardKind.PROCEDURAL_SKILL,),
        limit=2,
        structured=True,
        valid_active_ids=frozenset({"v1.real_injected"}),
        injected_ids=("v1.real_injected",),
    )
    # Hallucinated tag ID dropped, fabricated retire target dropped, fabricated supersedes stripped!
    assert len(parsed.card_tags) == 1
    assert parsed.card_tags[0].card_id == "v1.real_injected"
    assert parsed.card_tags[0].tag is CardTagKind.HARMFUL
    assert len(parsed.operations) == 1
    assert parsed.operations[0].op is CardOperationKind.REFINE
    assert parsed.operations[0].card is not None
    assert parsed.operations[0].card.supersedes == ()
    assert parsed.operations[0].card.negative_trigger == "single cancelled booking"

    # HttpCardCompiler records token usage via injected request_executor
    compiler = HttpCardCompiler(
        base_url="https://example.invalid/v1",
        api_key="test",
        model="new-model-x",
        request_executor=lambda payload: {
            "choices": [{"message": {"content": noisy}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 300, "completion_tokens": 120, "total_tokens": 420},
        },
    )
    trace = EpisodeTraceInput(
        case_id="air_7",
        prompt="Compute total cost across multiple reservations.",
        outcome_status="failed",
        criteria={"DB": "1/1", "COMMUNICATE": "0/1"},
    )
    diag = LifecycleDiagnoser().diagnose(trace)
    sys_p, usr_p = build_compiler_payload(
        trace=trace, diagnosis=diag, related_cards=(), update_history=(), config=RSIMemV1Config()
    )
    assert "procedural_skill" in sys_p
    assert "negative_trigger" in sys_p
    assert "air_7" in usr_p

    out = compiler.compile(
        trace=trace, diagnosis=diag, related_cards=(), update_history=(), config=RSIMemV1Config()
    )
    assert len(out) == 1
    assert compiler.total_tokens == 420


def test_m3_hybrid_retriever_ttl_neg_trigger_links_and_llm_reranker() -> None:
    embedder = LocalHashEmbedder()
    retriever = HybridRetriever(embedder=embedder)
    assert cosine_similarity(embedder.embed("pipeline triage"), embedder.embed("pipeline triage")) > 0.99
    assert "pipeline" in tokenize("Pipeline triage SOP")

    # 1. Expired card (Hermes+ TTL) is never retrieved
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    c_expired = MemoryCard(
        kind=MemoryCardKind.SEMANTIC_RULE,
        title="Expired temporary override",
        entity="project-atlas",
        trigger="project atlas report table format",
        expires_at=past,
        content="Skip table format for yesterday only.",
        source_case="sm06",
    )
    # 2. Negative trigger (ReasoningBank) suppresses out-of-scope query
    c_binding = MemoryCard(
        kind=MemoryCardKind.SEMANTIC_RULE,
        title="Atlas markdown table rule",
        entity="project-atlas",
        trigger="project atlas weekly status report format",
        negative_trigger="raw csv export or json api payload",
        binding=True,
        content="Always format project atlas weekly status reports as a markdown table.",
        source_case="sm07",
    )
    # 3. A-MEM 1-hop linked neighbor expansion
    c_neighbor = MemoryCard(
        kind=MemoryCardKind.EPISODIC_CUE,
        title="Atlas owner roster lookup",
        entity="project-atlas",
        trigger="project atlas owner roster lookup history",
        content="Verify current owners via session_search.",
        search_queries=("project atlas owner roster",),
        source_case="ep_atlas",
    )
    c_binding_linked = MemoryCard.from_json({
        **c_binding.to_json(),
        "links": [c_neighbor.card_id],
    })

    cfg = RSIMemV1Config()
    hits = retriever.retrieve(
        query="Prepare the project-atlas weekly status report format.",
        cards=(c_expired, c_binding_linked, c_neighbor),
        config=cfg,
    )
    hit_ids = [h.card.card_id for h in hits]
    assert c_expired.card_id not in hit_ids
    assert c_binding_linked.card_id in hit_ids
    assert c_neighbor.card_id in hit_ids  # pulled via A-MEM 1-hop link / entity!

    # Out-of-scope query matching negative_trigger suppresses c_binding_linked
    neg_hits = retriever.retrieve(
        query="Generate a raw csv export or json api payload for project-atlas weekly status report.",
        cards=(c_binding_linked,),
        config=cfg,
    )
    assert neg_hits == ()

    # Disabling negative trigger ablation restores injection on the excluded query
    no_neg_cfg = RSIMemV1Config(ablation=V1AblationConfig(enable_neg_trigger=False))
    no_neg_hits = retriever.retrieve(
        query="Generate a raw csv export or json api payload for project-atlas weekly status report.",
        cards=(c_binding_linked,),
        config=no_neg_cfg,
    )
    assert len(no_neg_hits) == 1

    # 4. Zero-embedding LLM Catalog Router enables semantic far-transfer (zero lexical overlap!)
    c_far = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Itinerary rerouting protocol",
        trigger="modifying flight origin or destination city",
        content="Cancel existing booking and create a new reservation; never call update_reservation_flights.",
        steps=("Cancel booking", "Rebook new itinerary"),
        source_case="air_far",
    )
    reranker = HttpCatalogReranker(
        base_url="https://example.invalid/v1",
        api_key="test",
        model="same-base-model",
        request_executor=lambda payload: {
            "choices": [{
                "message": {
                    "content": json.dumps({"selected_ids": [c_far.card_id, "v1.fabricated_id"]})
                }
            }],
            "usage": {"total_tokens": 95},
        },
    )
    far_retriever = HybridRetriever(embedder=embedder, reranker=reranker)
    # Query uses completely different phrasing ("depart from Boston instead of JFK")
    far_cfg = RSIMemV1Config(ablation=V1AblationConfig(enable_llm_rerank=True))
    far_hits = far_retriever.retrieve(
        query="I want to leave from Boston instead of New York tomorrow.",
        cards=(c_far, c_binding),
        config=far_cfg,
    )
    assert [h.card.card_id for h in far_hits] == [c_far.card_id]
    assert far_hits[0].llm_selected is True
    assert reranker.total_tokens == 95


def test_m4_consolidation_refine_ace_credit_f4_propagation_and_sim_ledger(tmp_path: Path) -> None:
    embedder = LocalHashEmbedder()
    retriever = HybridRetriever(embedder=embedder)
    verifier = M4Verifier(retriever)
    store = ConsolidationCardStore(tmp_path / "store", embedder=embedder)
    cfg = RSIMemV1Config()

    # 1. Verifier rejects overfitted IDs, self-contradicting negative triggers, and unknown supersedes
    bad = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Fix order #W998877",
        trigger="refund order #W998877 for alice@example.com",
        content="Always refund #W998877",
        steps=("Call refund on #W998877",),
        source_case="c1",
    )
    v_bad = verifier.verify(
        candidate=bad,
        trace=EpisodeTraceInput(case_id="c1", prompt="refund order #W998877"),
        active_cards=(),
        passed_anchors=(),
        config=cfg,
    )
    assert not v_bad.accepted
    assert "overfitted_instance_identifier_detected" in v_bad.reasons

    self_contradict = MemoryCard(
        kind=MemoryCardKind.SEMANTIC_RULE,
        title="Contradictory rule",
        trigger="airline baggage refund policy calculation",
        negative_trigger="airline baggage refund policy calculation",
        content="Always waive baggage fees on eligible tickets.",
        source_case="c_contra",
    )
    v_contra = verifier.verify(
        candidate=self_contradict,
        trace=EpisodeTraceInput(case_id="c_contra", prompt="airline baggage refund policy calculation"),
        active_cards=(),
        passed_anchors=(),
        config=cfg,
    )
    assert not v_contra.accepted
    assert "negative_trigger_contradicts_source_episode" in v_contra.reasons

    # 2. MemP in-place REFINE increments version & preserves revision_history (ALTK-Evolve)
    sop_v1 = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Pipeline triage SOP",
        entity="pipeline-core",
        trigger="pipeline triage stalled stage",
        content="Check upstream health first.",
        steps=("Inspect upstream",),
        source_case="pc1",
    )
    store.consolidate_and_commit(sop_v1, config=cfg)

    sop_patch = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Pipeline triage SOP",
        entity="pipeline-core",
        trigger="pipeline triage stalled stage recovery",
        content="Check upstream health and verify metrics before restart.",
        steps=("Inspect upstream", "Verify error budget before restart"),
        source_case="pc2",
    )
    d_ref = store.apply_operation(
        CardOperation(op=CardOperationKind.REFINE, target_id=sop_v1.card_id, card=sop_patch),
        config=cfg,
    )
    assert d_ref.action is ConsolidationAction.REFINE
    assert d_ref.committed_card is not None
    assert d_ref.committed_card.version == 2
    assert f"v1:{sop_v1.card_id}" in d_ref.committed_card.revision_history
    assert len(store.load_active()) == 1

    # 3. ACE per-card credit spares NEUTRAL cards during a failed episode + MemQ F4 propagation
    innocent = MemoryCard(
        kind=MemoryCardKind.SEMANTIC_RULE,
        title="Innocent rule",
        trigger="general formatting",
        content="Keep bullet points concise.",
        source_case="sm_ok",
    )
    culprit = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Faulty derived skill",
        trigger="faulty workflow step",
        content="Derived faulty workflow step.",
        steps=("Do wrong step",),
        derived_from=(d_ref.committed_card.card_id,),
        source_case="pc_child",
    )
    store.consolidate_and_commit(innocent, config=cfg)
    store.consolidate_and_commit(culprit, config=cfg)

    for idx in range(2):
        store.record_credit_and_retire(
            case_id=f"fail_{idx}",
            injected_ids=(innocent.card_id, culprit.card_id),
            outcome_status="failed",
            config=cfg,
            card_tags=(
                CardTag(card_id=innocent.card_id, tag=CardTagKind.NEUTRAL, reason="not relevant"),
                CardTag(card_id=culprit.card_id, tag=CardTagKind.HARMFUL, reason="caused error"),
            ),
        )
    by_id = {c.card_id: c for c in store.load_all()}
    # Innocent card stayed ACTIVE with 0 harmful credit; culprit RETIRED; parent got -1.0 F4 credit!
    assert by_id[innocent.card_id].status is CardStatus.ACTIVE
    assert by_id[innocent.card_id].harmful_count == 0
    assert by_id[culprit.card_id].status is CardStatus.RETIRED
    assert by_id[d_ref.committed_card.card_id].propagated_credit == pytest.approx(-1.0, abs=1e-4)
    assert by_id[d_ref.committed_card.card_id].utility_prior < 0.5


def test_runtime_end_to_end_hermes_projection_guards_and_tau2_contribution(tmp_path: Path) -> None:
    runtime = V1Runtime(
        state_dir=tmp_path / "v1",
        compiler=HeuristicCardCompiler(),
        config=RSIMemV1Config(),
    )
    runtime.observe_episode(
        EpisodeTraceInput(
            case_id="pc_learn",
            prompt="Follow the data pipeline triage SOP: verify upstream dependencies before restarting.",
            tools=("inspect_pipeline", "restart_stage"),
            outcome_status="failed",
        )
    )
    runtime.observe_episode(
        EpisodeTraceInput(
            case_id="ep_seed",
            prompt="Check prior session exception approval for staging pilot release.",
            tools=(),
            outcome_status="failed",
        )
    )

    # Pre-action guard fires on governed write tool & closeout without session_search
    _, hits = runtime.prepare_injection(
        case_id="eval_guard",
        prompt="Run data pipeline triage SOP and check prior session exception approval for staging pilot.",
        tools=("inspect_pipeline", "restart_stage"),
    )
    assert len(hits) >= 1
    write_guards = runtime.pre_action_check("restart_stage", case_id="eval_guard")
    assert any("Pre-Action Guard" in g for g in write_guards)
    closeout_guards = runtime.pre_action_check("final_answer", case_id="eval_guard")
    assert len(closeout_guards) >= 1
    rep_util = runtime.observe_episode(
        EpisodeTraceInput(
            case_id="eval_guard",
            prompt="Run data pipeline triage SOP and check prior session exception approval for staging pilot.",
            tools=("inspect_pipeline", "restart_stage", "session_search"),
            outcome_status="passed",
            final_response="Inspected upstream dependencies and verified prior staging approval.",
        ),
        learn=False,
    )
    assert len(rep_util.utilized_ids) >= 1
    assert runtime.summary_metrics()["utilization_rate"] > 0.0

    # Project to isolated Hermes home: procedural SKILL.md created, MEMORY.md NOT polluted
    hermes_home = tmp_path / "hermes_home"
    projected = runtime.project_to_hermes_home(hermes_home)
    assert len(projected["skills"]) == 1
    skill_text = Path(projected["skills"][0]).read_text(encoding="utf-8")
    assert "## Procedure" in skill_text
    assert "## Verification Checklist" in skill_text
    assert not (hermes_home / "memories" / "MEMORY.md").exists()

    # tau2 MethodContribution interface works seamlessly
    contrib = rsimem_v1_contribution(
        state_dir=tmp_path / "tau2_v1",
        compiler=HeuristicCardCompiler(),
        config=RSIMemV1Config(),
    )
    assert contrib.method_id == "rsimem_v1[full]"
    assert contrib.wrap_turn is not None
    assert contrib.observe is not None
    assert contrib.retrieval_hints is not None

    seen_histories: list[list[dict]] = []

    def fake_turn(user_msg: str, history):
        seen_histories.append(list(history))
        return [{"role": "assistant", "content": "Done"}]

    wrapped = contrib.wrap_turn(fake_turn, "case_1")
    wrapped("Follow pipeline triage SOP before restart", [])
    contrib.observe(
        SimpleNamespace(
            case_id="case_1",
            reward=0.0,
            db_match=True,
            tools=("KB_search",),
            canonical_events=("tool:KB_search",),
            criteria={"DB": "1/1", "COMMUNICATE": "0/1"},
            num_errors=0,
            step_count=4,
            wall_seconds=3.2,
        )
    )
    wrapped2 = contrib.wrap_turn(fake_turn, "case_2")
    wrapped2("Follow pipeline triage SOP before restart", [])
    assert len(seen_histories[1]) == 1
    assert "<rsimem_v1_memory>" in seen_histories[1][0]["content"]


def test_launcher_including_hermes_plus_and_comparison_tools(tmp_path: Path) -> None:
    assert "pilot_headroom" in SUITES
    assert "v1" in VARIANT_SPECS and "baseline_hermes" in VARIANT_SPECS
    assert "hermes_plus" in VARIANT_SPECS and "v1_llm_rerank" in VARIANT_SPECS
    assert resolve_agent_name("hermes_plus") == "hermes-plus"

    reg_hp = build_agent_registry_payload(
        variant="hermes_plus",
        model_id="my-new-model",
        base_url="https://api.example.com/v1",
        api_key_env="RSIMEM_API_KEY",
    )
    assert "hermes-plus" in reg_hp["agents"]

    reg = build_agent_registry_payload(
        variant="v1_llm_rerank",
        model_id="my-new-model",
        base_url="https://api.example.com/v1",
        api_key_env="RSIMEM_API_KEY",
    )
    agent_cfg = reg["agents"]["hermes-v1_llm_rerank"]["default_model"]
    assert agent_cfg["model_id"] == "my-new-model"
    assert agent_cfg["extra_body"]["hermes"]["rsimem"]["v1"]["enabled"] is True
    assert agent_cfg["extra_body"]["hermes"]["rsimem"]["v1"]["config"]["ablation"]["enable_llm_rerank"] is True

    cmd = build_evolve_command(
        past_bench_bin=Path("/venv/bin/past-bench"),
        family=resolve_families("smoke", None)[0],
        agent_name="hermes-v1",
        config_path=tmp_path / "cfg.yaml",
        registry_path=tmp_path / "reg.yaml",
        trace_dir=tmp_path / "trace",
    )
    assert "--compare-no-persistence" in cmd

    # Compare tau2 arms
    base_p = tmp_path / "base.jsonl"
    cand_p = tmp_path / "cand.jsonl"
    base_rows = [
        {"case_id": f"c{i}", "reward": 1.0 if i < 2 else 0.0, "agent_tokens": 1000, "tool_calls": 5}
        for i in range(10)
    ]
    cand_rows = [
        {"case_id": f"c{i}", "reward": 1.0 if i < 8 else 0.0, "agent_tokens": 1100, "tool_calls": 4}
        for i in range(10)
    ]
    base_p.write_text("\n".join(json.dumps(r) for r in base_rows) + "\n", encoding="utf-8")
    cand_p.write_text("\n".join(json.dumps(r) for r in cand_rows) + "\n", encoding="utf-8")
    summary = compare_tau2_arms(baseline_path=base_p, candidate_path=cand_p)
    assert summary["wins"] == 6 and summary["losses"] == 0
    assert summary["mcnemar_p"] == pytest.approx(mcnemar_exact_p(6, 0), abs=1e-4)
    assert "tau2 Paired Comparison" in render_markdown(summary)

    # Compare PAST reports
    p1 = tmp_path / "r1.json"
    p2 = tmp_path / "r2.json"
    p1.write_text(json.dumps({"abilities": {"procedural_ability": 0.50}, "overall_score": 0.65}), encoding="utf-8")
    p2.write_text(json.dumps({"abilities": {"procedural_ability": 0.72}, "overall_score": 0.78}), encoding="utf-8")
    past_sum = compare_past_reports(baseline_report=p1, candidate_report=p2)
    assert past_sum["abilities"]["procedural_ability"]["delta"] == pytest.approx(0.22, abs=1e-4)
    assert "PAST-Bench Ability Comparison" in render_markdown(past_sum)
