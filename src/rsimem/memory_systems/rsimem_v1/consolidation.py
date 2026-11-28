"""M4a: Versioned Card Store, Consolidation (ADD/MERGE/REFINE/SUPERSEDE/RETIRE/SKIP),
A-MEM Neighbor Linking, ACE Per-Card Credit & MemQ F4 Credit Propagation.

Uses cross-platform atomic temp-file replacement (`os.replace`, zero `fcntl`), so it
works identically on Linux and Windows.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from .retrieval import Embedder, LocalHashEmbedder, cosine_similarity
from .schema import (
    CardOperation,
    CardOperationKind,
    CardStatus,
    CardTag,
    CardTagKind,
    ConsolidationAction,
    ConsolidationDecision,
    MemoryCard,
    RSIMemV1Config,
    utc_now_iso,
)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _append_jsonl(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(dict(payload), ensure_ascii=True, sort_keys=True) + "\n")


class CardStore:
    """Persistent, versioned store for RSIMem v1 typed memory cards and audit logs."""

    def __init__(self, state_dir: Path, *, embedder: Embedder | None = None) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.cards_path = self.state_dir / "v1_cards.jsonl"
        self.updates_path = self.state_dir / "v1_updates.jsonl"
        self.credits_path = self.state_dir / "v1_credits.jsonl"
        self.anchors_path = self.state_dir / "v1_passed_anchors.jsonl"
        self.embedder: Embedder = embedder or LocalHashEmbedder()

    def load_all(self) -> tuple[MemoryCard, ...]:
        if not self.cards_path.is_file():
            return ()
        cards: list[MemoryCard] = []
        for line in self.cards_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                cards.append(MemoryCard.from_json(json.loads(line)))
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                continue
        return tuple(cards)

    def load_active(self) -> tuple[MemoryCard, ...]:
        return tuple(c for c in self.load_all() if c.status is CardStatus.ACTIVE)

    def save_all(self, cards: Sequence[MemoryCard]) -> None:
        lines = [json.dumps(c.to_json(), ensure_ascii=True, sort_keys=True) for c in cards]
        _atomic_write_text(self.cards_path, ("\n".join(lines) + "\n") if lines else "")

    def _with_embedding(self, card: MemoryCard) -> MemoryCard:
        if card.embedding:
            return card
        vec = self.embedder.embed(f"{card.entity}\n{card.title}\n{card.trigger}\n{card.content}")
        return replace(card, embedding=vec)

    def _attach_amem_links(
        self,
        new_card: MemoryCard,
        all_cards: list[MemoryCard],
        *,
        config: RSIMemV1Config,
    ) -> tuple[MemoryCard, tuple[str, ...]]:
        """Build bidirectional A-MEM 1-hop links with related active cards (capped at 4)."""
        if not config.ablation.enable_link_expansion:
            return new_card, ()
        scored_neighbors: list[tuple[float, int]] = []
        for idx, existing in enumerate(all_cards):
            if existing.status is not CardStatus.ACTIVE or existing.card_id == new_card.card_id:
                continue
            if existing.is_expired():
                continue
            existing_vec = existing.embedding or self.embedder.embed(
                f"{existing.entity}\n{existing.title}\n{existing.trigger}\n{existing.content}"
            )
            sim = cosine_similarity(new_card.embedding, existing_vec)
            same_entity = bool(
                new_card.entity and existing.entity and new_card.entity.lower() == existing.entity.lower()
            )
            if (config.link_similarity <= sim < config.merge_similarity) or (same_entity and sim >= 0.25):
                scored_neighbors.append((sim + (0.15 if same_entity else 0.0), idx))
        if not scored_neighbors:
            return new_card, ()

        scored_neighbors.sort(key=lambda item: -item[0])
        linked_ids: list[str] = list(new_card.links)
        for _, idx in scored_neighbors[:3]:
            neighbor = all_cards[idx]
            if neighbor.card_id not in linked_ids and len(linked_ids) < 4:
                linked_ids.append(neighbor.card_id)
            updated_neighbor_links = tuple(dict.fromkeys([*neighbor.links, new_card.card_id]))[:4]
            if updated_neighbor_links != neighbor.links:
                all_cards[idx] = replace(neighbor, links=updated_neighbor_links)

        updated_card = replace(new_card, links=tuple(linked_ids))
        newly_linked = tuple(lid for lid in linked_ids if lid not in set(new_card.links))
        return updated_card, newly_linked

    def apply_operation(
        self,
        op: CardOperation,
        *,
        config: RSIMemV1Config,
    ) -> ConsolidationDecision:
        """Execute one surgical compiler operation (ADD / REFINE / SUPERSEDE / RETIRE)."""
        if op.op is CardOperationKind.RETIRE:
            all_cards = list(self.load_all())
            for idx, existing in enumerate(all_cards):
                if existing.status is CardStatus.ACTIVE and existing.card_id == op.target_id:
                    all_cards[idx] = replace(
                        existing, status=CardStatus.RETIRED, updated_at=utc_now_iso()
                    )
                    self.save_all(all_cards)
                    return ConsolidationDecision(
                        action=ConsolidationAction.RETIRE,
                        committed_card=None,
                        affected_ids=(existing.card_id,),
                        reason=op.reason or f"explicitly retired {existing.card_id}",
                    )
            return ConsolidationDecision(
                action=ConsolidationAction.SKIP_DUPLICATE,
                committed_card=None,
                reason=f"retire target {op.target_id!r} not found among active cards",
            )

        if op.card is None:
            return ConsolidationDecision(
                action=ConsolidationAction.SKIP_DUPLICATE,
                committed_card=None,
                reason="operation carried no card payload",
            )

        if op.op is CardOperationKind.REFINE and op.target_id and config.ablation.enable_consolidation:
            return self._refine_existing(op.target_id, op.card, config=config, reason=op.reason)

        return self.consolidate_and_commit(op.card, config=config)

    def _refine_existing(
        self,
        target_id: str,
        candidate: MemoryCard,
        *,
        config: RSIMemV1Config,
        reason: str = "",
    ) -> ConsolidationDecision:
        """MemP + ALTK-Evolve in-place procedural/trigger refinement preserving lineage."""
        all_cards = list(self.load_all())
        target_idx = -1
        for idx, existing in enumerate(all_cards):
            if existing.status is CardStatus.ACTIVE and existing.card_id == target_id:
                target_idx = idx
                break
        if target_idx < 0:
            return self.consolidate_and_commit(candidate, config=config)

        existing = all_cards[target_idx]
        now = utc_now_iso()
        lineage = tuple(
            dict.fromkeys([*existing.revision_history, f"v{existing.version}:{existing.card_id}"])
        )
        refined = MemoryCard(
            kind=existing.kind,
            title=candidate.title or existing.title,
            entity=candidate.entity or existing.entity,
            trigger=candidate.trigger or existing.trigger,
            negative_trigger=candidate.negative_trigger or existing.negative_trigger,
            binding=candidate.binding or existing.binding,
            expires_at=candidate.expires_at or existing.expires_at,
            content=candidate.content or existing.content,
            rationale=candidate.rationale or existing.rationale,
            predicted_effect=candidate.predicted_effect or existing.predicted_effect,
            source_case=candidate.source_case,
            scope=candidate.scope or existing.scope,
            prechecks=tuple(dict.fromkeys([*candidate.prechecks, *existing.prechecks]))[:4],
            steps=tuple(dict.fromkeys([*candidate.steps, *existing.steps]))[:6],
            invariants=tuple(dict.fromkeys([*candidate.invariants, *existing.invariants]))[:4],
            verification_checks=tuple(
                dict.fromkeys([*candidate.verification_checks, *existing.verification_checks])
            )[:4],
            search_queries=tuple(
                dict.fromkeys([*candidate.search_queries, *existing.search_queries])
            )[:5],
            tools=tuple(dict.fromkeys([*existing.tools, *candidate.tools]))[:6],
            supersedes=(existing.card_id,),
            links=existing.links,
            derived_from=tuple(dict.fromkeys([*existing.derived_from, *candidate.derived_from])),
            revision_history=lineage,
            confidence=max(existing.confidence, candidate.confidence),
            version=existing.version + 1,
            helpful_count=existing.helpful_count,
            harmful_count=existing.harmful_count,
            neutral_count=existing.neutral_count,
            propagated_credit=existing.propagated_credit,
            injection_count=existing.injection_count,
            utilization_count=existing.utilization_count,
        )
        refined = self._with_embedding(refined)
        all_cards[target_idx] = replace(existing, status=CardStatus.SUPERSEDED, updated_at=now)
        refined, linked_ids = self._attach_amem_links(refined, all_cards, config=config)
        all_cards.append(refined)
        self.save_all(all_cards)
        return ConsolidationDecision(
            action=ConsolidationAction.REFINE,
            committed_card=refined,
            affected_ids=(existing.card_id,),
            linked_ids=linked_ids,
            reason=reason or f"refined {existing.card_id} -> v{refined.version}",
        )

    def consolidate_and_commit(
        self,
        candidate: MemoryCard,
        *,
        config: RSIMemV1Config,
    ) -> ConsolidationDecision:
        """Consolidate candidate against active cards (ADD / MERGE / SUPERSEDE / SKIP_DUPLICATE)."""
        candidate = self._with_embedding(candidate)
        all_cards = list(self.load_all())

        if not config.ablation.enable_consolidation:
            all_cards.append(candidate)
            self.save_all(all_cards)
            return ConsolidationDecision(
                action=ConsolidationAction.ADD,
                committed_card=candidate,
                reason="consolidation disabled (v0 append-only ablation)",
            )

        # 1. Explicit supersession requested by compiler
        superseded_ids: list[str] = []
        if candidate.supersedes:
            targets = set(candidate.supersedes)
            lineage: list[str] = list(candidate.revision_history)
            for idx, existing in enumerate(all_cards):
                if existing.status is CardStatus.ACTIVE and existing.card_id in targets:
                    all_cards[idx] = replace(
                        existing, status=CardStatus.SUPERSEDED, updated_at=utc_now_iso()
                    )
                    superseded_ids.append(existing.card_id)
                    lineage.append(f"v{existing.version}:{existing.card_id}")
            if superseded_ids:
                candidate = replace(candidate, revision_history=tuple(dict.fromkeys(lineage)))
                candidate, linked_ids = self._attach_amem_links(candidate, all_cards, config=config)
                all_cards.append(candidate)
                self.save_all(all_cards)
                return ConsolidationDecision(
                    action=ConsolidationAction.SUPERSEDE,
                    committed_card=candidate,
                    affected_ids=tuple(superseded_ids),
                    linked_ids=linked_ids,
                    reason=f"superseded {len(superseded_ids)} outdated card(s)",
                )

        # 2. Similarity scan against active cards of the same kind
        best_idx = -1
        best_sim = 0.0
        for idx, existing in enumerate(all_cards):
            if existing.status is not CardStatus.ACTIVE or existing.kind is not candidate.kind:
                continue
            existing_vec = existing.embedding or self.embedder.embed(
                f"{existing.entity}\n{existing.title}\n{existing.trigger}\n{existing.content}"
            )
            sim = cosine_similarity(candidate.embedding, existing_vec)
            if sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx >= 0 and best_sim >= config.duplicate_similarity:
            existing = all_cards[best_idx]
            return ConsolidationDecision(
                action=ConsolidationAction.SKIP_DUPLICATE,
                committed_card=None,
                affected_ids=(existing.card_id,),
                reason=f"near-duplicate of {existing.card_id} (sim={best_sim:.3f})",
            )

        if best_idx >= 0 and best_sim >= config.merge_similarity:
            existing = all_cards[best_idx]
            lineage = tuple(
                dict.fromkeys([*existing.revision_history, f"v{existing.version}:{existing.card_id}"])
            )
            merged = MemoryCard(
                kind=candidate.kind,
                title=candidate.title,
                entity=candidate.entity or existing.entity,
                trigger=existing.trigger if len(existing.trigger) >= len(candidate.trigger) else candidate.trigger,
                negative_trigger=candidate.negative_trigger or existing.negative_trigger,
                binding=candidate.binding or existing.binding,
                expires_at=candidate.expires_at or existing.expires_at,
                content=candidate.content or existing.content,
                rationale=candidate.rationale or existing.rationale,
                predicted_effect=candidate.predicted_effect or existing.predicted_effect,
                source_case=candidate.source_case,
                scope=candidate.scope,
                prechecks=tuple(dict.fromkeys([*existing.prechecks, *candidate.prechecks]))[:4],
                steps=tuple(dict.fromkeys([*candidate.steps, *existing.steps]))[:6],
                invariants=tuple(dict.fromkeys([*existing.invariants, *candidate.invariants]))[:4],
                verification_checks=tuple(
                    dict.fromkeys([*existing.verification_checks, *candidate.verification_checks])
                )[:4],
                search_queries=tuple(
                    dict.fromkeys([*candidate.search_queries, *existing.search_queries])
                )[:5],
                tools=tuple(dict.fromkeys([*existing.tools, *candidate.tools]))[:6],
                supersedes=(existing.card_id,),
                links=existing.links,
                derived_from=tuple(dict.fromkeys([*existing.derived_from, *candidate.derived_from])),
                revision_history=lineage,
                confidence=max(existing.confidence, candidate.confidence),
                version=existing.version + 1,
                helpful_count=existing.helpful_count,
                harmful_count=existing.harmful_count,
                neutral_count=existing.neutral_count,
                propagated_credit=existing.propagated_credit,
                injection_count=existing.injection_count,
                utilization_count=existing.utilization_count,
            )
            merged = self._with_embedding(merged)
            all_cards[best_idx] = replace(
                existing, status=CardStatus.SUPERSEDED, updated_at=utc_now_iso()
            )
            merged, linked_ids = self._attach_amem_links(merged, all_cards, config=config)
            all_cards.append(merged)
            self.save_all(all_cards)
            return ConsolidationDecision(
                action=ConsolidationAction.MERGE,
                committed_card=merged,
                affected_ids=(existing.card_id,),
                linked_ids=linked_ids,
                reason=f"merged into {existing.card_id} (sim={best_sim:.3f})",
            )

        candidate, linked_ids = self._attach_amem_links(candidate, all_cards, config=config)
        all_cards.append(candidate)
        self.save_all(all_cards)
        return ConsolidationDecision(
            action=ConsolidationAction.ADD,
            committed_card=candidate,
            linked_ids=linked_ids,
            reason="added as distinct active card",
        )

    def record_credit_and_retire(
        self,
        *,
        case_id: str,
        injected_ids: Sequence[str],
        outcome_status: str,
        config: RSIMemV1Config,
        card_tags: Sequence[CardTag] = (),
        utilized_ids: Sequence[str] = (),
    ) -> tuple[str, ...]:
        """Update per-card ACE credit, propagate MemQ F4 parent credit, and auto-retire."""
        if not injected_ids:
            return ()
        id_set = set(injected_ids)
        utilized_set = set(utilized_ids)
        tag_by_id: dict[str, CardTag] = (
            {t.card_id: t for t in card_tags}
            if config.ablation.enable_card_tags
            else {}
        )
        all_cards = list(self.load_all())
        retired: list[str] = []
        parent_deltas: dict[str, float] = {}
        changed = False
        now = utc_now_iso()
        gamma = float(config.credit_decay_gamma)

        for idx, card in enumerate(all_cards):
            if card.card_id not in id_set:
                continue
            changed = True
            tag = tag_by_id.get(card.card_id)
            if tag is not None:
                delta_helpful = 1 if tag.tag is CardTagKind.HELPFUL else 0
                delta_harmful = 1 if tag.tag is CardTagKind.HARMFUL else 0
                delta_neutral = 1 if tag.tag is CardTagKind.NEUTRAL else 0
            else:
                delta_helpful = 1 if outcome_status == "passed" else 0
                delta_harmful = 1 if outcome_status == "failed" else 0
                delta_neutral = 1 if outcome_status not in {"passed", "failed"} else 0

            helpful = card.helpful_count + delta_helpful
            harmful = card.harmful_count + delta_harmful
            neutral = card.neutral_count + delta_neutral

            # MemQ F4 provenance credit propagation along `derived_from` edges
            if gamma > 0.0 and card.derived_from and (delta_helpful or delta_harmful):
                step_delta = gamma * (delta_helpful - delta_harmful)
                for parent_id in card.derived_from:
                    parent_deltas[parent_id] = parent_deltas.get(parent_id, 0.0) + step_delta

            status = card.status
            total_scored = helpful + harmful
            if config.ablation.enable_credit_retirement and status is CardStatus.ACTIVE:
                if (
                    (harmful >= config.retire_harmful_threshold and helpful == 0)
                    or (total_scored >= 4 and (helpful / total_scored) < 0.35)
                ):
                    status = CardStatus.RETIRED
                    retired.append(card.card_id)

            all_cards[idx] = replace(
                card,
                helpful_count=helpful,
                harmful_count=harmful,
                neutral_count=neutral,
                injection_count=card.injection_count + 1,
                utilization_count=card.utilization_count + (1 if card.card_id in utilized_set else 0),
                status=status,
                updated_at=now,
            )

        # Apply decayed F4 credit deltas to provenance parent cards
        if parent_deltas:
            for idx, card in enumerate(all_cards):
                delta = parent_deltas.get(card.card_id)
                if delta is None:
                    continue
                changed = True
                all_cards[idx] = replace(
                    card,
                    propagated_credit=round(card.propagated_credit + delta, 4),
                    updated_at=now,
                )

        if changed:
            self.save_all(all_cards)
        _append_jsonl(
            self.credits_path,
            {
                "case_id": case_id,
                "injected_ids": list(injected_ids),
                "utilized_ids": list(utilized_ids),
                "card_tags": [t.to_json() for t in tag_by_id.values()],
                "parent_credit_deltas": parent_deltas,
                "outcome_status": outcome_status,
                "retired_ids": retired,
                "at": now,
            },
        )
        return tuple(retired)

    def append_update_log(self, entry: Mapping[str, Any]) -> None:
        _append_jsonl(self.updates_path, entry)

    def load_update_history(self) -> tuple[dict[str, Any], ...]:
        if not self.updates_path.is_file():
            return ()
        rows: list[dict[str, Any]] = []
        for line in self.updates_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return tuple(rows)

    def load_failure_ledger_by_mode(
        self,
        failure_mode: str,
        *,
        limit: int = 5,
    ) -> tuple[dict[str, Any], ...]:
        """SIM-inspired grouped failure ledger for one recurring `failure_mode`.

        Includes rejected candidates, retired cards, and past outcomes with their
        `rationale` and `predicted_effect` so the compiler avoids repeating failed ideas.
        """
        matched: list[dict[str, Any]] = []
        for row in self.load_update_history():
            diag = row.get("diagnosis") or {}
            if str(diag.get("failure_mode") or "") != failure_mode:
                continue
            compact_decisions = []
            for d in (row.get("decisions") or ())[:3]:
                if not isinstance(d, Mapping):
                    continue
                ver = d.get("verification") or {}
                cons = d.get("consolidation") or {}
                compact_decisions.append({
                    "op": d.get("op") or "add",
                    "title": d.get("candidate_title"),
                    "rationale": d.get("rationale") or "",
                    "predicted_effect": d.get("predicted_effect") or "",
                    "accepted": ver.get("accepted"),
                    "verify_reasons": ver.get("reasons") or [],
                    "action": cons.get("action") if isinstance(cons, Mapping) else None,
                })
            matched.append({
                "case_id": row.get("case_id"),
                "outcome_status": row.get("outcome_status"),
                "rejected_by_gate": row.get("rejected_by_gate", 0),
                "retired_ids": row.get("retired_ids") or [],
                "decisions": compact_decisions,
            })
        return tuple(matched[-limit:])

    def append_passed_anchor(self, *, case_id: str, prompt: str, tools: Sequence[str]) -> None:
        """Record content-minimal trigger signature of passing episodes for non-regression checks."""
        _append_jsonl(
            self.anchors_path,
            {
                "case_id": case_id,
                "trigger_sample": (prompt or "")[:400],
                "tools": list(tools[:6]),
                "at": utc_now_iso(),
            },
        )

    def load_passed_anchors(self) -> tuple[dict[str, Any], ...]:
        if not self.anchors_path.is_file():
            return ()
        rows: list[dict[str, Any]] = []
        for line in self.anchors_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return tuple(rows)


__all__ = ["CardStore"]
