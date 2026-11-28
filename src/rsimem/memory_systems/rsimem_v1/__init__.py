"""RSIMem v1: Failure-Attributed Multi-Surface Memory Evolution.

Addresses all five empirical failure modes of RSIMem v0 (AdaMem / outcome-lessons /
doc-routes) and synthesizes verified SOTA mechanisms from 13 audited systems:
1. Multi-surface failure diagnosis & MemSkill 3-way attribution (storage vs retrieval vs
   quality) + MemP in-place refinement targeting.
2. Typed structured memory compilation with dual-mode prompts (ReasoningBank), explicit
   negative triggers, binding/TTL scoping (Hermes+), ACE per-card tagging, surgical
   delta operations (ADD/REFINE/SUPERSEDE/RETIRE), ALTK-Evolve fail-closed validation,
   and SIM grouped failure history.
3. Trigger-gated hybrid retrieval with TTL expiry, negative-trigger suppression, entity
   boost, A-MEM 1-hop link expansion, optional zero-embedding LLM catalog reranking, and
   Recuris/Hermes+-inspired pre-action boundary guards.
4. Semantic consolidation + 4-check pre-commit verification gate + ACE/MemQ F4 credit
   propagation & empirical retirement.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .compiler import (
    CardCompileError,
    CardCompiler,
    HeuristicCardCompiler,
    HttpCardCompiler,
)
from .consolidation import CardStore
from .diagnosis import LifecycleDiagnoser
from .retrieval import (
    CatalogReranker,
    Embedder,
    HttpCatalogReranker,
    HttpEmbeddingClient,
    HybridRetriever,
    LocalHashEmbedder,
    ScoredCard,
)
from .runtime import EpisodeUpdateReport, RSIMemV1Runtime
from .schema import (
    CardOperation,
    CardOperationKind,
    CardStatus,
    CardTag,
    CardTagKind,
    CompileOutput,
    ConsolidationAction,
    ConsolidationDecision,
    DEFAULT_V1_CHANNELS,
    DiagnosisResult,
    EpisodeTraceInput,
    FailureMode,
    MemoryCard,
    MemoryCardKind,
    RSIMEM_V1_SCHEMA,
    RSIMemV1Config,
    V1AblationConfig,
    VerificationDecision,
    assert_pure_process_payload,
    parse_iso_utc,
)
from .verifier import ReplayVerificationGate


def rsimem_v1_contribution(
    *,
    state_dir: Path,
    compiler: CardCompiler,
    config: RSIMemV1Config | None = None,
    embedder: Embedder | None = None,
    reranker: CatalogReranker | None = None,
    observer_factory: Any = None,
):
    """Build a tau2-compatible ``MethodContribution`` backed by :class:`RSIMemV1Runtime`."""
    from rsimem.campaign.tau2_arm import MethodContribution

    cfg = config or RSIMemV1Config()
    effective_reranker = reranker
    if effective_reranker is None and cfg.ablation.enable_llm_rerank and isinstance(compiler, HttpCardCompiler):
        effective_reranker = HttpCatalogReranker(
            base_url=compiler.base_url,
            api_key=compiler.api_key,
            model=compiler.model,
            reasoning_effort=compiler.reasoning_effort,
            request_executor=compiler.request_executor,
        )

    runtime = RSIMemV1Runtime(
        state_dir=state_dir,
        compiler=compiler,
        config=cfg,
        embedder=embedder,
        reranker=effective_reranker,
    )

    def wrap(turn: Any, case_id: str):
        runtime.current_case = case_id
        if observer_factory is not None:
            runtime.observer = observer_factory(case_id)
        return runtime.wrap_turn(turn)

    def observe(record: Any) -> None:
        outcome_status = (
            "passed"
            if getattr(record, "reward", None) == 1.0
            else ("failed" if getattr(record, "reward", None) is not None else "unknown")
        )
        runtime.observe_episode(
            EpisodeTraceInput(
                case_id=str(record.case_id),
                prompt="",
                tools=tuple(getattr(record, "tools", ()) or ()),
                canonical_events=tuple(getattr(record, "canonical_events", ()) or ()),
                outcome_status=outcome_status,
                reward=getattr(record, "reward", None),
                db_match=getattr(record, "db_match", None),
                criteria=dict(getattr(record, "criteria", None) or {}),
                num_errors=int(getattr(record, "num_errors", 0) or 0),
                step_count=int(getattr(record, "step_count", 0) or 0),
                wall_seconds=getattr(record, "wall_seconds", None),
            ),
            learn=True,
        )

    return MethodContribution(
        method_id=f"rsimem_v1[{cfg.ablation.label()}]",
        wrap_turn=wrap,
        observe=observe,
        retrieval_hints=runtime.retrieval_hints if cfg.ablation.enable_tool_prefetch else None,
    )


__all__ = [
    "CardCompileError",
    "CardCompiler",
    "CardOperation",
    "CardOperationKind",
    "CardStatus",
    "CardStore",
    "CardTag",
    "CardTagKind",
    "CatalogReranker",
    "CompileOutput",
    "ConsolidationAction",
    "ConsolidationDecision",
    "DEFAULT_V1_CHANNELS",
    "DiagnosisResult",
    "Embedder",
    "EpisodeTraceInput",
    "EpisodeUpdateReport",
    "FailureMode",
    "HeuristicCardCompiler",
    "HttpCardCompiler",
    "HttpCatalogReranker",
    "HttpEmbeddingClient",
    "HybridRetriever",
    "LifecycleDiagnoser",
    "LocalHashEmbedder",
    "MemoryCard",
    "MemoryCardKind",
    "RSIMEM_V1_SCHEMA",
    "RSIMemV1Config",
    "RSIMemV1Runtime",
    "ReplayVerificationGate",
    "ScoredCard",
    "V1AblationConfig",
    "VerificationDecision",
    "assert_pure_process_payload",
    "parse_iso_utc",
    "rsimem_v1_contribution",
]
