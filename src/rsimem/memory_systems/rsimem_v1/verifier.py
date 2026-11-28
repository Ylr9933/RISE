"""M4b: Pre-Commit Replay Verification Gate.

Fixes v0 Root Cause #4 (blind commits with 0% rollback causing 15-26% harmful updates)
and incorporates verified SOTA verification checks:
1. Structure & delexicalization hygiene (rejects raw order/UUID/email hardcoding,
   empty shells, and fabricated supersedes targets — ALTK-Evolve fail-closed check).
2. Trigger-recall self-test + negative-trigger contradiction check (verifies the card
   retrieves above threshold on its own triggering episode and its `negative_trigger`
   does not block itself — ReasoningBank + Recuris fingerprint discipline).
3. Non-regression & overbroad-trigger check against historically passing anchors and
   proven high-utility cards (prevents overbroad patches like v0's SM04/SM05 regressions).
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from .retrieval import HybridRetriever, tokenize
from .schema import (
    EpisodeTraceInput,
    MemoryCard,
    MemoryCardKind,
    RSIMemV1Config,
    VerificationDecision,
)

# Concrete instance identifiers that indicate verbatim overfitting rather than reusable rules.
_INSTANCE_LEAK_RE = re.compile(
    r"(?:"
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|"  # UUID
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b|"                # email
    r"#W\d{5,}\b|"                                                        # tau2 order IDs (#W123456)
    r"\b[A-Z]{2,4}\d{4,}\b"                                               # flight/ticket IDs
    r")"
)


class ReplayVerificationGate:
    """Multi-stage pre-commit verification gate replacing v0's blind 0%-rollback commits."""

    def __init__(self, retriever: HybridRetriever) -> None:
        self.retriever = retriever

    def verify(
        self,
        *,
        candidate: MemoryCard,
        trace: EpisodeTraceInput,
        active_cards: Sequence[MemoryCard],
        passed_anchors: Sequence[Mapping[str, Any]],
        config: RSIMemV1Config,
    ) -> VerificationDecision:
        if not config.ablation.enable_verify_gate:
            return VerificationDecision(
                accepted=True,
                reasons=("verification_gate_disabled",),
                self_recall_score=1.0,
                anchor_match_ratio=0.0,
            )

        reasons: list[str] = []

        # -- Check 1: Structural completeness & delexicalization -------------------------
        trigger_tokens = tokenize(candidate.trigger)
        if len(trigger_tokens) < 2:
            reasons.append("trigger_too_vague_or_short")

        body_for_leak = " ".join([
            candidate.title,
            candidate.trigger,
            candidate.negative_trigger,
            candidate.content,
            *candidate.steps,
            *candidate.invariants,
        ])
        if _INSTANCE_LEAK_RE.search(body_for_leak):
            reasons.append("overfitted_instance_identifier_detected")

        if candidate.is_expired():
            reasons.append("candidate_already_expired")

        if config.ablation.structured_cards:
            if candidate.kind is MemoryCardKind.PROCEDURAL_SKILL:
                if not candidate.steps and not candidate.verification_checks and not candidate.prechecks:
                    reasons.append("procedural_skill_missing_actionable_steps_or_checks")
            elif candidate.kind is MemoryCardKind.EPISODIC_CUE:
                if not candidate.search_queries:
                    reasons.append("episodic_cue_missing_search_queries")
                if len(candidate.content) > 450:
                    reasons.append("episodic_cue_overstorage_risk")
            elif candidate.kind is MemoryCardKind.RETRIEVAL_ROUTE:
                if not candidate.search_queries:
                    reasons.append("retrieval_route_missing_search_queries")
            elif candidate.kind is MemoryCardKind.SEMANTIC_RULE:
                if len(candidate.content.strip()) < 10:
                    reasons.append("semantic_rule_too_short")

        # -- Check 2: Trigger-Recall Self-Test & Negative-Trigger Contradiction ----------
        scored_self = self.retriever.score_cards(
            query=trace.prompt or "",
            cards=(candidate,),
            tools=trace.tools,
            enable_neg_trigger=config.ablation.enable_neg_trigger,
        )
        self_score = scored_self[0].score if scored_self else 0.0
        min_self_bar = max(0.15, config.min_inject_score * 0.80)
        if trace.prompt and scored_self and scored_self[0].negative_penalty >= 0.40:
            reasons.append("negative_trigger_contradicts_source_episode")
        if trace.prompt and self_score < min_self_bar:
            reasons.append(
                f"self_recall_failed(score={self_score:.3f}<{min_self_bar:.3f})"
            )

        # -- Check 3: Non-regression / overbroad trigger check on passed anchors ---------
        anchor_match_ratio = 0.0
        unrelated_anchors = [
            a for a in passed_anchors if str(a.get("case_id") or "") != trace.case_id
        ]
        if len(unrelated_anchors) >= 4:
            matched_anchors = 0
            for anchor in unrelated_anchors[-20:]:
                a_scored = self.retriever.score_cards(
                    query=str(anchor.get("trigger_sample") or ""),
                    cards=(candidate,),
                    tools=tuple(anchor.get("tools") or ()),
                    enable_neg_trigger=config.ablation.enable_neg_trigger,
                )
                if a_scored and a_scored[0].score >= config.min_inject_score:
                    matched_anchors += 1
            anchor_match_ratio = matched_anchors / len(unrelated_anchors[-20:])
            if anchor_match_ratio > config.max_overbroad_anchor_ratio:
                reasons.append(
                    f"overbroad_trigger_matches_passed_anchors({anchor_match_ratio:.2f})"
                )

        # -- Check 4: Fail-closed supersession validation & proven card protection -------
        if candidate.supersedes:
            active_by_id = {c.card_id: c for c in active_cards}
            for old_id in candidate.supersedes:
                old = active_by_id.get(old_id)
                if old is None:
                    reasons.append(f"unknown_supersedes_target({old_id})")
                    continue
                if (
                    old.helpful_count >= 2
                    and old.harmful_count == 0
                    and candidate.confidence < 0.70
                ):
                    reasons.append(f"low_confidence_supersession_of_proven_card({old_id})")

        return VerificationDecision(
            accepted=len(reasons) == 0,
            reasons=tuple(reasons) if reasons else ("ok",),
            self_recall_score=self_score,
            anchor_match_ratio=anchor_match_ratio,
        )


__all__ = ["ReplayVerificationGate"]
