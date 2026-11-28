"""Unified RSIMem v1 Runtime Orchestrator.

Connects M1 (LifecycleDiagnoser), M2 (CardCompiler), M3 (HybridRetriever + optional
zero-embedding CatalogReranker), and M4 (CardStore + ReplayVerificationGate) behind
one host-neutral runtime usable by both PAST-Bench and tau2-bench.

Incorporates verified SOTA runtime controls:
- Hermes+ Binding vs. Archival typed rendering hierarchy (without 2.5x token bloat)
- Recuris-inspired lightweight `pre_action_check` boundary guard & utilization telemetry
- ACE per-card helpful/harmful/neutral attribution wired directly into credit/retirement
- SIM grouped failure-mode ledger feeding the compiler
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from rsimem.memory.contracts import MemoryEvent, MemoryEventKind, MemoryObserver

from .compiler import CardCompiler, HeuristicCardCompiler
from .consolidation import CardStore
from .diagnosis import LifecycleDiagnoser
from .retrieval import (
    CatalogReranker,
    Embedder,
    HybridRetriever,
    LocalHashEmbedder,
    ScoredCard,
    tokenize,
)
from .schema import (
    CardOperation,
    CardOperationKind,
    CardStatus,
    CompileOutput,
    ConsolidationAction,
    DiagnosisResult,
    EpisodeTraceInput,
    MemoryCard,
    MemoryCardKind,
    RSIMemV1Config,
    assert_pure_process_payload,
    utc_now_iso,
)
from .verifier import ReplayVerificationGate

_SEARCH_TOOL_NAMES = frozenset({"KB_search", "session_search", "search", "search_knowledge_base"})
_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def _detect_utilized_cards(
    injected_cards: Sequence[MemoryCard],
    trace: EpisodeTraceInput,
) -> tuple[str, ...]:
    """Recuris fingerprint_verify-style check: estimate which injected cards were actually used."""
    if not injected_cards:
        return ()
    tool_set = {str(t).strip().lower() for t in trace.tools if str(t).strip()}
    queries_text = " ".join(trace.search_queries).lower()
    assistant_chunks = [trace.final_response or ""]
    for msg in trace.messages:
        if isinstance(msg, Mapping) and msg.get("role") == "assistant":
            assistant_chunks.append(str(msg.get("content") or ""))
    action_text = "\n".join(assistant_chunks).lower()
    action_tokens = set(tokenize(action_text + " " + queries_text))

    utilized: list[str] = []
    for card in injected_cards:
        # 1. Explicit tool alignment (e.g., EPISODIC_CUE triggered session_search,
        #    or PROCEDURAL_SKILL executed >=2 of its governing tools / >=1 tool + text overlap)
        card_tools = {t.lower() for t in card.tools}
        matched_tools = card_tools & tool_set
        if matched_tools:
            if card.kind is MemoryCardKind.EPISODIC_CUE and "session_search" in tool_set:
                utilized.append(card.card_id)
                continue
            if card.kind is MemoryCardKind.PROCEDURAL_SKILL and len(matched_tools) >= 2:
                utilized.append(card.card_id)
                continue
        # 2. Search query overlap for retrieval routes / episodic cues
        if card.search_queries and queries_text:
            for q in card.search_queries:
                q_toks = set(tokenize(q))
                if q_toks and len(q_toks & set(tokenize(queries_text))) >= max(1, min(2, len(q_toks))):
                    utilized.append(card.card_id)
                    break
            if card.card_id in utilized:
                continue
        # 3. Entity or concrete rule/step token footprint in assistant actions/response
        if card.entity and card.entity.lower() in action_text:
            utilized.append(card.card_id)
            continue
        card_sig = set(
            tokenize(f"{card.title} {card.content} {' '.join(card.steps[:3])} {' '.join(card.verification_checks[:2])}")
        )
        if len(card_sig & action_tokens) >= 2:
            utilized.append(card.card_id)
    return tuple(utilized)


@dataclass(frozen=True, slots=True)
class EpisodeUpdateReport:
    case_id: str
    diagnosis: DiagnosisResult
    proposed: int
    committed_ids: tuple[str, ...]
    rejected_by_gate: int
    skipped_duplicate: int
    retired_ids: tuple[str, ...]
    compiler_tokens_delta: int | None
    refined_ids: tuple[str, ...] = ()
    utilized_ids: tuple[str, ...] = ()
    card_tags_count: int = 0

    def to_json(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "diagnosis": self.diagnosis.to_json(),
            "proposed": self.proposed,
            "committed_ids": list(self.committed_ids),
            "refined_ids": list(self.refined_ids),
            "rejected_by_gate": self.rejected_by_gate,
            "skipped_duplicate": self.skipped_duplicate,
            "retired_ids": list(self.retired_ids),
            "utilized_ids": list(self.utilized_ids),
            "card_tags_count": self.card_tags_count,
            "compiler_tokens_delta": self.compiler_tokens_delta,
        }


class RSIMemV1Runtime:
    """Host-neutral RSIMem v1 stateful memory runtime."""

    def __init__(
        self,
        *,
        state_dir: Path,
        compiler: CardCompiler | None = None,
        config: RSIMemV1Config | None = None,
        embedder: Embedder | None = None,
        reranker: CatalogReranker | None = None,
        observer: MemoryObserver | None = None,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.config = config or RSIMemV1Config()
        self.embedder: Embedder = embedder or LocalHashEmbedder()
        self.reranker: CatalogReranker | None = reranker
        self.store = CardStore(self.state_dir, embedder=self.embedder)
        self.retriever = HybridRetriever(embedder=self.embedder, reranker=self.reranker)
        self.diagnoser = LifecycleDiagnoser()
        self.verifier = ReplayVerificationGate(self.retriever)
        self.compiler: CardCompiler = compiler or HeuristicCardCompiler()
        self.observer = observer

        self.current_case: str = ""
        self._case_injections: dict[str, tuple[str, ...]] = {}
        self._case_prompt: dict[str, str] = {}
        self._case_transcripts: dict[str, list[dict[str, Any]]] = {}
        self._case_queries: dict[str, list[str]] = {}
        self._case_scored: dict[str, tuple[ScoredCard, ...]] = {}
        self._metrics = {
            "episodes_observed": 0,
            "injection_episodes": 0,
            "total_injected_cards": 0,
            "total_utilized_cards": 0,
            "total_proposals": 0,
            "committed": 0,
            "refined": 0,
            "rejected_by_gate": 0,
            "skipped_duplicate": 0,
            "retired": 0,
            "links_created": 0,
            "card_tags_applied": 0,
        }

    def _emit(
        self,
        kind: MemoryEventKind,
        *,
        card_kind: MemoryCardKind = MemoryCardKind.SEMANTIC_RULE,
        **kwargs: Any,
    ) -> None:
        if self.observer is None:
            return
        self.observer.record(
            MemoryEvent(
                kind=kind,
                memory_kind=card_kind.standard_memory_kind,
                backend="rsimem-v1",
                **kwargs,
            )
        )

    # -- Retrieval & Selective Push ----------------------------------------------------

    def retrieve(
        self,
        *,
        query: str,
        tools: Sequence[str] = (),
        case_id: str | None = None,
    ) -> tuple[ScoredCard, ...]:
        active = self.store.load_active()
        self._emit(
            MemoryEventKind.QUERY,
            query_chars=len(query or ""),
            attributes={"active_candidates": len(active), "tools": list(tools)},
        )
        hits = self.retriever.retrieve(
            query=query or "",
            cards=active,
            config=self.config,
            tools=tools,
        )
        self._emit(
            MemoryEventKind.RETRIEVED,
            artifact_ids=tuple(h.card.card_id for h in hits),
            content_chars=sum(len(h.card.render_compact()) for h in hits),
            attributes={
                "count": len(hits),
                "candidate_count": len(active),
                "scores": [round(h.score, 4) for h in hits],
                "via_link": [h.card.card_id for h in hits if h.via_link],
                "llm_selected": [h.card.card_id for h in hits if h.llm_selected],
            },
        )
        if case_id:
            self._case_scored[case_id] = hits
        return hits

    def render_injection(self, hits: Sequence[ScoredCard]) -> str:
        """Render selected cards with Hermes+-inspired Binding vs. Archival hierarchy."""
        if not hits:
            return ""
        binding_rules: list[str] = []
        archival_rules: list[str] = []
        episodic_cues: list[str] = []
        procedural_skills: list[str] = []
        retrieval_routes: list[str] = []

        for h in hits:
            rendered = h.card.render_compact()
            if h.card.kind is MemoryCardKind.SEMANTIC_RULE:
                if h.card.binding:
                    binding_rules.append(rendered)
                else:
                    archival_rules.append(rendered)
            elif h.card.kind is MemoryCardKind.EPISODIC_CUE:
                episodic_cues.append(rendered)
            elif h.card.kind is MemoryCardKind.PROCEDURAL_SKILL:
                procedural_skills.append(rendered)
            else:
                retrieval_routes.append(rendered)

        sections = (
            ("BINDING RULES (follow by default unless explicitly overridden in current request):", binding_rules),
            ("ARCHIVAL & CONTEXTUAL RULES (apply only when matching scope):", archival_rules),
            ("EPISODIC LOOKUP CUES (MUST call session_search/lookup before answering):", episodic_cues),
            ("VERIFIED PROCEDURAL SKILLS & CHECKLISTS:", procedural_skills),
            ("HIGH-CONFIDENCE CORPUS SEARCH ROUTES:", retrieval_routes),
        )
        lines = ["<rsimem_v1_memory>"]
        for heading, entries in sections:
            if entries:
                lines.append(heading)
                lines.extend(entries)
        lines.append("</rsimem_v1_memory>")
        return "\n".join(lines)

    def prepare_injection(
        self,
        *,
        case_id: str,
        prompt: str,
        tools: Sequence[str] = (),
    ) -> tuple[str, tuple[ScoredCard, ...]]:
        """Retrieve, render, and record injection provenance for one episode/turn."""
        if case_id and case_id not in self._case_prompt and prompt:
            self._case_prompt[case_id] = prompt
        hits = self.retrieve(query=prompt, tools=tools, case_id=case_id)
        block = self.render_injection(hits)
        if block and case_id:
            existing_ids = set(self._case_injections.get(case_id, ()))
            new_ids = tuple(dict.fromkeys([*existing_ids, *(h.card.card_id for h in hits)]))
            if not existing_ids:
                self._metrics["injection_episodes"] += 1
            self._case_injections[case_id] = new_ids
            self._emit(
                MemoryEventKind.INJECTED,
                artifact_ids=tuple(h.card.card_id for h in hits),
                content_chars=len(block),
                attributes={
                    "count": len(hits),
                    "kinds": [h.card.kind.value for h in hits],
                    "surface": "system_prompt",
                },
            )
        return block, hits

    def retrieval_hints(self, tool_name: str, arguments: Mapping[str, Any]) -> tuple[str, ...]:
        """High-confidence-only tool prefetch queries for read-only search tools."""
        case = self.current_case
        hits = self._case_scored.get(case, ())
        if not hits and case in self._case_prompt:
            hits = self.retrieve(
                query=self._case_prompt[case],
                tools=(tool_name,),
                case_id=case,
            )
        return self.retriever.extract_retrieval_hints(scored=hits, config=self.config)

    def pre_action_check(
        self,
        tool_name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        case_id: str | None = None,
    ) -> tuple[str, ...]:
        """Recuris/Hermes+-inspired lightweight pre-action/closeout consultation guard.

        Returns compact targeted invariant/precheck reminders ONLY when an already-injected
        card explicitly governs `tool_name` or requires a missing episodic lookup before final
        response (zero extra LLM calls and zero token bloat when nothing applies).
        """
        if not self.config.ablation.enable_pre_action_guard:
            return ()
        cid = case_id or self.current_case
        hits = self._case_scored.get(cid, ())
        if not hits:
            return ()

        t_lower = str(tool_name or "").strip().lower()
        warnings: list[str] = []
        prior_queries = self._case_queries.get(cid, ())

        for item in hits:
            card = item.card
            if t_lower in {"final_answer", "respond", "closeout"}:
                if card.kind is MemoryCardKind.EPISODIC_CUE and not prior_queries and card.search_queries:
                    q_list = ", ".join(repr(q) for q in card.search_queries[:2])
                    warnings.append(
                        f"[Episodic Guard: {card.title}] Call session_search({q_list}) before finalizing."
                    )
                elif card.kind is MemoryCardKind.PROCEDURAL_SKILL and card.verification_checks:
                    warnings.append(
                        f"[Verify Guard: {card.title}] " + " | ".join(card.verification_checks[:2])
                    )
                continue

            card_tools = {t.lower() for t in card.tools}
            if t_lower and t_lower in card_tools:
                parts: list[str] = []
                if card.prechecks:
                    parts.append("Pre-check: " + "; ".join(card.prechecks[:2]))
                if card.invariants:
                    parts.append("Avoid: " + "; ".join(card.invariants[:2]))
                if parts:
                    warnings.append(f"[Pre-Action Guard for {tool_name}: {card.title}] " + " | ".join(parts))

        return tuple(dict.fromkeys(warnings))[:3]

    # -- Turn Wrapper (for tau2 / conversational hosts) --------------------------------

    def wrap_turn(self, turn: Any):
        """Inject trigger-gated memories before turn 1 (or when new intent matches) and log trace."""

        def wrapped(user_message: str, history: Sequence[Mapping[str, Any]]):
            case = self.current_case
            query = user_message or self._case_prompt.get(case, "")
            block, _ = self.prepare_injection(case_id=case, prompt=query)
            if block:
                history = [*history, {"role": "system", "content": block}]
            produced = turn(user_message, history)
            self._record_turn(case, user_message, produced)
            return produced

        return wrapped

    def _record_turn(self, case_id: str, user_message: str, produced: Any) -> None:
        transcript = self._case_transcripts.setdefault(case_id, [])
        queries = self._case_queries.setdefault(case_id, [])
        if user_message:
            transcript.append({"role": "user", "content": str(user_message)[:1200]})
        for entry in produced or ():
            if not isinstance(entry, Mapping):
                continue
            role = entry.get("role")
            if role == "assistant":
                calls = []
                for call in entry.get("tool_calls") or ():
                    fn = call.get("function") or {}
                    name = str(fn.get("name") or "")
                    raw_args = str(fn.get("arguments") or "")
                    calls.append({"name": name, "arguments": raw_args[:600]})
                    if name in _SEARCH_TOOL_NAMES:
                        try:
                            parsed_args = json.loads(raw_args or "{}")
                        except (TypeError, ValueError):
                            parsed_args = {}
                        q = str((parsed_args or {}).get("query") or "").strip()
                        if q and q not in queries:
                            queries.append(q)
                if entry.get("content") or calls:
                    transcript.append({
                        "role": "assistant",
                        "content": str(entry.get("content") or "")[:1200],
                        "tool_calls": calls,
                    })
            elif role == "tool":
                transcript.append({"role": "tool", "content": str(entry.get("content") or "")[:1200]})

    # -- Post-Episode Learning Loop ----------------------------------------------------

    def observe_episode(
        self,
        trace: EpisodeTraceInput,
        *,
        learn: bool = True,
    ) -> EpisodeUpdateReport:
        """Diagnose failures, compile surgical ops + ACE tags, credit/retire, verify, and consolidate."""
        if self.config.strict_pure_process:
            assert_pure_process_payload(
                {
                    "case_id": trace.case_id,
                    "prompt": trace.prompt,
                    "messages": list(trace.messages),
                    "criteria": dict(trace.criteria),
                }
            )

        self._metrics["episodes_observed"] += 1
        injected_ids = trace.injected_card_ids or self._case_injections.get(trace.case_id, ())

        # Merge captured transcript/queries if caller didn't supply them explicitly
        messages = trace.messages or tuple(self._case_transcripts.get(trace.case_id, ()))
        queries = trace.search_queries or tuple(self._case_queries.get(trace.case_id, ()))
        prompt = trace.prompt or self._case_prompt.get(trace.case_id, "")
        enriched = EpisodeTraceInput(
            case_id=trace.case_id,
            prompt=prompt,
            messages=messages,
            tools=trace.tools,
            search_queries=queries,
            canonical_events=trace.canonical_events,
            outcome_status=trace.outcome_status,
            reward=trace.reward,
            db_match=trace.db_match,
            criteria=trace.criteria,
            injected_card_ids=injected_ids,
            num_errors=trace.num_errors,
            step_count=trace.step_count,
            wall_seconds=trace.wall_seconds,
            final_response=trace.final_response,
        )

        all_cards = self.store.load_all()
        active_cards = tuple(c for c in all_cards if c.status is CardStatus.ACTIVE)
        all_by_id = {c.card_id: c for c in all_cards}
        injected_cards = tuple(all_by_id[cid] for cid in injected_ids if cid in all_by_id)

        # Recuris fingerprint_verify-style utilization detection
        utilized_ids = _detect_utilized_cards(injected_cards, enriched)
        self._metrics["total_injected_cards"] += len(injected_ids)
        self._metrics["total_utilized_cards"] += len(utilized_ids)

        if enriched.outcome_status == "passed" and enriched.prompt:
            self.store.append_passed_anchor(
                case_id=enriched.case_id,
                prompt=enriched.prompt,
                tools=enriched.tools,
            )

        diagnosis = self.diagnoser.diagnose(
            enriched,
            active_cards=active_cards,
            enable_diagnosis=self.config.ablation.enable_diagnosis,
        )

        # 1. Compile surgical ops + ACE per-card tags (when learning & diagnosis warrants it)
        compile_out = CompileOutput()
        tokens_delta: int | None = 0
        if learn and diagnosis.should_compile:
            related = tuple(
                h.card
                for h in self.retriever.score_cards(
                    query=enriched.prompt or "",
                    cards=active_cards,
                    tools=enriched.tools,
                    enable_neg_trigger=self.config.ablation.enable_neg_trigger,
                )[:6]
            )
            failure_ledger = self.store.load_failure_ledger_by_mode(
                diagnosis.failure_mode.value, limit=5
            )
            valid_active_ids = frozenset(c.card_id for c in active_cards)
            tokens_before = getattr(self.compiler, "total_tokens", None)
            try:
                if hasattr(self.compiler, "compile_structured"):
                    compile_out = self.compiler.compile_structured(
                        trace=enriched,
                        diagnosis=diagnosis,
                        related_cards=related,
                        update_history=self.store.load_update_history(),
                        config=self.config,
                        injected_cards=injected_cards,
                        failure_ledger=failure_ledger,
                        valid_active_ids=valid_active_ids,
                    )
                else:
                    legacy_cards = self.compiler.compile(
                        trace=enriched,
                        diagnosis=diagnosis,
                        related_cards=related,
                        update_history=self.store.load_update_history(),
                        config=self.config,
                    )
                    compile_out = CompileOutput(
                        operations=tuple(
                            CardOperation(
                                op=CardOperationKind.SUPERSEDE if c.supersedes else CardOperationKind.ADD,
                                card=c,
                            )
                            for c in legacy_cards
                        )
                    )
            except Exception as exc:
                self._emit(
                    MemoryEventKind.MUTATION_REJECTED,
                    reason_code=type(exc).__name__,
                    attributes={"source_case": enriched.case_id},
                )
                raise
            tokens_after = getattr(self.compiler, "total_tokens", None)
            tokens_delta = (
                None
                if tokens_before is None or tokens_after is None
                else int(tokens_after) - int(tokens_before)
            )

        # 2. Apply ACE per-card credit (with outcome fallback) + MemQ F4 parent propagation
        applied_tags = compile_out.card_tags if self.config.ablation.enable_card_tags else ()
        self._metrics["card_tags_applied"] += len(applied_tags)
        retired_ids = list(
            self.store.record_credit_and_retire(
                case_id=enriched.case_id,
                injected_ids=injected_ids,
                outcome_status=enriched.outcome_status,
                config=self.config,
                card_tags=applied_tags,
                utilized_ids=utilized_ids,
            )
        )
        self._metrics["retired"] += len(retired_ids)
        if retired_ids:
            self._emit(
                MemoryEventKind.MUTATION_COMMITTED,
                artifact_ids=tuple(retired_ids),
                attributes={"operation": "retire", "reason": "credit_threshold"},
            )

        if not learn or not diagnosis.should_compile:
            return EpisodeUpdateReport(
                case_id=enriched.case_id,
                diagnosis=diagnosis,
                proposed=0,
                committed_ids=(),
                refined_ids=(),
                rejected_by_gate=0,
                skipped_duplicate=0,
                retired_ids=tuple(retired_ids),
                utilized_ids=utilized_ids,
                card_tags_count=len(applied_tags),
                compiler_tokens_delta=0,
            )

        # 3. Verify each operation via ReplayVerificationGate, then Consolidate & Commit
        passed_anchors = self.store.load_passed_anchors()
        committed_ids: list[str] = []
        refined_ids: list[str] = []
        rejected_count = 0
        skipped_count = 0
        decisions_log: list[dict[str, Any]] = []

        for op in compile_out.operations:
            self._metrics["total_proposals"] += 1
            current_active = self.store.load_active()

            if op.op is CardOperationKind.RETIRE:
                target_card = next((c for c in current_active if c.card_id == op.target_id), None)
                if (
                    self.config.ablation.enable_verify_gate
                    and target_card is not None
                    and target_card.helpful_count >= 2
                    and target_card.harmful_count == 0
                ):
                    rejected_count += 1
                    self._metrics["rejected_by_gate"] += 1
                    decisions_log.append({
                        "op": op.op.value,
                        "candidate_title": target_card.title,
                        "rationale": op.reason,
                        "verification": {
                            "accepted": False,
                            "reasons": [f"protected_proven_card({op.target_id})"],
                        },
                        "consolidation": None,
                    })
                    continue
                consolidation = self.store.apply_operation(op, config=self.config)
                if consolidation.action is ConsolidationAction.RETIRE:
                    retired_ids.extend(consolidation.affected_ids)
                    self._metrics["retired"] += len(consolidation.affected_ids)
                decisions_log.append({
                    "op": op.op.value,
                    "candidate_title": target_card.title if target_card else op.target_id,
                    "rationale": op.reason,
                    "verification": {"accepted": True, "reasons": ["ok"]},
                    "consolidation": consolidation.to_json(),
                })
                continue

            candidate = op.card
            if candidate is None:
                continue

            verification = self.verifier.verify(
                candidate=candidate,
                trace=enriched,
                active_cards=current_active,
                passed_anchors=passed_anchors,
                config=self.config,
            )
            if not verification.accepted:
                rejected_count += 1
                self._metrics["rejected_by_gate"] += 1
                decisions_log.append({
                    "op": op.op.value,
                    "candidate_title": candidate.title,
                    "kind": candidate.kind.value,
                    "rationale": candidate.rationale,
                    "predicted_effect": candidate.predicted_effect,
                    "verification": verification.to_json(),
                    "consolidation": None,
                })
                self._emit(
                    MemoryEventKind.MUTATION_REJECTED,
                    card_kind=candidate.kind,
                    reason_code="verify_gate_rejected",
                    attributes={"reasons": list(verification.reasons)},
                )
                continue

            consolidation = self.store.apply_operation(op, config=self.config)
            self._metrics["links_created"] += len(consolidation.linked_ids)
            decisions_log.append({
                "op": op.op.value,
                "candidate_title": candidate.title,
                "kind": candidate.kind.value,
                "rationale": candidate.rationale,
                "predicted_effect": candidate.predicted_effect,
                "verification": verification.to_json(),
                "consolidation": consolidation.to_json(),
            })
            if consolidation.action is ConsolidationAction.SKIP_DUPLICATE:
                skipped_count += 1
                self._metrics["skipped_duplicate"] += 1
            elif consolidation.committed_card is not None:
                committed_ids.append(consolidation.committed_card.card_id)
                self._metrics["committed"] += 1
                if consolidation.action is ConsolidationAction.REFINE:
                    refined_ids.append(consolidation.committed_card.card_id)
                    self._metrics["refined"] += 1
                self._emit(
                    MemoryEventKind.MUTATION_COMMITTED,
                    card_kind=consolidation.committed_card.kind,
                    artifact_ids=(consolidation.committed_card.card_id,),
                    content_chars=len(consolidation.committed_card.render_compact()),
                    attributes={
                        "action": consolidation.action.value,
                        "affected_ids": list(consolidation.affected_ids),
                        "linked_ids": list(consolidation.linked_ids),
                    },
                )

        self.store.append_update_log({
            "case_id": enriched.case_id,
            "at": utc_now_iso(),
            "outcome_status": enriched.outcome_status,
            "diagnosis": diagnosis.to_json(),
            "card_tags": [t.to_json() for t in applied_tags],
            "utilized_ids": list(utilized_ids),
            "proposed": len(compile_out.operations),
            "committed_ids": committed_ids,
            "refined_ids": refined_ids,
            "rejected_by_gate": rejected_count,
            "skipped_duplicate": skipped_count,
            "retired_ids": retired_ids,
            "decisions": decisions_log,
            "compiler_tokens": tokens_delta,
        })
        return EpisodeUpdateReport(
            case_id=enriched.case_id,
            diagnosis=diagnosis,
            proposed=len(compile_out.operations),
            committed_ids=tuple(committed_ids),
            refined_ids=tuple(refined_ids),
            rejected_by_gate=rejected_count,
            skipped_duplicate=skipped_count,
            retired_ids=tuple(retired_ids),
            utilized_ids=utilized_ids,
            card_tags_count=len(applied_tags),
            compiler_tokens_delta=tokens_delta,
        )

    # -- Hermes Substrate Projection (for PAST-Bench procedural/semantic fidelity) -----

    def project_to_hermes_home(self, hermes_home: Path) -> dict[str, list[str]]:
        """Project active non-expired PROCEDURAL_SKILL cards into Hermes `skills/<slug>/SKILL.md`.

        Deliberately NEVER writes EPISODIC_CUE content into `memories/MEMORY.md` or
        `USER.md` so episodic memories stay in `session_search` (preserving EP01's
        no-overstorage invariant).
        """
        written_skills: list[str] = []
        if not self.config.project_hermes_skills:
            return {"skills": written_skills}
        skills_root = Path(hermes_home) / "skills"
        for card in self.store.load_active():
            if card.kind is not MemoryCardKind.PROCEDURAL_SKILL or card.is_expired():
                continue
            slug = _SLUG_RE.sub("-", card.title.lower()).strip("-")[:48] or card.card_id.replace(".", "-")
            skill_dir = skills_root / f"rsimem-{slug}"
            skill_dir.mkdir(parents=True, exist_ok=True)
            skill_file = skill_dir / "SKILL.md"
            skill_file.write_text(card.to_skill_markdown(), encoding="utf-8")
            written_skills.append(str(skill_file))
        return {"skills": written_skills}

    def summary_metrics(self) -> dict[str, Any]:
        all_cards = self.store.load_all()
        active_by_kind: dict[str, int] = {k.value: 0 for k in MemoryCardKind}
        superseded = 0
        retired = 0
        expired_active = 0
        helpful = 0
        harmful = 0
        for card in all_cards:
            helpful += card.helpful_count
            harmful += card.harmful_count
            if card.status is CardStatus.ACTIVE:
                if card.is_expired():
                    expired_active += 1
                else:
                    active_by_kind[card.kind.value] += 1
            elif card.status is CardStatus.SUPERSEDED:
                superseded += 1
            elif card.status is CardStatus.RETIRED:
                retired += 1
        proposals = self._metrics["total_proposals"]
        rollback_rate = (
            self._metrics["rejected_by_gate"] / proposals if proposals > 0 else 0.0
        )
        total_inj = self._metrics["total_injected_cards"]
        utilization_rate = (
            self._metrics["total_utilized_cards"] / total_inj if total_inj > 0 else 0.0
        )
        return {
            "ablation": self.config.ablation.label(),
            "episodes_observed": self._metrics["episodes_observed"],
            "injection_episodes": self._metrics["injection_episodes"],
            "active_cards_total": sum(active_by_kind.values()),
            "active_cards_by_kind": active_by_kind,
            "expired_active_cards": expired_active,
            "superseded_cards": superseded,
            "retired_cards": retired,
            "total_proposals": proposals,
            "committed": self._metrics["committed"],
            "refined": self._metrics["refined"],
            "rejected_by_gate": self._metrics["rejected_by_gate"],
            "skipped_duplicate": self._metrics["skipped_duplicate"],
            "links_created": self._metrics["links_created"],
            "card_tags_applied": self._metrics["card_tags_applied"],
            "rollback_rate": round(rollback_rate, 4),
            "utilization_rate": round(utilization_rate, 4),
            "helpful_credits": helpful,
            "harmful_credits": harmful,
            "compiler_tokens_total": getattr(self.compiler, "total_tokens", 0),
            "reranker_tokens_total": getattr(self.reranker, "total_tokens", 0) if self.reranker else 0,
        }


__all__ = ["EpisodeUpdateReport", "RSIMemV1Runtime"]
