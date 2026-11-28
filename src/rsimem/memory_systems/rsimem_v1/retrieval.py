"""M3: Trigger-Gated Hybrid Retriever, Link Expansion & Optional Zero-Embedding LLM Router.

Combines v1's core hybrid retriever with verified SOTA retrieval upgrades:
- Automatic TTL expiry filtering (`expires_at <= now`, Hermes+)
- Negative-trigger suppression (`negative_trigger`, ReasoningBank)
- Canonical entity scope boost & binding rule priority (Hermes+, SimpleMem)
- Budget-capped 1-hop A-MEM neighbor link expansion (`links`, A-MEM)
- Optional zero-embedding LLM catalog selector/reranker using the same base model
  (`enable_llm_rerank=True`) for semantic far-transfer without an external embedding API.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Mapping, Protocol, Sequence

from .schema import CardStatus, MemoryCard, MemoryCardKind, RSIMemV1Config

_WORD_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+", re.IGNORECASE)
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by",
    "can", "could", "did", "do", "does", "for", "from", "get", "got", "had",
    "has", "have", "he", "her", "here", "him", "his", "how", "i", "if", "in",
    "into", "is", "it", "its", "just", "like", "me", "might", "my", "need",
    "no", "not", "now", "of", "on", "one", "or", "our", "out", "please", "she",
    "should", "so", "some", "something", "that", "the", "their", "them", "then",
    "there", "these", "they", "this", "those", "to", "too", "up", "us", "very",
    "want", "was", "we", "were", "what", "when", "where", "which", "while",
    "who", "why", "will", "with", "would", "you", "your",
})


def tokenize(text: str) -> tuple[str, ...]:
    """Extract normalized word tokens (English words + CJK bigrams)."""
    tokens: list[str] = []
    for raw in _WORD_RE.findall((text or "").lower()):
        if "\u4e00" <= raw[0] <= "\u9fff":
            if len(raw) == 1:
                tokens.append(raw)
            else:
                tokens.extend(raw[i : i + 2] for i in range(len(raw) - 1))
        else:
            if len(raw) > 2 and raw not in _STOPWORDS:
                tokens.append(raw)
    return tuple(tokens)


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


class Embedder(Protocol):  # pragma: no cover - structural protocol
    def embed(self, text: str) -> tuple[float, ...]: ...


class CatalogReranker(Protocol):  # pragma: no cover - structural protocol
    def select(
        self,
        *,
        query: str,
        candidates: Sequence[MemoryCard],
        max_select: int,
    ) -> tuple[str, ...]: ...


class LocalHashEmbedder:
    """Zero-dependency deterministic dense vector over word tokens + char 3-grams.

    Produces L2-normalized 256-dim vectors so semantic similarity works offline and on
    any provider without extra packages, while still capturing morphological variants
    (e.g., `refund`/`refunds`/`refunded`, `pipeline`/`pipelines`, CJK bigrams).
    """

    def __init__(self, dim: int = 256) -> None:
        self.dim = int(dim)

    def embed(self, text: str) -> tuple[float, ...]:
        vec = [0.0] * self.dim
        tokens = tokenize(text)
        if not tokens:
            return tuple(vec)
        features: list[tuple[str, float]] = []
        for tok in tokens:
            features.append((f"w:{tok}", 2.0))
            if len(tok) >= 4 and tok.isascii():
                padded = f"^{tok}$"
                for i in range(len(padded) - 2):
                    features.append((f"g:{padded[i : i + 3]}", 0.5))
        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * weight
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return tuple(vec)


class HttpEmbeddingClient:
    """Optional OpenAI-compatible `/embeddings` client with automatic local fallback."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 30.0,
        fallback: Embedder | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = float(timeout)
        self.fallback = fallback or LocalHashEmbedder()
        self._cache: dict[str, tuple[float, ...]] = {}

    def embed(self, text: str) -> tuple[float, ...]:
        key = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
        if key in self._cache:
            return self._cache[key]
        try:
            body = json.dumps({"model": self.model, "input": (text or "")[:4000]}).encode("utf-8")
            req = urllib.request.Request(
                f"{self.base_url}/embeddings",
                data=body,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            vec = tuple(float(x) for x in data["data"][0]["embedding"])
            self._cache[key] = vec
            return vec
        except Exception:
            vec = self.fallback.embed(text)
            self._cache[key] = vec
            return vec


_CATALOG_ROUTER_SYSTEM_PROMPT = """You are the RSIMem v1 Memory Catalog Router.
Given a user task query and a numbered catalog of memory cards, select AT MOST {max_select}
card_ids that are directly applicable to the current task.

RULES:
1. Only select cards whose `When:` condition genuinely applies to the query.
2. NEVER select a card whose `Avoid:` condition matches the query.
3. Returning {{"selected_ids": []}} is preferred over selecting loosely related noise.
4. Only return exact `card_id` values present in the catalog.
Respond with JSON ONLY: {{"selected_ids": ["card_id_1", ...]}}"""


@dataclass
class HttpCatalogReranker:
    """Zero-embedding LLM catalog selector using the same OpenAI-compatible chat model.

    Enables semantic far-transfer (synonyms, cross-lingual intent matching) without
    requiring any external embedding API or vector database. Fails closed on fabricated IDs.
    """

    base_url: str
    api_key: str
    model: str
    timeout: float = 30.0
    max_tokens: int = 256
    reasoning_effort: str | None = "none"
    request_executor: Callable[[dict[str, Any]], Mapping[str, Any]] | None = None
    usage: list[dict[str, Any]] = field(default_factory=list)

    def select(
        self,
        *,
        query: str,
        candidates: Sequence[MemoryCard],
        max_select: int,
    ) -> tuple[str, ...]:
        if not candidates or max_select <= 0:
            return ()
        valid_ids = {c.card_id for c in candidates}
        catalog_lines = [c.render_catalog_line() for c in candidates]
        user_msg = (
            f"Query:\n{(query or '')[:1200]}\n\n"
            f"Memory Catalog ({len(candidates)} cards):\n"
            + "\n".join(catalog_lines)
        )
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.0,
            "max_tokens": self.max_tokens,
            "messages": [
                {
                    "role": "system",
                    "content": _CATALOG_ROUTER_SYSTEM_PROMPT.format(max_select=max_select),
                },
                {"role": "user", "content": user_msg},
            ],
        }
        if self.reasoning_effort is not None:
            payload["reasoning_effort"] = self.reasoning_effort

        if self.request_executor is not None:
            reply = self.request_executor(payload)
        else:
            def _post(body_dict: dict[str, Any]) -> Mapping[str, Any]:
                body = json.dumps(body_dict).encode("utf-8")
                req = urllib.request.Request(
                    f"{self.base_url.rstrip('/')}/chat/completions",
                    data=body,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            try:
                reply = _post(payload)
            except urllib.error.HTTPError as exc:
                if exc.code in {400, 422} and "reasoning_effort" in payload:
                    fallback_payload = dict(payload)
                    fallback_payload.pop("reasoning_effort", None)
                    reply = _post(fallback_payload)
                else:
                    raise

        if isinstance(reply.get("usage"), Mapping):
            self.usage.append(dict(reply["usage"]))
        choices = reply.get("choices") or []
        if not choices:
            return ()
        content = str((choices[0].get("message") or {}).get("content") or "").strip()
        if not content:
            return ()

        # Extract first JSON object
        start = content.find("{")
        if start < 0:
            return ()
        try:
            obj, _ = json.JSONDecoder().raw_decode(content, start)
        except json.JSONDecodeError:
            return ()
        if not isinstance(obj, Mapping):
            return ()
        raw_ids = obj.get("selected_ids")
        if not isinstance(raw_ids, list):
            return ()
        # Fail closed: keep only IDs strictly present in the candidate catalog
        selected: list[str] = []
        for item in raw_ids:
            cid = str(item or "").strip()
            if cid in valid_ids and cid not in selected:
                selected.append(cid)
            if len(selected) >= max_select:
                break
        return tuple(selected)

    @property
    def total_tokens(self) -> int:
        return sum(
            int(u.get("total_tokens", 0))
            for u in self.usage
            if isinstance(u.get("total_tokens"), int)
        )


@dataclass(frozen=True, slots=True)
class ScoredCard:
    card: MemoryCard
    score: float
    semantic_score: float
    lexical_score: float
    tool_score: float
    utility_prior: float
    negative_penalty: float = 0.0
    entity_match: bool = False
    via_link: bool = False
    llm_selected: bool = False


class HybridRetriever:
    """Trigger-gated, diversity-aware hybrid retriever across all RSIMem v1 surfaces."""

    def __init__(
        self,
        embedder: Embedder | None = None,
        reranker: CatalogReranker | None = None,
    ) -> None:
        self.embedder: Embedder = embedder or LocalHashEmbedder()
        self.reranker: CatalogReranker | None = reranker

    def card_vector(self, card: MemoryCard) -> tuple[float, ...]:
        if card.embedding:
            return card.embedding
        return self.embedder.embed(f"{card.title}\n{card.trigger}\n{card.content}")

    def negative_match_score(self, *, query: str, card: MemoryCard) -> float:
        """Measure how strongly `query` falls inside `card.negative_trigger` (0..1)."""
        if not card.negative_trigger:
            return 0.0
        q_tokens = set(tokenize(query))
        neg_tokens = set(tokenize(card.negative_trigger))
        if not q_tokens or not neg_tokens:
            return 0.0
        lex = len(q_tokens & neg_tokens) / max(1, min(len(q_tokens), len(neg_tokens)))
        sem = cosine_similarity(
            self.embedder.embed(query),
            self.embedder.embed(card.negative_trigger),
        )
        return max(0.0, min(1.0, 0.55 * lex + 0.45 * sem))

    def score_cards(
        self,
        *,
        query: str,
        cards: Sequence[MemoryCard],
        tools: Sequence[str] = (),
        enable_neg_trigger: bool = True,
        now: datetime | None = None,
    ) -> tuple[ScoredCard, ...]:
        # Hermes+ TTL filter: expired temporary exceptions remain on disk for audit
        # but are never surfaced into active retrieval.
        active = [
            card for card in cards
            if card.status is CardStatus.ACTIVE and not card.is_expired(now=now)
        ]
        if not active:
            return ()

        q_lower = (query or "").lower()
        q_tokens = tokenize(query)
        q_set = set(q_tokens)
        q_vec = self.embedder.embed(query)
        tool_set = {str(t).strip().lower() for t in tools if str(t).strip()}

        # Compute corpus IDF across active cards for clean BM25-style lexical weighting.
        doc_tokens: list[tuple[str, ...]] = [tokenize(c.searchable_text()) for c in active]
        n_docs = len(active)
        df: dict[str, int] = {}
        for toks in doc_tokens:
            for t in set(toks):
                df[t] = df.get(t, 0) + 1
        avg_dl = sum(len(t) for t in doc_tokens) / max(1, n_docs)

        scored: list[ScoredCard] = []
        for card, d_toks in zip(active, doc_tokens):
            # 1. Semantic cosine (weighted toward trigger match + full card match)
            c_vec = self.card_vector(card)
            trig_vec = self.embedder.embed(f"{card.entity} {card.title} {card.trigger}")
            sem_full = cosine_similarity(q_vec, c_vec)
            sem_trig = cosine_similarity(q_vec, trig_vec)
            semantic = max(sem_trig, 0.7 * sem_trig + 0.3 * sem_full)

            # 2. Normalized BM25 lexical overlap
            lexical = 0.0
            if q_set and d_toks:
                tf_map: dict[str, int] = {}
                for t in d_toks:
                    tf_map[t] = tf_map.get(t, 0) + 1
                dl = len(d_toks)
                k1, b = 1.2, 0.75
                raw_bm25 = 0.0
                max_possible = 0.0
                for term in q_set:
                    idf = math.log(1.0 + (n_docs - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
                    max_possible += idf
                    tf = tf_map.get(term, 0)
                    if tf > 0:
                        raw_bm25 += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / max(1.0, avg_dl)))
                lexical = min(1.0, raw_bm25 / max(1e-6, max_possible))

            # 3. Tool signature overlap
            card_tools = {t.lower() for t in card.tools}
            tool_score = 0.0
            if tool_set and card_tools:
                tool_score = len(tool_set & card_tools) / len(card_tools)

            # 4. Canonical entity match & binding rule boost (Hermes+)
            entity_match = False
            entity_boost = 0.0
            if card.entity:
                ent_lower = card.entity.lower()
                ent_toks = set(tokenize(ent_lower))
                if ent_lower in q_lower or (ent_toks and ent_toks.issubset(q_set)):
                    entity_match = True
                    entity_boost = 0.14

            base_rel = 0.52 * semantic + 0.38 * lexical + 0.10 * tool_score + entity_boost
            if card.binding and base_rel >= 0.18:
                base_rel += 0.05

            # 5. Negative-trigger boundary suppression (ReasoningBank)
            neg_pen = 0.0
            if enable_neg_trigger and card.negative_trigger:
                neg_match = self.negative_match_score(query=query, card=card)
                if neg_match >= 0.35:
                    neg_pen = min(0.80, 0.85 * neg_match)
                    base_rel *= (1.0 - neg_pen)

            # 6. Empirical Beta utility prior (neutral=0.5 -> 0.95x; proven -> up to 1.25x)
            util_mult = 0.65 + 0.60 * card.utility_prior
            final = max(0.0, min(1.0, base_rel * util_mult))
            scored.append(
                ScoredCard(
                    card=card,
                    score=final,
                    semantic_score=semantic,
                    lexical_score=lexical,
                    tool_score=tool_score,
                    utility_prior=card.utility_prior,
                    negative_penalty=neg_pen,
                    entity_match=entity_match,
                )
            )

        scored.sort(key=lambda s: (-s.score, -int(s.card.binding), -s.card.utility_prior, s.card.card_id))
        return tuple(scored)

    def retrieve(
        self,
        *,
        query: str,
        cards: Sequence[MemoryCard],
        config: RSIMemV1Config,
        tools: Sequence[str] = (),
        now: datetime | None = None,
    ) -> tuple[ScoredCard, ...]:
        """Select gated, diverse, link-expanded, budget-respecting cards for injection."""
        ranked = self.score_cards(
            query=query,
            cards=cards,
            tools=tools,
            enable_neg_trigger=config.ablation.enable_neg_trigger,
            now=now,
        )
        if not ranked:
            return ()

        gating = config.ablation.enable_gating
        ranked_by_id = {item.card.card_id: item for item in ranked}

        # Optional zero-embedding LLM catalog selector (far-transfer mode)
        if config.ablation.enable_llm_rerank and self.reranker is not None:
            pool = (
                tuple(item.card for item in ranked)
                if len(ranked) <= config.max_catalog_direct_rerank
                else tuple(item.card for item in ranked[: config.rerank_top_n])
            )
            try:
                picked_ids = self.reranker.select(
                    query=query,
                    candidates=pool,
                    max_select=config.max_inject_cards,
                )
            except Exception:
                picked_ids = None
            if picked_ids is not None:
                llm_selected: list[ScoredCard] = []
                per_kind_llm: dict[MemoryCardKind, int] = {}
                used_chars_llm = 0
                for cid in picked_ids:
                    base_item = ranked_by_id.get(cid)
                    if base_item is None:
                        continue
                    if gating and per_kind_llm.get(base_item.card.kind, 0) >= config.max_cards_per_kind:
                        continue
                    rendered_len = len(base_item.card.render_compact())
                    if gating and llm_selected and (used_chars_llm + rendered_len) > config.max_inject_chars:
                        continue
                    boosted = ScoredCard(
                        card=base_item.card,
                        score=max(base_item.score, config.min_inject_score + 0.15),
                        semantic_score=base_item.semantic_score,
                        lexical_score=base_item.lexical_score,
                        tool_score=base_item.tool_score,
                        utility_prior=base_item.utility_prior,
                        negative_penalty=base_item.negative_penalty,
                        entity_match=base_item.entity_match,
                        llm_selected=True,
                    )
                    llm_selected.append(boosted)
                    per_kind_llm[base_item.card.kind] = per_kind_llm.get(base_item.card.kind, 0) + 1
                    used_chars_llm += rendered_len
                return tuple(llm_selected)

        selected: list[ScoredCard] = []
        selected_ids: set[str] = set()
        selected_vecs: list[tuple[float, ...]] = []
        per_kind: dict[MemoryCardKind, int] = {}
        used_chars = 0

        for item in ranked:
            if len(selected) >= config.max_inject_cards:
                break
            if gating and item.score < config.min_inject_score:
                continue
            if gating and per_kind.get(item.card.kind, 0) >= config.max_cards_per_kind:
                continue

            # MMR-style diversity guard against paraphrase flooding
            vec = self.card_vector(item.card)
            if gating and any(cosine_similarity(vec, prev) >= 0.80 for prev in selected_vecs):
                continue

            rendered_len = len(item.card.render_compact())
            if gating and selected and (used_chars + rendered_len) > config.max_inject_chars:
                continue

            selected.append(item)
            selected_ids.add(item.card.card_id)
            selected_vecs.append(vec)
            per_kind[item.card.kind] = per_kind.get(item.card.kind, 0) + 1
            used_chars += rendered_len

        # A-MEM-inspired 1-hop link expansion (strictly budget-, quota-, and diversity-capped)
        if (
            config.ablation.enable_link_expansion
            and selected
            and len(selected) < config.max_inject_cards
        ):
            anchor_bar = config.min_inject_score + 0.06
            neighbor_floor = max(0.12, config.min_inject_score * 0.55) if gating else 0.0
            for anchor in list(selected):
                if len(selected) >= config.max_inject_cards:
                    break
                if gating and anchor.score < anchor_bar:
                    continue
                for neighbor_id in anchor.card.links:
                    if len(selected) >= config.max_inject_cards:
                        break
                    if neighbor_id in selected_ids:
                        continue
                    neighbor = ranked_by_id.get(neighbor_id)
                    if neighbor is None or neighbor.negative_penalty >= 0.30:
                        continue
                    if gating and neighbor.score < neighbor_floor:
                        continue
                    if gating and per_kind.get(neighbor.card.kind, 0) >= config.max_cards_per_kind:
                        continue
                    vec = self.card_vector(neighbor.card)
                    if gating and any(cosine_similarity(vec, prev) >= 0.80 for prev in selected_vecs):
                        continue
                    rendered_len = len(neighbor.card.render_compact())
                    if gating and (used_chars + rendered_len) > config.max_inject_chars:
                        continue
                    selected.append(
                        ScoredCard(
                            card=neighbor.card,
                            score=neighbor.score,
                            semantic_score=neighbor.semantic_score,
                            lexical_score=neighbor.lexical_score,
                            tool_score=neighbor.tool_score,
                            utility_prior=neighbor.utility_prior,
                            negative_penalty=neighbor.negative_penalty,
                            entity_match=neighbor.entity_match,
                            via_link=True,
                        )
                    )
                    selected_ids.add(neighbor_id)
                    selected_vecs.append(vec)
                    per_kind[neighbor.card.kind] = per_kind.get(neighbor.card.kind, 0) + 1
                    used_chars += rendered_len

        return tuple(selected)

    def extract_retrieval_hints(
        self,
        *,
        scored: Sequence[ScoredCard],
        config: RSIMemV1Config,
        max_queries: int = 2,
    ) -> tuple[str, ...]:
        """Extract high-confidence search prefetch queries only (never random hints)."""
        if not config.ablation.enable_tool_prefetch:
            return ()
        threshold = config.min_prefetch_score if config.ablation.enable_gating else 0.0
        queries: list[str] = []
        for item in scored:
            if item.score < threshold:
                continue
            if item.card.kind not in {MemoryCardKind.RETRIEVAL_ROUTE, MemoryCardKind.EPISODIC_CUE}:
                continue
            for q in item.card.search_queries:
                cleaned = q.strip()
                if cleaned and cleaned not in queries:
                    queries.append(cleaned)
                if len(queries) >= max_queries:
                    return tuple(queries)
        return tuple(queries)


__all__ = [
    "CatalogReranker",
    "Embedder",
    "HttpCatalogReranker",
    "HttpEmbeddingClient",
    "HybridRetriever",
    "LocalHashEmbedder",
    "ScoredCard",
    "cosine_similarity",
    "tokenize",
]
