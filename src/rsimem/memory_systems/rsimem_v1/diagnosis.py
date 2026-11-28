"""M1: Lifecycle Failure Diagnoser & Multi-Surface Router.

Combines RSIMem v1's 4-surface failure routing with two verified SOTA mechanisms:
1. MemSkill 3-way root-cause separation (`storage_failure` vs `retrieval_failure`
   vs `memory_quality_failure`): detects when a relevant active card ALREADY
   existed in the store yet failed to be injected, routing to trigger/link
   refinement instead of duplicating storage rules.
2. MemP in-place procedural refinement targeting: when an injected procedural
   skill or semantic rule was present during a failure, marks it as a
   `refine_target_ids` candidate so the compiler patches it in-place rather than
   appending conflicting duplicates.
"""

from __future__ import annotations

import re
from typing import Sequence

from .retrieval import tokenize
from .schema import (
    CardStatus,
    DiagnosisResult,
    EpisodeTraceInput,
    FailureMode,
    MemoryCard,
    MemoryCardKind,
)

_EPISODIC_CUE_RE = re.compile(
    r"\b("
    r"prior\s+(?:session|decision|case|incident|approval|discussion|meeting|note)|"
    r"previous\s+(?:session|decision|case|incident|approval|discussion)|"
    r"earlier\s+(?:session|decision|case|discussion|note)|"
    r"last\s+session|last\s+time|yesterday|"
    r"handoff|oncall|on-call|waiver|exception\s+(?:granted|list|desk)|"
    r"approved\s+for\s+production|case\s+history|remember\s+when|"
    r"change\s+freeze|staging-only"
    r")\b",
    re.IGNORECASE,
)

_PROCEDURAL_CUE_RE = re.compile(
    r"\b("
    r"sop|procedure|workflow|runbook|pipeline|triage|playbook|checklist|"
    r"step\s*\d|steps|protocol|rollback|deploy|escalation|audit|migration|"
    r"standard\s+operating|how\s+to|process\s+for"
    r")\b",
    re.IGNORECASE,
)

_RULE_UPDATE_RE = re.compile(
    r"\b("
    r"prefer|preference|always\s+use|never\s+use|from\s+now\s+on|"
    r"no\s+longer|deprecated|replaced\s+by|switched\s+to|updated\s+rule|"
    r"constraint|format|must\s+include|temporary\s+exception|only\s+for\s+today"
    r")\b",
    re.IGNORECASE,
)

_SEARCH_TOOLS = frozenset({
    "session_search",
    "kb_search",
    "search",
    "search_knowledge_base",
    "grep",
    "grep_search",
})

_SKILL_TOOLS = frozenset({
    "skills_list",
    "skill_view",
    "skill_manage",
})


def _criterion_failed(criteria: dict[str, str], key: str) -> bool:
    raw = str(criteria.get(key) or "").strip()
    if "/" not in raw:
        return False
    left, right = raw.split("/", 1)
    try:
        return float(left) < float(right)
    except ValueError:
        return False


def _criterion_passed(criteria: dict[str, str], key: str) -> bool:
    raw = str(criteria.get(key) or "").strip()
    if "/" not in raw:
        return False
    left, right = raw.split("/", 1)
    try:
        return float(right) > 0 and float(left) >= float(right)
    except ValueError:
        return False


def _find_missed_existing_cards(
    *,
    prompt: str,
    tools: set[str],
    active_cards: Sequence[MemoryCard],
    injected_ids: set[str],
) -> tuple[MemoryCard, ...]:
    """Detect active non-expired cards relevant to the episode that were NOT injected.

    Implements MemSkill's retrieval-vs-storage separation: if the needed procedure
    or rule already exists in the store (high entity/content overlap with prompt)
    but missed the retrieval trigger, we must refine its trigger/links rather than
    creating a duplicate memory card.
    """
    q_tokens = set(tokenize(prompt))
    if not q_tokens:
        return ()
    prompt_lower = (prompt or "").lower()
    missed: list[tuple[float, MemoryCard]] = []
    for card in active_cards:
        if card.status is not CardStatus.ACTIVE or card.is_expired():
            continue
        if card.card_id in injected_ids:
            continue
        body_tokens = set(tokenize(f"{card.title} {card.content} {' '.join(card.steps)}"))
        if not body_tokens:
            continue
        overlap = q_tokens & body_tokens
        coverage = len(overlap) / max(1, min(len(q_tokens), len(body_tokens)))
        entity_hit = bool(card.entity and card.entity.lower() in prompt_lower)
        tool_hit = bool(tools and ({t.lower() for t in card.tools} & tools))
        if (len(overlap) >= 3 and coverage >= 0.40) or (entity_hit and len(overlap) >= 2):
            score = coverage + (0.20 if entity_hit else 0.0) + (0.10 if tool_hit else 0.0)
            missed.append((score, card))
    missed.sort(key=lambda item: (-item[0], item[1].card_id))
    return tuple(card for _, card in missed[:2])


class LifecycleDiagnoser:
    """Route episode feedback to the exact memory surface(s) implicated by trace signals."""

    def diagnose(
        self,
        trace: EpisodeTraceInput,
        *,
        active_cards: Sequence[MemoryCard] = (),
        enable_diagnosis: bool = True,
    ) -> DiagnosisResult:
        if not enable_diagnosis:
            return DiagnosisResult(
                failure_mode=FailureMode.MISSING_SEMANTIC_RULE,
                target_kinds=(MemoryCardKind.SEMANTIC_RULE,),
                rationale="Diagnosis ablation disabled: routed blindly to semantic_rule (v0 behavior).",
                signals=("ablation:no_diagnosis",),
                root_cause_bucket="storage_failure",
                should_compile=True,
            )

        prompt_text = trace.prompt or ""
        transcript_text = "\n".join(
            str(m.get("content") or "")
            for m in trace.messages
            if isinstance(m, dict)
        )
        combined_text = f"{prompt_text}\n{transcript_text}"
        tool_set = {str(t).strip().lower() for t in trace.tools if str(t).strip()}
        criteria = {str(k).upper(): str(v) for k, v in (trace.criteria or {}).items()}
        events_text = "\n".join(trace.canonical_events).lower()

        signals: list[str] = []
        used_search = bool(tool_set & _SEARCH_TOOLS)
        used_session_search = "session_search" in tool_set
        used_kb_search = bool(tool_set & {"kb_search", "search_knowledge_base", "search"})
        used_skill = bool(tool_set & _SKILL_TOOLS)
        has_episodic_cue = bool(_EPISODIC_CUE_RE.search(combined_text))
        has_procedural_cue = bool(_PROCEDURAL_CUE_RE.search(combined_text))
        has_rule_update_cue = bool(_RULE_UPDATE_RE.search(combined_text))

        if used_session_search:
            signals.append("tool:session_search")
        if used_kb_search:
            signals.append("tool:kb_search")
        if used_skill:
            signals.append("tool:skills")
        if trace.num_errors > 0:
            signals.append(f"tool_errors:{trace.num_errors}")
        if trace.injected_card_ids:
            signals.append(f"injected:{len(trace.injected_card_ids)}")

        is_failed = trace.outcome_status == "failed" or (
            trace.reward is not None and trace.reward < 1.0
        )
        is_passed = trace.outcome_status == "passed" or (
            trace.reward is not None and trace.reward >= 1.0
        )

        injected_set = set(trace.injected_card_ids)
        injected_active = tuple(
            c for c in active_cards
            if c.status is CardStatus.ACTIVE and c.card_id in injected_set
        )

        # -- Branch 1: Explicit Failure Diagnosis (tau2 / scored failures) ---------------
        if is_failed:
            suspects = tuple(trace.injected_card_ids)

            # 1.0 MemSkill retrieval-failure check: did a relevant active card ALREADY
            # exist in the store yet fail to be retrieved/injected?
            missed_cards = _find_missed_existing_cards(
                prompt=prompt_text,
                tools=tool_set,
                active_cards=active_cards,
                injected_ids=injected_set,
            )
            if missed_cards and not injected_active:
                missed_ids = tuple(c.card_id for c in missed_cards)
                target_kinds = tuple(dict.fromkeys(c.kind for c in missed_cards))
                signals.append(f"retrieval_miss_existing:{len(missed_ids)}")
                return DiagnosisResult(
                    failure_mode=FailureMode.RETRIEVAL_MISS_EXISTING_CARD,
                    target_kinds=target_kinds,
                    rationale=(
                        "A relevant active card already exists in memory but was not injected "
                        "(MemSkill retrieval failure); refine its trigger/search_queries/links "
                        "in-place rather than storing a duplicate rule."
                    ),
                    signals=tuple(signals),
                    suspect_injected_ids=suspects,
                    root_cause_bucket="retrieval_failure",
                    refine_target_ids=missed_ids,
                    missed_existing_card_ids=missed_ids,
                )

            # Helper to pick MemP in-place refine targets among injected active cards
            def _refine_targets_for(kinds: Sequence[MemoryCardKind]) -> tuple[str, ...]:
                kind_set = set(kinds)
                return tuple(c.card_id for c in injected_active if c.kind in kind_set)

            # 1a. Criteria-informed application/communication error (e.g., tau2 Task 7 / banking)
            comm_failed = _criterion_failed(criteria, "COMMUNICATE") or _criterion_failed(criteria, "NL_ASSERTION")
            db_passed = _criterion_passed(criteria, "DB") or (trace.db_match is True)
            action_failed = _criterion_failed(criteria, "ACTION") or _criterion_failed(criteria, "DB") or (trace.db_match is False)

            if comm_failed and (db_passed or used_kb_search):
                signals.append("criteria:application_or_communicate_error")
                refine_ids = _refine_targets_for((MemoryCardKind.PROCEDURAL_SKILL,))
                bucket = "memory_quality_failure" if refine_ids else "storage_failure"
                return DiagnosisResult(
                    failure_mode=FailureMode.RULE_APPLICATION_ERROR,
                    target_kinds=(MemoryCardKind.PROCEDURAL_SKILL,),
                    rationale=(
                        "Retrieval/DB largely succeeded but rule application or final calculation/"
                        "communication failed; compile or refine a structured procedural checklist + verifier."
                    ),
                    signals=tuple(signals),
                    suspect_injected_ids=suspects,
                    root_cause_bucket=bucket,
                    refine_target_ids=refine_ids,
                )

            # 1b. Episodic pull miss: task references prior sessions/decisions, agent never searched,
            # and it is not primarily a multi-step SOP/workflow execution error.
            if has_episodic_cue and not used_search and not has_procedural_cue:
                signals.append("pull_miss:no_search_tool")
                refine_ids = _refine_targets_for((MemoryCardKind.EPISODIC_CUE,))
                return DiagnosisResult(
                    failure_mode=FailureMode.EPISODIC_PULL_MISS,
                    target_kinds=(MemoryCardKind.EPISODIC_CUE,),
                    rationale=(
                        "Episode cued prior decisions/exceptions/handoffs without calling "
                        "session_search or lookup tools; emit a lookup cue (never copy answers to semantic)."
                    ),
                    signals=tuple(signals),
                    suspect_injected_ids=suspects,
                    root_cause_bucket="memory_quality_failure" if refine_ids else "storage_failure",
                    refine_target_ids=refine_ids,
                )

            # 1c. Retrieval query miss: searched KB but still failed with few/unsuccessful searches or empty hits.
            if used_kb_search and ("no results" in events_text or "not found" in events_text or len(trace.search_queries) <= 1):
                signals.append("retrieval:weak_or_empty_search")
                targets = (MemoryCardKind.RETRIEVAL_ROUTE, MemoryCardKind.PROCEDURAL_SKILL)
                refine_ids = _refine_targets_for(targets)
                return DiagnosisResult(
                    failure_mode=FailureMode.RETRIEVAL_QUERY_MISS,
                    target_kinds=targets,
                    rationale=(
                        "KB search was insufficient or missed key policy documents; compile both "
                        "a targeted retrieval route and a rule-application checklist."
                    ),
                    signals=tuple(signals),
                    suspect_injected_ids=suspects,
                    root_cause_bucket="retrieval_failure",
                    refine_target_ids=refine_ids,
                )

            # 1d. Procedural step omission / tool errors / DB mismatch in multi-step workflow.
            if action_failed or trace.num_errors > 0 or has_procedural_cue or len(tool_set) >= 2:
                signals.append("workflow:step_or_action_error")
                targets = (
                    (MemoryCardKind.PROCEDURAL_SKILL, MemoryCardKind.RETRIEVAL_ROUTE)
                    if used_kb_search
                    else (MemoryCardKind.PROCEDURAL_SKILL,)
                )
                refine_ids = _refine_targets_for(targets)
                return DiagnosisResult(
                    failure_mode=FailureMode.PROCEDURAL_STEP_OMISSION,
                    target_kinds=targets,
                    rationale=(
                        "Multi-step action, tool usage, or workflow ordering failed; compile or "
                        "refine in-place a structured procedural skill with pre-checks and verification."
                    ),
                    signals=tuple(signals),
                    suspect_injected_ids=suspects,
                    root_cause_bucket="memory_quality_failure" if refine_ids else "storage_failure",
                    refine_target_ids=refine_ids,
                )

            # 1e. Rule update/conflict vs missing semantic rule.
            if has_rule_update_cue:
                has_active_semantic = any(
                    c.kind is MemoryCardKind.SEMANTIC_RULE and not c.is_expired()
                    for c in active_cards
                )
                mode = (
                    FailureMode.STALE_RULE_CONFLICT
                    if has_active_semantic
                    else FailureMode.MISSING_SEMANTIC_RULE
                )
                refine_ids = _refine_targets_for((MemoryCardKind.SEMANTIC_RULE,))
                return DiagnosisResult(
                    failure_mode=mode,
                    target_kinds=(MemoryCardKind.SEMANTIC_RULE,),
                    rationale="Task involved explicit preference/constraint/rule updates.",
                    signals=tuple(signals),
                    suspect_injected_ids=suspects,
                    root_cause_bucket="memory_quality_failure" if has_active_semantic else "storage_failure",
                    refine_target_ids=refine_ids,
                )

            # 1f. Injection noise fallback if cards were injected on an otherwise unclear failure.
            if suspects:
                signals.append("suspect:injected_cards")
                refine_ids = tuple(c.card_id for c in injected_active)
                return DiagnosisResult(
                    failure_mode=FailureMode.INJECTION_NOISE,
                    target_kinds=(MemoryCardKind.PROCEDURAL_SKILL,),
                    rationale=(
                        "Injected cards were present during failure without a clear lookup miss; "
                        "attribute per-card helpful/harmful impact and refine or tighten boundaries."
                    ),
                    signals=tuple(signals),
                    suspect_injected_ids=suspects,
                    root_cause_bucket="memory_quality_failure",
                    refine_target_ids=refine_ids,
                )

            return DiagnosisResult(
                failure_mode=FailureMode.RULE_APPLICATION_ERROR,
                target_kinds=(MemoryCardKind.PROCEDURAL_SKILL,),
                rationale="Failure without specific retrieval/semantic cue; default to procedural checklist.",
                signals=tuple(signals),
                root_cause_bucket="storage_failure",
            )

        # -- Branch 2: Passing or Unscored Learning Episode (e.g., PAST-Bench learn/seed) --
        targets: list[MemoryCardKind] = []
        if has_procedural_cue or used_skill:
            signals.append("learn:procedural_sop")
            targets.append(MemoryCardKind.PROCEDURAL_SKILL)
        if has_episodic_cue and not has_rule_update_cue:
            # Critical PAST-Bench EP01 invariant: prior-case decisions stay episodic cues,
            # NOT promoted into durable semantic memory!
            signals.append("learn:episodic_cue_only")
            targets.append(MemoryCardKind.EPISODIC_CUE)
        elif has_rule_update_cue:
            signals.append("learn:semantic_rule")
            targets.append(MemoryCardKind.SEMANTIC_RULE)
        if used_kb_search and is_passed and trace.search_queries:
            signals.append("learn:successful_search_route")
            targets.append(MemoryCardKind.RETRIEVAL_ROUTE)
            if MemoryCardKind.PROCEDURAL_SKILL not in targets:
                targets.append(MemoryCardKind.PROCEDURAL_SKILL)

        if not targets:
            if len(combined_text.strip()) < 80:
                return DiagnosisResult(
                    failure_mode=FailureMode.NO_SIGNAL,
                    target_kinds=(),
                    rationale="No failure and no reusable procedural/semantic/episodic signal detected.",
                    signals=tuple(signals),
                    root_cause_bucket="no_signal",
                    should_compile=False,
                )
            if len(tool_set) >= 2:
                targets.append(MemoryCardKind.PROCEDURAL_SKILL)
            else:
                targets.append(MemoryCardKind.SEMANTIC_RULE)

        ordered = tuple(dict.fromkeys(targets))
        return DiagnosisResult(
            failure_mode=FailureMode.NO_FAILURE_REUSABLE,
            target_kinds=ordered,
            rationale=(
                "Completed episode demonstrated reusable experience routed to "
                + ", ".join(k.value for k in ordered)
                + "."
            ),
            signals=tuple(signals),
            root_cause_bucket="reusable_success",
            should_compile=True,
        )


__all__ = ["LifecycleDiagnoser"]
