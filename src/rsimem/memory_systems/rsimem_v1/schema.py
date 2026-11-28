"""Typed data contracts for RSIMem v1 (Failure-Attributed Multi-Surface Memory Evolution).

All records are host-neutral, JSON-serializable, and enforce pure-process evidence
isolation (rejecting hidden answers, gold labels, and grader internals).

Incorporates verified SOTA schema primitives from audited open-source systems:
- Negative triggers ("when NOT to apply", ReasoningBank)
- Binding vs. archival rendering & TTL expiry for temporary exceptions (Hermes+)
- Explicit entity scoping & disambiguation (Hermes+, SimpleMem)
- Rationale & predicted effect for grouped failure ledgers (SIM)
- Bidirectional 1-hop neighbor links (A-MEM)
- F4 provenance parent links for decayed credit propagation (MemQ)
- Authoritative revision history & fail-closed ID validation (ALTK-Evolve)
- Per-card helpful/harmful/neutral attribution & surgical delta ops (ACE, MemP)
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Mapping, Sequence

from rsimem.memory.contracts import MemoryKind
from rsimem.memory.feedback_channels import FEEDBACK_CHANNELS

RSIMEM_V1_SCHEMA = "rsimem-v1-memory-card-v1"

#: Forbidden keys in pure-process payloads (includes plural variants to fix v0 bypass).
FORBIDDEN_PURE_PROCESS_KEYS: frozenset[str] = frozenset({
    "answer",
    "answers",
    "gold_answer",
    "gold_answers",
    "golden_feedback",
    "grader",
    "graders",
    "judge",
    "judges",
    "official_score",
    "official_scores",
    "score",
    "scores",
    "hidden_answer",
    "hidden_answers",
    "reference_answer",
    "reference_answers",
    "future_evaluation",
    "task_score",
    "task_scores",
    "required_documents",
})


class MemoryCardKind(StrEnum):
    """Typed structured memory surfaces managed by RSIMem v1."""

    SEMANTIC_RULE = "semantic_rule"
    EPISODIC_CUE = "episodic_cue"
    PROCEDURAL_SKILL = "procedural_skill"
    RETRIEVAL_ROUTE = "retrieval_route"

    @property
    def standard_memory_kind(self) -> MemoryKind:
        if self in {MemoryCardKind.SEMANTIC_RULE, MemoryCardKind.RETRIEVAL_ROUTE}:
            return MemoryKind.SEMANTIC
        if self is MemoryCardKind.EPISODIC_CUE:
            return MemoryKind.EPISODIC
        return MemoryKind.PROCEDURAL


class CardStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    RETIRED = "retired"


class FailureMode(StrEnum):
    """Lifecycle failure breakpoints diagnosed from deployment-visible traces."""

    NO_FAILURE_REUSABLE = "no_failure_reusable"
    MISSING_SEMANTIC_RULE = "missing_semantic_rule"
    STALE_RULE_CONFLICT = "stale_rule_conflict"
    EPISODIC_PULL_MISS = "episodic_pull_miss"
    RETRIEVAL_QUERY_MISS = "retrieval_query_miss"
    RETRIEVAL_MISS_EXISTING_CARD = "retrieval_miss_existing_card"
    PROCEDURAL_STEP_OMISSION = "procedural_step_omission"
    RULE_APPLICATION_ERROR = "rule_application_error"
    INJECTION_NOISE = "injection_noise"
    NO_SIGNAL = "no_signal"


class ConsolidationAction(StrEnum):
    ADD = "add"
    MERGE = "merge"
    REFINE = "refine"
    SUPERSEDE = "supersede"
    RETIRE = "retire"
    SKIP_DUPLICATE = "skip_duplicate"


class CardTagKind(StrEnum):
    """ACE-style per-card trajectory attribution tag."""

    HELPFUL = "helpful"
    HARMFUL = "harmful"
    NEUTRAL = "neutral"


class CardOperationKind(StrEnum):
    """Surgical delta operations supported by the RSIMem v1 compiler and store."""

    ADD = "add"
    REFINE = "refine"
    SUPERSEDE = "supersede"
    RETIRE = "retire"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso_utc(raw: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp into timezone-aware UTC datetime, or None."""
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def assert_pure_process_payload(value: object, *, allow_outcome: bool = True) -> None:
    """Reject hidden grader/answer/score leakage recursively (fail-closed)."""

    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key).strip().lower().replace("-", "_")
            if key in FORBIDDEN_PURE_PROCESS_KEYS:
                raise ValueError(f"RSIMem v1 pure-process payload contains forbidden field: {key}")
            assert_pure_process_payload(child, allow_outcome=allow_outcome)
    elif isinstance(value, (list, tuple)):
        for child in value:
            assert_pure_process_payload(child, allow_outcome=allow_outcome)


@dataclass(frozen=True, slots=True)
class V1AblationConfig:
    """Independent switches corresponding 1-to-1 to the ACL ablation table."""

    enable_diagnosis: bool = True
    structured_cards: bool = True
    enable_gating: bool = True
    enable_consolidation: bool = True
    enable_verify_gate: bool = True
    enable_credit_retirement: bool = True
    enable_tool_prefetch: bool = True
    #: ACE-style per-card helpful/harmful/neutral attribution (vs coarse episode credit).
    enable_card_tags: bool = True
    #: ReasoningBank-style negative trigger suppression ("when NOT to apply").
    enable_neg_trigger: bool = True
    #: A-MEM-style 1-hop linked neighbor expansion within injection budget.
    enable_link_expansion: bool = True
    #: Optional zero-embedding LLM catalog selector/reranker using the same base model.
    enable_llm_rerank: bool = False
    #: Recuris/Hermes+-inspired lightweight pre-action/closeout consultation guard.
    enable_pre_action_guard: bool = True

    def label(self) -> str:
        off = [
            name
            for name, enabled in (
                ("diag", self.enable_diagnosis),
                ("struct", self.structured_cards),
                ("gate", self.enable_gating),
                ("consol", self.enable_consolidation),
                ("verify", self.enable_verify_gate),
                ("retire", self.enable_credit_retirement),
                ("prefetch", self.enable_tool_prefetch),
                ("tags", self.enable_card_tags),
                ("negtrig", self.enable_neg_trigger),
                ("links", self.enable_link_expansion),
                ("guard", self.enable_pre_action_guard),
            )
            if not enabled
        ]
        extras = ["llm_rerank"] if self.enable_llm_rerank else []
        if not off and not extras:
            return "full"
        parts: list[str] = []
        if off:
            parts.append("no_" + "+".join(off))
        if extras:
            parts.append("with_" + "+".join(extras))
        return "__".join(parts)

    def to_json(self) -> dict[str, bool]:
        return asdict(self)

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any] | None) -> "V1AblationConfig":
        if not payload:
            return cls()
        return cls(
            enable_diagnosis=bool(payload.get("enable_diagnosis", True)),
            structured_cards=bool(payload.get("structured_cards", True)),
            enable_gating=bool(payload.get("enable_gating", True)),
            enable_consolidation=bool(payload.get("enable_consolidation", True)),
            enable_verify_gate=bool(payload.get("enable_verify_gate", True)),
            enable_credit_retirement=bool(payload.get("enable_credit_retirement", True)),
            enable_tool_prefetch=bool(payload.get("enable_tool_prefetch", True)),
            enable_card_tags=bool(payload.get("enable_card_tags", True)),
            enable_neg_trigger=bool(payload.get("enable_neg_trigger", True)),
            enable_link_expansion=bool(payload.get("enable_link_expansion", True)),
            enable_llm_rerank=bool(payload.get("enable_llm_rerank", False)),
            enable_pre_action_guard=bool(payload.get("enable_pre_action_guard", True)),
        )


DEFAULT_V1_CHANNELS: tuple[str, ...] = (
    "terminal_outcome",
    "trajectory",
    "canonical_events",
    "provenance_joins",
    "update_process_memory",
    "resource_telemetry",
)


@dataclass(frozen=True, slots=True)
class RSIMemV1Config:
    """Runtime hyperparameters for RSIMem v1."""

    channels: tuple[str, ...] = DEFAULT_V1_CHANNELS
    ablation: V1AblationConfig = field(default_factory=V1AblationConfig)
    #: Minimum hybrid retrieval score required to inject a card into context.
    min_inject_score: float = 0.24
    #: Higher confidence bar for automatic tool-layer prefetch (eliminates 0.00 random hits).
    min_prefetch_score: float = 0.34
    #: Maximum cards injected per turn across all surfaces.
    max_inject_cards: int = 5
    #: Maximum cards injected per single memory surface kind.
    max_cards_per_kind: int = 2
    #: Total character budget for the injected `<rsimem_v1_memory>` block.
    max_inject_chars: int = 2600
    #: Maximum new cards compiled per completed episode.
    max_cards_per_episode: int = 2
    #: Cosine similarity threshold above which two cards are considered redundant duplicates.
    duplicate_similarity: float = 0.86
    #: Cosine similarity threshold above which two cards of the same kind merge/consolidate.
    merge_similarity: float = 0.68
    #: Cosine similarity threshold above which two active cards form a 1-hop A-MEM link.
    link_similarity: float = 0.42
    #: Minimum harmful injections (with zero helpful) before automatic card retirement.
    retire_harmful_threshold: int = 2
    #: MemQ F4 decayed credit propagation factor along `derived_from` edges (non-zero!).
    credit_decay_gamma: float = 0.5
    #: Maximum fraction of unrelated passed anchors a new trigger may match before rejection.
    max_overbroad_anchor_ratio: float = 0.70
    #: Top coarse candidates passed to optional LLM catalog reranker on large stores.
    rerank_top_n: int = 12
    #: Store size below which optional LLM catalog reranker inspects the entire active catalog.
    max_catalog_direct_rerank: int = 40
    #: Whether to project active procedural skills to Hermes `skills/` when a Hermes home is given.
    project_hermes_skills: bool = True
    #: Whether to enforce strict pure-process key checks on input traces.
    strict_pure_process: bool = False

    def __post_init__(self) -> None:
        cleaned = tuple(dict.fromkeys(str(c).strip() for c in self.channels if str(c).strip()))
        unknown = sorted(set(cleaned) - FEEDBACK_CHANNELS)
        if unknown:
            raise ValueError(f"unknown feedback channels for RSIMem v1: {unknown}")
        if "counterfactual_replay" in cleaned:
            raise ValueError("counterfactual_replay has no live producer in RSIMem v1")
        object.__setattr__(self, "channels", cleaned)
        if not 0.0 <= self.min_inject_score <= 1.0:
            raise ValueError("min_inject_score must be in [0, 1]")
        if not 0.0 <= self.min_prefetch_score <= 1.0:
            raise ValueError("min_prefetch_score must be in [0, 1]")
        if not 0.0 <= self.credit_decay_gamma <= 1.0:
            raise ValueError("credit_decay_gamma must be in [0, 1]")
        if not 0.0 <= self.link_similarity <= 1.0:
            raise ValueError("link_similarity must be in [0, 1]")
        if self.max_inject_cards < 1 or self.max_cards_per_kind < 1:
            raise ValueError("injection card limits must be positive")
        if self.max_inject_chars < 200:
            raise ValueError("max_inject_chars must be >= 200")

    def to_json(self) -> dict[str, Any]:
        return {
            "channels": list(self.channels),
            "ablation": self.ablation.to_json(),
            "min_inject_score": self.min_inject_score,
            "min_prefetch_score": self.min_prefetch_score,
            "max_inject_cards": self.max_inject_cards,
            "max_cards_per_kind": self.max_cards_per_kind,
            "max_inject_chars": self.max_inject_chars,
            "max_cards_per_episode": self.max_cards_per_episode,
            "duplicate_similarity": self.duplicate_similarity,
            "merge_similarity": self.merge_similarity,
            "link_similarity": self.link_similarity,
            "retire_harmful_threshold": self.retire_harmful_threshold,
            "credit_decay_gamma": self.credit_decay_gamma,
            "max_overbroad_anchor_ratio": self.max_overbroad_anchor_ratio,
            "rerank_top_n": self.rerank_top_n,
            "max_catalog_direct_rerank": self.max_catalog_direct_rerank,
            "project_hermes_skills": self.project_hermes_skills,
            "strict_pure_process": self.strict_pure_process,
        }

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any] | None) -> "RSIMemV1Config":
        if not payload:
            return cls()
        channels = payload.get("channels")
        return cls(
            channels=tuple(channels) if channels is not None else DEFAULT_V1_CHANNELS,
            ablation=V1AblationConfig.from_mapping(payload.get("ablation")),
            min_inject_score=float(payload.get("min_inject_score", 0.24)),
            min_prefetch_score=float(payload.get("min_prefetch_score", 0.34)),
            max_inject_cards=int(payload.get("max_inject_cards", 5)),
            max_cards_per_kind=int(payload.get("max_cards_per_kind", 2)),
            max_inject_chars=int(payload.get("max_inject_chars", 2600)),
            max_cards_per_episode=int(payload.get("max_cards_per_episode", 2)),
            duplicate_similarity=float(payload.get("duplicate_similarity", 0.86)),
            merge_similarity=float(payload.get("merge_similarity", 0.68)),
            link_similarity=float(payload.get("link_similarity", 0.42)),
            retire_harmful_threshold=int(payload.get("retire_harmful_threshold", 2)),
            credit_decay_gamma=float(payload.get("credit_decay_gamma", 0.5)),
            max_overbroad_anchor_ratio=float(payload.get("max_overbroad_anchor_ratio", 0.70)),
            rerank_top_n=int(payload.get("rerank_top_n", 12)),
            max_catalog_direct_rerank=int(payload.get("max_catalog_direct_rerank", 40)),
            project_hermes_skills=bool(payload.get("project_hermes_skills", True)),
            strict_pure_process=bool(payload.get("strict_pure_process", False)),
        )


@dataclass(frozen=True, slots=True)
class MemoryCard:
    """One structured, trigger-indexed memory artifact managed by RSIMem v1."""

    kind: MemoryCardKind
    title: str
    trigger: str
    content: str
    source_case: str
    scope: str = "durable"
    #: ReasoningBank-inspired explicit negative boundary ("when NOT to apply").
    negative_trigger: str = ""
    #: Hermes+-inspired explicit canonical entity/domain scope for disambiguation.
    entity: str = ""
    #: Hermes+-inspired binding flag separating MUST-follow rules from archival context.
    binding: bool = False
    #: Hermes+-inspired ISO-8601 UTC expiration timestamp for temporary exceptions/waivers.
    expires_at: str = ""
    #: SIM-inspired rationale explaining WHY this memory/revision was introduced.
    rationale: str = ""
    #: SIM-inspired predicted observable improvement from applying this memory.
    predicted_effect: str = ""
    prechecks: tuple[str, ...] = ()
    steps: tuple[str, ...] = ()
    invariants: tuple[str, ...] = ()
    verification_checks: tuple[str, ...] = ()
    search_queries: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    supersedes: tuple[str, ...] = ()
    #: A-MEM-inspired 1-hop related card links populated during consolidation.
    links: tuple[str, ...] = ()
    #: MemQ F4 provenance parent card IDs injected when this card was compiled.
    derived_from: tuple[str, ...] = ()
    #: ALTK-Evolve-inspired authoritative revision lineage.
    revision_history: tuple[str, ...] = ()
    status: CardStatus = CardStatus.ACTIVE
    confidence: float = 0.75
    version: int = 1
    helpful_count: int = 0
    harmful_count: int = 0
    neutral_count: int = 0
    #: Decayed fractional credit propagated from descendant cards (MemQ F4).
    propagated_credit: float = 0.0
    injection_count: int = 0
    utilization_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    card_id: str = ""
    embedding: tuple[float, ...] = ()
    schema: str = RSIMEM_V1_SCHEMA

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", MemoryCardKind(self.kind))
        object.__setattr__(self, "status", CardStatus(self.status))
        title = str(self.title or "").strip()
        trigger = str(self.trigger or "").strip()
        content = str(self.content or "").strip()
        if not title:
            raise ValueError("MemoryCard requires a non-empty title")
        if not trigger:
            raise ValueError("MemoryCard requires a non-empty trigger")
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "trigger", trigger)
        object.__setattr__(self, "content", content)
        object.__setattr__(self, "scope", str(self.scope or "durable").strip().lower())
        object.__setattr__(self, "negative_trigger", str(self.negative_trigger or "").strip())
        object.__setattr__(self, "entity", str(self.entity or "").strip())
        object.__setattr__(self, "binding", bool(self.binding))
        object.__setattr__(self, "expires_at", str(self.expires_at or "").strip())
        object.__setattr__(self, "rationale", str(self.rationale or "").strip())
        object.__setattr__(self, "predicted_effect", str(self.predicted_effect or "").strip())
        for field_name in (
            "prechecks",
            "steps",
            "invariants",
            "verification_checks",
            "search_queries",
            "tools",
            "supersedes",
            "links",
            "derived_from",
            "revision_history",
        ):
            raw = getattr(self, field_name)
            cleaned = tuple(
                dict.fromkeys(str(item).strip() for item in (raw or ()) if str(item).strip())
            )
            object.__setattr__(self, field_name, cleaned)
        object.__setattr__(self, "confidence", max(0.0, min(1.0, float(self.confidence))))
        object.__setattr__(self, "propagated_credit", float(self.propagated_credit))
        object.__setattr__(self, "embedding", tuple(float(x) for x in (self.embedding or ())))
        if not self.card_id:
            digest_payload = json.dumps(
                {
                    "kind": self.kind.value,
                    "title": self.title,
                    "trigger": self.trigger,
                    "negative_trigger": self.negative_trigger,
                    "entity": self.entity,
                    "content": self.content,
                    "steps": list(self.steps),
                    "search_queries": list(self.search_queries),
                    "source_case": self.source_case,
                    "version": self.version,
                },
                sort_keys=True,
                ensure_ascii=True,
            )
            digest = hashlib.sha256(digest_payload.encode("utf-8")).hexdigest()[:20]
            object.__setattr__(self, "card_id", f"v1.{self.kind.value}.{digest}")

    def is_expired(self, *, now: datetime | None = None) -> bool:
        """Return True iff `expires_at` is a valid timestamp in the past."""
        expiry = parse_iso_utc(self.expires_at)
        if expiry is None:
            return False
        ref = now.astimezone(timezone.utc) if now is not None else datetime.now(timezone.utc)
        return expiry <= ref

    @property
    def utility_prior(self) -> float:
        """Beta-smoothed empirical reliability prior in (0, 1) including F4 propagated credit."""
        eff_helpful = self.helpful_count + max(0.0, self.propagated_credit)
        eff_harmful = self.harmful_count + max(0.0, -self.propagated_credit)
        return (eff_helpful + 1.0) / (eff_helpful + eff_harmful + 2.0)

    def searchable_text(self) -> str:
        """Text representation indexed by the hybrid retriever (excludes negative_trigger)."""
        parts = [
            self.entity,
            self.title,
            self.trigger,
            self.content,
            " ".join(self.prechecks),
            " ".join(self.steps),
            " ".join(self.invariants),
            " ".join(self.verification_checks),
            " ".join(self.search_queries),
            " ".join(self.tools),
        ]
        return "\n".join(part for part in parts if part)

    def render_compact(self) -> str:
        """Compact, actionable prompt rendering tailored to each memory kind."""
        badges: list[str] = []
        if self.binding:
            badges.append("BINDING")
        if self.entity:
            badges.append(f"entity:{self.entity}")
        if self.expires_at:
            badges.append(f"until:{self.expires_at[:10]}")
        badge_str = f" ({', '.join(badges)})" if badges else ""
        lines = [f"- [{self.title}]{badge_str} When: {self.trigger}"]
        if self.negative_trigger:
            lines.append(f"  Avoid when: {self.negative_trigger}")

        if self.kind is MemoryCardKind.SEMANTIC_RULE:
            scope_tag = f" ({self.scope})" if self.scope else ""
            lines.append(f"  Rule{scope_tag}: {self.content}")
            if self.invariants:
                lines.append(f"  Avoid: {'; '.join(self.invariants[:2])}")
        elif self.kind is MemoryCardKind.EPISODIC_CUE:
            if self.content:
                lines.append(f"  Action: {self.content}")
            if self.search_queries:
                lines.append(
                    "  MUST call session_search/lookup first with queries: "
                    + ", ".join(repr(q) for q in self.search_queries[:3])
                )
        elif self.kind is MemoryCardKind.RETRIEVAL_ROUTE:
            if self.search_queries:
                lines.append(
                    "  Search queries: " + ", ".join(repr(q) for q in self.search_queries[:4])
                )
            if self.content:
                lines.append(f"  Focus: {self.content}")
        else:  # PROCEDURAL_SKILL
            if self.prechecks:
                lines.append("  Pre-checks: " + " | ".join(self.prechecks[:3]))
            if self.steps:
                numbered = " -> ".join(f"{i+1}) {s}" for i, s in enumerate(self.steps[:5]))
                lines.append(f"  Steps: {numbered}")
            elif self.content:
                lines.append(f"  Procedure: {self.content}")
            if self.verification_checks:
                lines.append("  Verify before answering: " + " | ".join(self.verification_checks[:3]))
            if self.invariants:
                lines.append("  Pitfalls to avoid: " + "; ".join(self.invariants[:2]))
        return "\n".join(lines)

    def render_catalog_line(self) -> str:
        """Ultra-compact 1-line summary used by optional zero-embedding LLM catalog router."""
        parts = [f"[{self.card_id}] ({self.kind.value}) {self.title}"]
        if self.entity:
            parts.append(f"Entity: {self.entity}")
        parts.append(f"When: {self.trigger[:120]}")
        if self.negative_trigger:
            parts.append(f"Avoid: {self.negative_trigger[:80]}")
        return " | ".join(parts)

    def to_skill_markdown(self) -> str:
        """Render a PROCEDURAL_SKILL card as a valid Hermes `SKILL.md` file."""
        desc = f"{self.title}: {self.trigger}".replace("\n", " ").strip()[:180]
        slug = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in self.title.lower()).strip("-")
        slug = slug[:48] or "rsimem-skill"
        body = [
            "---",
            f"name: {slug}",
            f"description: {json.dumps(desc, ensure_ascii=True)}",
            "---",
            "",
            f"# {self.title}",
            "",
            f"**Trigger:** {self.trigger}",
        ]
        if self.negative_trigger:
            body.append(f"**Avoid when:** {self.negative_trigger}")
        if self.entity:
            body.append(f"**Scope / Entity:** {self.entity}")
        body.append("")
        if self.content:
            body.extend([self.content, ""])
        if self.prechecks:
            body.append("## Pre-checks")
            body.extend(f"- {item}" for item in self.prechecks)
            body.append("")
        if self.steps:
            body.append("## Procedure")
            body.extend(f"{idx}. {step}" for idx, step in enumerate(self.steps, start=1))
            body.append("")
        if self.verification_checks:
            body.append("## Verification Checklist")
            body.extend(f"- [ ] {check}" for check in self.verification_checks)
            body.append("")
        if self.invariants:
            body.append("## Pitfalls & Invariants")
            body.extend(f"- {inv}" for inv in self.invariants)
            body.append("")
        return "\n".join(body)

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "card_id": self.card_id,
            "kind": self.kind.value,
            "title": self.title,
            "trigger": self.trigger,
            "negative_trigger": self.negative_trigger,
            "entity": self.entity,
            "binding": self.binding,
            "expires_at": self.expires_at,
            "rationale": self.rationale,
            "predicted_effect": self.predicted_effect,
            "content": self.content,
            "source_case": self.source_case,
            "scope": self.scope,
            "prechecks": list(self.prechecks),
            "steps": list(self.steps),
            "invariants": list(self.invariants),
            "verification_checks": list(self.verification_checks),
            "search_queries": list(self.search_queries),
            "tools": list(self.tools),
            "supersedes": list(self.supersedes),
            "links": list(self.links),
            "derived_from": list(self.derived_from),
            "revision_history": list(self.revision_history),
            "status": self.status.value,
            "confidence": self.confidence,
            "version": self.version,
            "helpful_count": self.helpful_count,
            "harmful_count": self.harmful_count,
            "neutral_count": self.neutral_count,
            "propagated_credit": self.propagated_credit,
            "injection_count": self.injection_count,
            "utilization_count": self.utilization_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "embedding": list(self.embedding),
        }

    @classmethod
    def from_json(cls, payload: Mapping[str, Any]) -> "MemoryCard":
        return cls(
            card_id=str(payload.get("card_id") or ""),
            kind=MemoryCardKind(payload["kind"]),
            title=str(payload["title"]),
            trigger=str(payload["trigger"]),
            negative_trigger=str(payload.get("negative_trigger") or ""),
            entity=str(payload.get("entity") or ""),
            binding=bool(payload.get("binding", False)),
            expires_at=str(payload.get("expires_at") or ""),
            rationale=str(payload.get("rationale") or ""),
            predicted_effect=str(payload.get("predicted_effect") or ""),
            content=str(payload.get("content") or ""),
            source_case=str(payload.get("source_case") or "unknown"),
            scope=str(payload.get("scope") or "durable"),
            prechecks=tuple(payload.get("prechecks") or ()),
            steps=tuple(payload.get("steps") or ()),
            invariants=tuple(payload.get("invariants") or ()),
            verification_checks=tuple(payload.get("verification_checks") or ()),
            search_queries=tuple(payload.get("search_queries") or ()),
            tools=tuple(payload.get("tools") or ()),
            supersedes=tuple(payload.get("supersedes") or ()),
            links=tuple(payload.get("links") or ()),
            derived_from=tuple(payload.get("derived_from") or ()),
            revision_history=tuple(payload.get("revision_history") or ()),
            status=CardStatus(payload.get("status") or CardStatus.ACTIVE),
            confidence=float(payload.get("confidence", 0.75)),
            version=int(payload.get("version", 1)),
            helpful_count=int(payload.get("helpful_count", 0)),
            harmful_count=int(payload.get("harmful_count", 0)),
            neutral_count=int(payload.get("neutral_count", 0)),
            propagated_credit=float(payload.get("propagated_credit", 0.0)),
            injection_count=int(payload.get("injection_count", 0)),
            utilization_count=int(payload.get("utilization_count", 0)),
            created_at=str(payload.get("created_at") or utc_now_iso()),
            updated_at=str(payload.get("updated_at") or utc_now_iso()),
            embedding=tuple(payload.get("embedding") or ()),
            schema=str(payload.get("schema") or RSIMEM_V1_SCHEMA),
        )


@dataclass(frozen=True, slots=True)
class CardTag:
    """Per-injected-card utility attribution emitted by the compiler (ACE-inspired)."""

    card_id: str
    tag: CardTagKind
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "card_id", str(self.card_id or "").strip())
        object.__setattr__(self, "tag", CardTagKind(self.tag))
        object.__setattr__(self, "reason", str(self.reason or "").strip())

    def to_json(self) -> dict[str, str]:
        return {"card_id": self.card_id, "tag": self.tag.value, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class CardOperation:
    """One surgical delta operation emitted by the compiler (ADD/REFINE/SUPERSEDE/RETIRE)."""

    op: CardOperationKind
    target_id: str = ""
    card: MemoryCard | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "op", CardOperationKind(self.op))
        object.__setattr__(self, "target_id", str(self.target_id or "").strip())
        object.__setattr__(self, "reason", str(self.reason or "").strip())


@dataclass(frozen=True, slots=True)
class CompileOutput:
    """Full structured output of one compiler pass (delta ops + ACE per-card tags)."""

    operations: tuple[CardOperation, ...] = ()
    card_tags: tuple[CardTag, ...] = ()

    @property
    def cards(self) -> tuple[MemoryCard, ...]:
        return tuple(op.card for op in self.operations if op.card is not None)


@dataclass(frozen=True, slots=True)
class EpisodeTraceInput:
    """Host-neutral deployment-visible evidence passed into RSIMem v1 after an episode."""

    case_id: str
    prompt: str
    messages: tuple[Mapping[str, Any], ...] = ()
    tools: tuple[str, ...] = ()
    search_queries: tuple[str, ...] = ()
    canonical_events: tuple[str, ...] = ()
    outcome_status: str = "unknown"  # "passed" | "failed" | "unknown"
    reward: float | None = None
    db_match: bool | None = None
    criteria: Mapping[str, str] = field(default_factory=dict)
    injected_card_ids: tuple[str, ...] = ()
    num_errors: int = 0
    step_count: int = 0
    wall_seconds: float | None = None
    final_response: str = ""


@dataclass(frozen=True, slots=True)
class DiagnosisResult:
    """Output of LifecycleDiagnoser: MemSkill 3-way root cause + allowed target surfaces."""

    failure_mode: FailureMode
    target_kinds: tuple[MemoryCardKind, ...]
    rationale: str
    signals: tuple[str, ...] = ()
    suspect_injected_ids: tuple[str, ...] = ()
    #: MemSkill-inspired bucket: storage_failure | retrieval_failure | memory_quality_failure | reusable_success | no_signal
    root_cause_bucket: str = "storage_failure"
    #: MemP-inspired active card IDs recommended for in-place REFINE instead of blind ADD.
    refine_target_ids: tuple[str, ...] = ()
    #: MemSkill-inspired active card IDs already in store that matched the task but were not injected.
    missed_existing_card_ids: tuple[str, ...] = ()
    should_compile: bool = True

    def to_json(self) -> dict[str, Any]:
        return {
            "failure_mode": self.failure_mode.value,
            "root_cause_bucket": self.root_cause_bucket,
            "target_kinds": [k.value for k in self.target_kinds],
            "rationale": self.rationale,
            "signals": list(self.signals),
            "suspect_injected_ids": list(self.suspect_injected_ids),
            "refine_target_ids": list(self.refine_target_ids),
            "missed_existing_card_ids": list(self.missed_existing_card_ids),
            "should_compile": self.should_compile,
        }


@dataclass(frozen=True, slots=True)
class VerificationDecision:
    """Output of ReplayVerificationGate before any card commits to active storage."""

    accepted: bool
    reasons: tuple[str, ...]
    self_recall_score: float
    anchor_match_ratio: float

    def to_json(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "reasons": list(self.reasons),
            "self_recall_score": round(self.self_recall_score, 4),
            "anchor_match_ratio": round(self.anchor_match_ratio, 4),
        }


@dataclass(frozen=True, slots=True)
class ConsolidationDecision:
    """Output of CardStore consolidation."""

    action: ConsolidationAction
    committed_card: MemoryCard | None
    affected_ids: tuple[str, ...] = ()
    linked_ids: tuple[str, ...] = ()
    reason: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "action": self.action.value,
            "committed_card_id": self.committed_card.card_id if self.committed_card else None,
            "affected_ids": list(self.affected_ids),
            "linked_ids": list(self.linked_ids),
            "reason": self.reason,
        }


__all__ = [
    "CardOperation",
    "CardOperationKind",
    "CardStatus",
    "CardTag",
    "CardTagKind",
    "CompileOutput",
    "ConsolidationAction",
    "ConsolidationDecision",
    "DEFAULT_V1_CHANNELS",
    "DiagnosisResult",
    "EpisodeTraceInput",
    "FORBIDDEN_PURE_PROCESS_KEYS",
    "FailureMode",
    "MemoryCard",
    "MemoryCardKind",
    "RSIMEM_V1_SCHEMA",
    "RSIMemV1Config",
    "V1AblationConfig",
    "VerificationDecision",
    "assert_pure_process_payload",
    "parse_iso_utc",
    "utc_now_iso",
]
