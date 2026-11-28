"""Zero-cost offline dry-run verifying RSIMem v1 (SOTA-upgraded) vs v0-degenerate behavior.

Exercises every mechanism in RSIMem v1:
- M1 Failure diagnosis & 4-surface routing + MemSkill retrieval-miss detection
- M2 Structured typed cards + MemP in-place REFINE + ACE per-card tags + SIM grouped ledger
- M3 Trigger-gated hybrid retrieval + Hermes+ binding/TTL expiry + ReasoningBank negative trigger
     + A-MEM 1-hop link expansion + Recuris/Hermes+ lightweight pre-action guard
- M4 Consolidation + 4-check ReplayVerificationGate + MemQ F4 parent credit propagation
     + Hermes SKILL.md projection (with zero EPISODIC_CUE overstorage into MEMORY.md)

Run:
    python -m experiments.rsimem_v1.dry_run_v1
"""

from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rsimem.memory_systems.rsimem_v1 import (
    CardTag,
    CardTagKind,
    EpisodeTraceInput,
    FailureMode,
    HeuristicCardCompiler,
    MemoryCard,
    MemoryCardKind,
    RSIMemV1Config,
    RSIMemV1Runtime,
    V1AblationConfig,
)


def _run_scenario(root: Path, *, config: RSIMemV1Config) -> dict:
    runtime = RSIMemV1Runtime(
        state_dir=root / "state",
        compiler=HeuristicCardCompiler(),
        config=config,
    )

    # 1. Procedural SOP failure (PAST-Bench PC01/PC04 style)
    r_pc = runtime.observe_episode(
        EpisodeTraceInput(
            case_id="PC01_02_learn",
            prompt="Follow the pipeline triage SOP: inspect upstream dependencies before restarting stalled stages.",
            tools=("list_pipelines", "check_upstream", "restart_stage"),
            outcome_status="failed",
            num_errors=1,
            final_response="Restarted stage without checking upstream dependency status.",
        )
    )

    # 2. Episodic pull miss (PAST-Bench EP01 style — MUST stay episodic_cue, never semantic)
    r_ep = runtime.observe_episode(
        EpisodeTraceInput(
            case_id="EP01_seed",
            prompt="Check our prior session decision on whether the staging-only pilot was approved for production.",
            tools=(),
            outcome_status="failed",
            final_response="Answered from prompt without searching prior sessions.",
        )
    )

    # 3. Rule application error (tau2 Task 7 / banking style — DB passed, COMMUNICATE failed)
    r_app = runtime.observe_episode(
        EpisodeTraceInput(
            case_id="tau2_bank_007",
            prompt="Calculate total upcoming reservation cost and verify gold card bonus promotion eligibility.",
            tools=("KB_search", "get_user_details", "calculate"),
            search_queries=("gold rewards card bonus promotion",),
            outcome_status="failed",
            reward=0.0,
            db_match=True,
            criteria={"DB": "1/1", "COMMUNICATE": "0/1"},
        )
    )

    # 4. Duplicate near-identical procedural case (tests M4a consolidation dedup/merge)
    r_dup = runtime.observe_episode(
        EpisodeTraceInput(
            case_id="PC01_02_repeat",
            prompt="Follow the pipeline triage SOP: inspect upstream dependencies before restarting stalled stages.",
            tools=("list_pipelines", "check_upstream", "restart_stage"),
            outcome_status="failed",
            num_errors=1,
        )
    )

    # 5. Hermes+ Binding rule + Expired temporary exception + ReasoningBank Negative Trigger
    past_expiry = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    binding_rule = MemoryCard(
        kind=MemoryCardKind.SEMANTIC_RULE,
        title="Atlas markdown table format",
        entity="project atlas",
        trigger="project atlas weekly status report format",
        negative_trigger="raw csv export or json api payload",
        binding=True,
        content="Format project atlas weekly status reports as a markdown table with Owner and ETA.",
        source_case="sm07_learn",
    )
    expired_waiver = MemoryCard(
        kind=MemoryCardKind.SEMANTIC_RULE,
        title="One-day Friday freeze waiver",
        entity="project atlas",
        trigger="project atlas weekly status report format",
        scope="temporary",
        expires_at=past_expiry,
        content="Temporary expired exception: skip table formatting for Friday only.",
        source_case="sm06_temp",
    )
    runtime.store.consolidate_and_commit(binding_rule, config=config)
    runtime.store.consolidate_and_commit(expired_waiver, config=config)

    atlas_block, atlas_hits = runtime.prepare_injection(
        case_id="eval_atlas_normal",
        prompt="Generate the project atlas weekly status report format for leadership.",
    )
    _, atlas_neg_hits = runtime.prepare_injection(
        case_id="eval_atlas_csv_excluded",
        prompt="Generate a raw csv export or json api payload for project atlas weekly status report.",
    )

    # 6. Overfitted candidate with raw order ID (tests M4b ReplayVerificationGate rejection)
    overfit_card = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Fix order #W998123",
        trigger="pipeline triage stalled stage",
        content="Only refund order #W998123 for alice@example.com",
        steps=("Refund #W998123",),
        source_case="bad_patch_case",
    )
    gate_decision = runtime.verifier.verify(
        candidate=overfit_card,
        trace=EpisodeTraceInput(case_id="bad_patch_case", prompt="pipeline triage stalled stage"),
        active_cards=runtime.store.load_active(),
        passed_anchors=runtime.store.load_passed_anchors(),
        config=config,
    )

    # 7. Check targeted vs unrelated retrieval & lightweight pre-action guard
    hit_block, hits_relevant = runtime.prepare_injection(
        case_id="eval_pc_relevant",
        prompt="A data pipeline stage is stalled; run triage and check upstream dependencies.",
        tools=("list_pipelines", "check_upstream"),
    )
    guard_warnings = runtime.pre_action_check("restart_stage", case_id="eval_pc_relevant")
    unrelated_block, hits_unrelated = runtime.prepare_injection(
        case_id="eval_unrelated",
        prompt="Recommend a vegetarian pasta recipe with roasted garlic and basil.",
    )

    # 8. MemP In-Place REFINE when an injected procedural skill fails + ACE per-card credit
    r_refine = runtime.observe_episode(
        EpisodeTraceInput(
            case_id="eval_pc_relevant",
            prompt="A data pipeline stage is stalled; run triage and check upstream dependencies.",
            tools=("list_pipelines", "check_upstream", "restart_stage"),
            outcome_status="failed",
            num_errors=1,
            final_response="Checked upstream pipelines and attempted restart_stage.",
        )
    )

    # 9. MemQ F4 Credit Propagation along derived_from
    parent_id = binding_rule.card_id
    child_card = MemoryCard(
        kind=MemoryCardKind.PROCEDURAL_SKILL,
        title="Atlas delivery checklist",
        entity="project atlas",
        trigger="deliver project atlas status summary",
        content="Deliver formatted project atlas table after verifying counts.",
        steps=("Format table with Owner and ETA", "Verify counts"),
        derived_from=(parent_id,),
        source_case="sm07_followup",
    )
    runtime.store.consolidate_and_commit(child_card, config=config)
    runtime.store.record_credit_and_retire(
        case_id="atlas_pass",
        injected_ids=(child_card.card_id,),
        outcome_status="passed",
        config=config,
        card_tags=(CardTag(card_id=child_card.card_id, tag=CardTagKind.HELPFUL, reason="verified"),),
    )
    parent_after = next(c for c in runtime.store.load_all() if c.card_id == parent_id)

    # 10. SIM grouped failure ledger check
    sim_ledger = runtime.store.load_failure_ledger_by_mode(FailureMode.PROCEDURAL_STEP_OMISSION.value)

    # 11. Check Hermes skill projection (only PROCEDURAL_SKILL -> skills/, NEVER EPISODIC_CUE -> MEMORY.md)
    hermes_home = root / "hermes_home"
    projected = runtime.project_to_hermes_home(hermes_home)

    return {
        "ablation": config.ablation.label(),
        "diagnoses": {
            "PC01": r_pc.diagnosis.failure_mode.value,
            "EP01": r_ep.diagnosis.failure_mode.value,
            "tau2_app": r_app.diagnosis.failure_mode.value,
        },
        "routed_kinds": {
            "PC01": [k.value for k in r_pc.diagnosis.target_kinds],
            "EP01": [k.value for k in r_ep.diagnosis.target_kinds],
            "tau2_app": [k.value for k in r_app.diagnosis.target_kinds],
        },
        "dup_skipped_or_merged": r_dup.skipped_duplicate > 0 or len(r_dup.committed_ids) > 0,
        "expired_filtered": all(h.card.card_id != expired_waiver.card_id for h in atlas_hits),
        "binding_header_rendered": "BINDING RULES" in atlas_block,
        "neg_trigger_suppressed": all(h.card.card_id != binding_rule.card_id for h in atlas_neg_hits),
        "pre_action_guard_fired": len(guard_warnings) >= 1,
        "in_place_refined": len(r_refine.refined_ids) >= 1,
        "parent_f4_credit_propagated": parent_after.propagated_credit > 0.0,
        "sim_ledger_entries": len(sim_ledger),
        "overfit_rejected_by_gate": not gate_decision.accepted,
        "relevant_hits": len(hits_relevant),
        "unrelated_hits": len(hits_unrelated),
        "relevant_injected_chars": len(hit_block),
        "unrelated_injected_chars": len(unrelated_block),
        "projected_skills_count": len(projected["skills"]),
        "memories_md_created": (hermes_home / "memories" / "MEMORY.md").exists(),
        "metrics": runtime.summary_metrics(),
    }


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="rsimem-v1-dryrun-") as tmp:
        root = Path(tmp)
        v1_res = _run_scenario(root / "v1_full", config=RSIMemV1Config())
        v0_res = _run_scenario(
            root / "v0_degenerate",
            config=RSIMemV1Config(
                ablation=V1AblationConfig(
                    enable_diagnosis=False,
                    structured_cards=False,
                    enable_gating=False,
                    enable_consolidation=False,
                    enable_verify_gate=False,
                    enable_credit_retirement=False,
                    enable_tool_prefetch=False,
                    enable_card_tags=False,
                    enable_neg_trigger=False,
                    enable_link_expansion=False,
                    enable_pre_action_guard=False,
                )
            ),
        )

    assert v1_res["routed_kinds"]["PC01"] == ["procedural_skill"]
    assert v1_res["routed_kinds"]["EP01"] == ["episodic_cue"]
    assert v1_res["routed_kinds"]["tau2_app"] == ["procedural_skill"]
    assert v1_res["overfit_rejected_by_gate"] is True
    assert v0_res["overfit_rejected_by_gate"] is False
    assert v1_res["expired_filtered"] is True
    assert v1_res["binding_header_rendered"] is True
    assert v1_res["neg_trigger_suppressed"] is True
    assert v1_res["pre_action_guard_fired"] is True
    assert v0_res["pre_action_guard_fired"] is False
    assert v1_res["in_place_refined"] is True
    assert v1_res["parent_f4_credit_propagated"] is True
    assert v1_res["sim_ledger_entries"] >= 1
    assert v1_res["relevant_hits"] >= 1
    assert v1_res["unrelated_hits"] == 0, f"gating leaked unrelated hits: {v1_res}"
    assert v0_res["unrelated_hits"] >= 1, "expected ungated v0 to inject on unrelated query"
    assert v1_res["projected_skills_count"] >= 1
    assert v1_res["memories_md_created"] is False

    print(json.dumps({"v1_full": v1_res, "v0_degenerate": v0_res}, indent=2))
    print("\nRSIMem v1 (SOTA-upgraded) dry run PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
