"""M2: Typed Structured Memory Compiler with ACE Tagging, Surgical Ops & SIM History.

Synthesizes verified SOTA compiler mechanisms inside ONE compact LLM call per episode:
- Dual-mode extraction guidance (ReasoningBank: SUCCESSFUL vs FAILED trajectories)
- Strict quality exclusions & anti-hallucination threshold (ALTK-Evolve: empty list
  preferred over generic prose; assistant self-claims are NOT evidence)
- Forced disambiguation of pronouns, entities, and ISO expiry timestamps (SimpleMem, Hermes+)
- Explicit negative triggers ("when NOT to apply", ReasoningBank)
- Per-injected-card helpful/harmful/neutral attribution (`card_tags`, ACE)
- Surgical delta operations (`add` | `refine` | `supersede` | `retire`, MemP + ACE fix)
- Grouped prior-attempt ledger showing rationale + predicted_effect + rejection reason (SIM)
- Fail-closed validation stripping fabricated card IDs (ALTK-Evolve)
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Protocol, Sequence

from .schema import (
    CardOperation,
    CardOperationKind,
    CardTag,
    CardTagKind,
    CompileOutput,
    DiagnosisResult,
    EpisodeTraceInput,
    FailureMode,
    MemoryCard,
    MemoryCardKind,
    RSIMemV1Config,
)


class CardCompileError(RuntimeError):
    """Compiler LLM returned unreadable or malformed output (fail-loud, never silent empty)."""


class CardCompiler(Protocol):  # pragma: no cover - structural protocol
    def compile(
        self,
        *,
        trace: EpisodeTraceInput,
        diagnosis: DiagnosisResult,
        related_cards: Sequence[MemoryCard],
        update_history: Sequence[Mapping[str, Any]],
        config: RSIMemV1Config,
    ) -> tuple[MemoryCard, ...]: ...


_STRUCTURED_SYSTEM_PROMPT = """You are the RSIMem v1 Memory Compiler.
Your job is to inspect ONE completed agent episode and output:
1. `card_tags`: for EACH card in `injected_cards` (if any), tag whether it was
   `"helpful"`, `"harmful"`, or `"neutral"` in this specific episode.
2. `operations`: at most {limit} surgical memory operations (`add`, `refine`,
   `supersede`, `retire`) distilling reusable, delexicalized knowledge for FUTURE,
   DIFFERENT tasks.

MODE GUIDANCE:
{mode_guidance}

CRITICAL RULES:
1. Only emit card kinds allowed in `allowed_kinds`: {allowed_kinds}.
2. FORCE DISAMBIGUATION: never leave vague pronouns (he/she/it/they/this) or relative
   times (today/yesterday) unresolved. Name the canonical `entity` / domain scope, and
   for temporary exceptions/waivers set `scope: "temporary"` and an ISO-8601 `expires_at`.
3. NEVER hardcode one-off instance IDs (order IDs, flight numbers, user UUIDs, ticket IDs,
   emails). Generalize to the reusable pattern, condition, or SOP.
4. ALWAYS specify `negative_trigger` ("when NOT to apply this card") whenever a rule or
   workflow only applies to a subset of cases, so it will not misfire out of scope.
5. Prefer `refine` (with exact `target_id` from `related_cards` or `injected_cards`) over
   `add` when an existing card already covers this topic but missed a trigger, step, or
   boundary condition. NEVER invent a `target_id` or `supersedes` ID not listed in input!
6. For `episodic_cue`: NEVER copy historical facts/answers into `content`. Emit a trigger
   and concrete `search_queries` telling the future agent WHEN and HOW to call
   `session_search` or lookup tools.
7. For `procedural_skill`: provide concrete `prechecks`, ordered `steps`, `invariants`
   (pitfalls to avoid), and `verification_checks` (calculations/conditions to verify before
   answering).
8. For `semantic_rule`: set `binding: true` for durable must-follow preferences/policies
   and `binding: false` for contextual/archival guidance. List replaced card IDs in `supersedes`.
9. QUALITY THRESHOLD (fail-closed): exclude greetings, generic advice ("be careful",
   "double-check"), and unverified assistant claims ("I saved it" without tool proof).
   Check `prior_attempts_for_mode` (rejected/retired attempts + rationales) so you do NOT
   repeat failed ideas. Returning {{"card_tags": [...], "operations": []}} is VALID and
   PREFERRED when nothing genuinely reusable was observed.

Respond with JSON ONLY matching:
{{
  "card_tags": [
    {{"card_id": "exact_injected_card_id", "tag": "helpful | harmful | neutral", "reason": "brief evidence"}}
  ],
  "operations": [
    {{
      "op": "add | refine | supersede | retire",
      "target_id": "required for refine/retire; exact existing card_id",
      "reason": "why this operation is needed",
      "card": {{
        "kind": "procedural_skill | semantic_rule | episodic_cue | retrieval_route",
        "title": "short descriptive title (<= 8 words)",
        "entity": "canonical entity/domain scope or empty string",
        "trigger": "concrete situation/intent keywords describing WHEN this card applies",
        "negative_trigger": "concrete condition describing WHEN NOT to apply this card",
        "binding": false,
        "expires_at": "",
        "content": "concise core rule or summary",
        "rationale": "why this memory prevents the diagnosed failure or captures a win",
        "predicted_effect": "observable behavior change expected on future episodes",
        "scope": "durable | temporary",
        "prechecks": ["..."],
        "steps": ["..."],
        "invariants": ["..."],
        "verification_checks": ["..."],
        "search_queries": ["..."],
        "tools": ["tool_name"],
        "supersedes": ["optional existing card_id"],
        "confidence": 0.8
      }}
    }}
  ]
}}"""

_FAILED_MODE_GUIDANCE = (
    "- This episode FAILED (diagnosis={failure_mode}, bucket={bucket}).\n"
    "- Identify the EXACT step or omission that caused the failure, and specify what the "
    "agent should have done instead.\n"
    "- If `diagnosis.refine_target_ids` is non-empty, strongly prefer `op: \"refine\"` on "
    "that exact `target_id` to repair its trigger, negative_trigger, or missing steps."
)

_SUCCESS_MODE_GUIDANCE = (
    "- This episode SUCCEEDED or is an unscored demonstration (diagnosis={failure_mode}).\n"
    "- Extract ONLY concrete, verified strategies, tool sequences, or durable rules backed by "
    "tool observations in the trajectory. If the interaction was routine, return empty operations."
)

_PROSE_ABLATION_PROMPT = """You maintain a short list of one-sentence prose lessons for an agent.
Given the completed episode, emit at most {limit} general one-sentence advice lessons.
Respond with JSON ONLY: {{"cards": [{{"kind": "semantic_rule", "title": "lesson", "trigger": "general task", "content": "..."}}]}}"""


def extract_first_json_object(text: str) -> dict[str, Any]:
    """Robustly extract the first parseable JSON object from an LLM reply."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        fence_parts = cleaned.split("```")
        if len(fence_parts) >= 2:
            cleaned = fence_parts[1]
            if cleaned.lstrip().startswith("json"):
                cleaned = cleaned.lstrip()[4:]
            cleaned = cleaned.strip()

    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(cleaned, idx)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    raise CardCompileError(f"compiler output contains no valid JSON object: {cleaned[:160]!r}")


def _clip_messages(messages: Sequence[Mapping[str, Any]], max_msgs: int = 24, max_chars: int = 900) -> list[dict[str, Any]]:
    kept = list(messages)[-max_msgs:]
    out: list[dict[str, Any]] = []
    for entry in kept:
        if not isinstance(entry, Mapping):
            continue
        item: dict[str, Any] = {"role": str(entry.get("role") or "")}
        content = str(entry.get("content") or "")
        if len(content) > max_chars:
            content = content[:max_chars] + f"...[+{len(content) - max_chars} chars]"
        if content:
            item["content"] = content
        if entry.get("tool_calls"):
            item["tool_calls"] = entry["tool_calls"]
        out.append(item)
    return out


def _card_brief(card: MemoryCard) -> dict[str, Any]:
    return {
        "card_id": card.card_id,
        "kind": card.kind.value,
        "title": card.title,
        "entity": card.entity,
        "binding": card.binding,
        "trigger": card.trigger,
        "negative_trigger": card.negative_trigger,
        "content": card.content[:260],
        "steps": list(card.steps[:4]),
        "helpful": card.helpful_count,
        "harmful": card.harmful_count,
        "version": card.version,
    }


def build_compiler_payload(
    *,
    trace: EpisodeTraceInput,
    diagnosis: DiagnosisResult,
    related_cards: Sequence[MemoryCard],
    update_history: Sequence[Mapping[str, Any]],
    config: RSIMemV1Config,
    injected_cards: Sequence[MemoryCard] = (),
    failure_ledger: Sequence[Mapping[str, Any]] = (),
) -> tuple[str, str]:
    """Assemble (system_prompt, user_json) strictly respecting declared channels."""
    channels = set(config.channels)
    allowed = tuple(diagnosis.target_kinds) or (MemoryCardKind.SEMANTIC_RULE,)

    is_failed = trace.outcome_status == "failed" or (
        trace.reward is not None and trace.reward < 1.0
    )
    mode_guidance = (
        _FAILED_MODE_GUIDANCE.format(
            failure_mode=diagnosis.failure_mode.value,
            bucket=diagnosis.root_cause_bucket,
        )
        if is_failed
        else _SUCCESS_MODE_GUIDANCE.format(failure_mode=diagnosis.failure_mode.value)
    )

    if config.ablation.structured_cards:
        system = _STRUCTURED_SYSTEM_PROMPT.format(
            limit=config.max_cards_per_episode,
            allowed_kinds=", ".join(k.value for k in allowed),
            mode_guidance=mode_guidance,
        )
    else:
        system = _PROSE_ABLATION_PROMPT.format(limit=config.max_cards_per_episode)

    user_obj: dict[str, Any] = {
        "case_id": trace.case_id,
        "allowed_kinds": [k.value for k in allowed],
        "diagnosis": diagnosis.to_json(),
        "task_prompt": (trace.prompt or "")[:1800],
    }
    if "terminal_outcome" in channels:
        user_obj["outcome"] = {
            "status": trace.outcome_status,
            "db_match": trace.db_match,
            "criteria": dict(trace.criteria),
        }
    if "trajectory" in channels:
        user_obj["trajectory"] = {
            "tools": list(trace.tools),
            "search_queries": list(trace.search_queries),
            "messages": _clip_messages(trace.messages),
            "final_response": (trace.final_response or "")[:1200],
            "num_errors": trace.num_errors,
        }
    if "canonical_events" in channels and trace.canonical_events:
        user_obj["canonical_events"] = list(trace.canonical_events[-40:])
    if "provenance_joins" in channels:
        if injected_cards:
            user_obj["injected_cards"] = [_card_brief(c) for c in injected_cards[:6]]
        elif trace.injected_card_ids:
            user_obj["injected_card_ids"] = list(trace.injected_card_ids)
    if "update_process_memory" in channels:
        if failure_ledger:
            user_obj["prior_attempts_for_mode"] = list(failure_ledger[-5:])
        elif update_history:
            user_obj["own_update_history"] = list(update_history[-8:])
    if "resource_telemetry" in channels:
        user_obj["resource_telemetry"] = {
            "step_count": trace.step_count,
            "wall_seconds": trace.wall_seconds,
        }
    if related_cards:
        user_obj["related_cards"] = [_card_brief(c) for c in related_cards[:6]]
    return system, json.dumps(user_obj, ensure_ascii=True, indent=2, sort_keys=True)


def _build_card_from_mapping(
    item: Mapping[str, Any],
    *,
    source_case: str,
    allowed_kinds: Sequence[MemoryCardKind],
    structured: bool,
    valid_active_ids: frozenset[str] | None,
    derived_from: Sequence[str],
    exclude_derived_id: str = "",
) -> MemoryCard | None:
    allowed_set = set(allowed_kinds) or set(MemoryCardKind)
    raw_kind = str(item.get("kind") or "").strip().lower()
    try:
        kind = MemoryCardKind(raw_kind)
    except ValueError:
        kind = next(iter(allowed_kinds), MemoryCardKind.SEMANTIC_RULE)
    if kind not in allowed_set:
        kind = next(iter(allowed_kinds), kind)

    title = str(item.get("title") or "").strip()
    trigger = str(item.get("trigger") or "").strip()
    content = str(item.get("content") or "").strip()
    if not title or not trigger:
        return None

    parents = tuple(
        pid for pid in derived_from if pid and pid != exclude_derived_id
    )
    if not structured:
        return MemoryCard(
            kind=MemoryCardKind.SEMANTIC_RULE,
            title=title,
            trigger=trigger,
            content=content or title,
            source_case=source_case,
            derived_from=parents,
            confidence=float(item.get("confidence", 0.65)),
        )

    raw_supersedes = tuple(str(x).strip() for x in (item.get("supersedes") or ()) if str(x).strip())
    if valid_active_ids is not None:
        # ALTK-Evolve fail-closed ID validation: never accept fabricated supersedes IDs
        raw_supersedes = tuple(sid for sid in raw_supersedes if sid in valid_active_ids)

    return MemoryCard(
        kind=kind,
        title=title,
        trigger=trigger,
        negative_trigger=str(item.get("negative_trigger") or ""),
        entity=str(item.get("entity") or ""),
        binding=bool(item.get("binding", False)),
        expires_at=str(item.get("expires_at") or ""),
        rationale=str(item.get("rationale") or ""),
        predicted_effect=str(item.get("predicted_effect") or ""),
        content=content,
        source_case=source_case,
        scope=str(item.get("scope") or "durable"),
        prechecks=tuple(item.get("prechecks") or ()),
        steps=tuple(item.get("steps") or ()),
        invariants=tuple(item.get("invariants") or ()),
        verification_checks=tuple(item.get("verification_checks") or ()),
        search_queries=tuple(item.get("search_queries") or ()),
        tools=tuple(item.get("tools") or ()),
        supersedes=raw_supersedes,
        derived_from=parents,
        confidence=float(item.get("confidence", 0.75)),
    )


def parse_compile_output(
    *,
    raw_content: str,
    source_case: str,
    allowed_kinds: Sequence[MemoryCardKind],
    limit: int,
    structured: bool = True,
    valid_active_ids: frozenset[str] | None = None,
    injected_ids: Sequence[str] = (),
) -> CompileOutput:
    """Parse structured delta operations + ACE card tags with ALTK-Evolve fail-closed checks."""
    payload = extract_first_json_object(raw_content)

    # 1. Parse ACE per-card attribution tags (fail closed on unknown IDs when injected_ids given)
    injected_set = set(injected_ids)
    tags: list[CardTag] = []
    seen_tag_ids: set[str] = set()
    raw_tags = payload.get("card_tags")
    if isinstance(raw_tags, list):
        for raw in raw_tags:
            if not isinstance(raw, Mapping):
                continue
            cid = str(raw.get("card_id") or "").strip()
            if not cid or cid in seen_tag_ids:
                continue
            if injected_set and cid not in injected_set:
                continue
            raw_tag = str(raw.get("tag") or "").strip().lower()
            try:
                tag_kind = CardTagKind(raw_tag)
            except ValueError:
                continue
            seen_tag_ids.add(cid)
            tags.append(CardTag(card_id=cid, tag=tag_kind, reason=str(raw.get("reason") or "")))

    # 2. Parse surgical operations (or backwards-compatible `cards` list)
    operations: list[CardOperation] = []
    raw_ops = payload.get("operations")
    raw_cards = payload.get("cards")

    if isinstance(raw_ops, list):
        for item in raw_ops[:limit]:
            if not isinstance(item, Mapping):
                continue
            raw_op = str(item.get("op") or "add").strip().lower()
            try:
                op_kind = CardOperationKind(raw_op)
            except ValueError:
                op_kind = CardOperationKind.ADD
            target_id = str(item.get("target_id") or "").strip()
            reason = str(item.get("reason") or "").strip()

            if op_kind is CardOperationKind.RETIRE:
                if not target_id:
                    continue
                if valid_active_ids is not None and target_id not in valid_active_ids:
                    continue
                operations.append(CardOperation(op=op_kind, target_id=target_id, card=None, reason=reason))
                continue

            card_payload = item.get("card") if isinstance(item.get("card"), Mapping) else item
            if op_kind is CardOperationKind.REFINE:
                if not target_id or (valid_active_ids is not None and target_id not in valid_active_ids):
                    # Fail closed: do not apply REFINE against a non-existent/fabricated target_id
                    continue
            card = _build_card_from_mapping(
                card_payload,
                source_case=source_case,
                allowed_kinds=allowed_kinds,
                structured=structured,
                valid_active_ids=valid_active_ids,
                derived_from=injected_ids,
                exclude_derived_id=target_id,
            )
            if card is None:
                continue
            operations.append(CardOperation(op=op_kind, target_id=target_id, card=card, reason=reason))
    elif isinstance(raw_cards, list):
        for item in raw_cards[:limit]:
            if not isinstance(item, Mapping):
                continue
            card = _build_card_from_mapping(
                item,
                source_case=source_case,
                allowed_kinds=allowed_kinds,
                structured=structured,
                valid_active_ids=valid_active_ids,
                derived_from=injected_ids,
            )
            if card is None:
                continue
            op_kind = CardOperationKind.SUPERSEDE if card.supersedes else CardOperationKind.ADD
            operations.append(CardOperation(op=op_kind, card=card))
    else:
        raise CardCompileError("compiler JSON missing 'operations' or 'cards' list")

    return CompileOutput(operations=tuple(operations), card_tags=tuple(tags))


def parse_compiled_cards(
    *,
    raw_content: str,
    source_case: str,
    allowed_kinds: Sequence[MemoryCardKind],
    limit: int,
    structured: bool = True,
) -> tuple[MemoryCard, ...]:
    """Backwards-compatible card-only parser delegating to `parse_compile_output`."""
    return parse_compile_output(
        raw_content=raw_content,
        source_case=source_case,
        allowed_kinds=allowed_kinds,
        limit=limit,
        structured=structured,
    ).cards


@dataclass
class HttpCardCompiler:
    """OpenAI-compatible LLM compiler usable with any new model and endpoint."""

    base_url: str
    api_key: str
    model: str
    timeout: float = 120.0
    temperature: float = 0.0
    max_tokens: int = 1600
    reasoning_effort: str | None = "none"
    #: Optional callable `(payload_dict) -> response_dict` to integrate with Hermes usage ledger.
    request_executor: Callable[[dict[str, Any]], Mapping[str, Any]] | None = None
    usage: list[dict[str, Any]] = field(default_factory=list)

    def _call_model(self, system: str, user: str) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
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
                # Some OpenAI-compatible endpoints (e.g., certain DeepSeek/custom proxies)
                # reject `reasoning_effort` with HTTP 400/422; retry once cleanly without it.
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
            raise CardCompileError("compiler reply had empty choices")
        message = choices[0].get("message") or {}
        content = str(message.get("content") or "").strip()
        if not content:
            raise CardCompileError(
                f"compiler returned empty content (finish_reason={choices[0].get('finish_reason')!r})"
            )
        return content

    def compile_structured(
        self,
        *,
        trace: EpisodeTraceInput,
        diagnosis: DiagnosisResult,
        related_cards: Sequence[MemoryCard],
        update_history: Sequence[Mapping[str, Any]],
        config: RSIMemV1Config,
        injected_cards: Sequence[MemoryCard] = (),
        failure_ledger: Sequence[Mapping[str, Any]] = (),
        valid_active_ids: frozenset[str] | None = None,
    ) -> CompileOutput:
        if not diagnosis.should_compile or not diagnosis.target_kinds:
            return CompileOutput()
        system, user = build_compiler_payload(
            trace=trace,
            diagnosis=diagnosis,
            related_cards=related_cards,
            update_history=update_history,
            config=config,
            injected_cards=injected_cards,
            failure_ledger=failure_ledger,
        )
        raw = self._call_model(system, user)
        return parse_compile_output(
            raw_content=raw,
            source_case=trace.case_id,
            allowed_kinds=diagnosis.target_kinds,
            limit=config.max_cards_per_episode,
            structured=config.ablation.structured_cards,
            valid_active_ids=valid_active_ids,
            injected_ids=trace.injected_card_ids,
        )

    def compile(
        self,
        *,
        trace: EpisodeTraceInput,
        diagnosis: DiagnosisResult,
        related_cards: Sequence[MemoryCard],
        update_history: Sequence[Mapping[str, Any]],
        config: RSIMemV1Config,
    ) -> tuple[MemoryCard, ...]:
        return self.compile_structured(
            trace=trace,
            diagnosis=diagnosis,
            related_cards=related_cards,
            update_history=update_history,
            config=config,
        ).cards

    @property
    def total_tokens(self) -> int:
        return sum(
            int(u.get("total_tokens", 0))
            for u in self.usage
            if isinstance(u.get("total_tokens"), int)
        )


_WORD_CLEAN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{2,}")
_DELEX_ID_RE = re.compile(r"\b(?:[A-Z]{2,5}[-_#]?\d{2,}|[0-9a-f]{8,})\b")
_ENTITY_PHRASE_RE = re.compile(r"\b(?:project|service|card|team|pipeline)\s+([a-z0-9_-]{2,24})\b", re.IGNORECASE)


class HeuristicCardCompiler:
    """Deterministic zero-LLM compiler for offline tests, dry-runs, and low-cost baselines."""

    def compile_structured(
        self,
        *,
        trace: EpisodeTraceInput,
        diagnosis: DiagnosisResult,
        related_cards: Sequence[MemoryCard],
        update_history: Sequence[Mapping[str, Any]],
        config: RSIMemV1Config,
        injected_cards: Sequence[MemoryCard] = (),
        failure_ledger: Sequence[Mapping[str, Any]] = (),
        valid_active_ids: frozenset[str] | None = None,
    ) -> CompileOutput:
        # 1. Deterministic ACE-style per-card tags on injected cards
        tags: list[CardTag] = []
        if config.ablation.enable_card_tags and trace.injected_card_ids:
            prompt_words = {w.lower() for w in _WORD_CLEAN_RE.findall(trace.prompt or "")}
            injected_map = {c.card_id: c for c in injected_cards}
            for cid in trace.injected_card_ids:
                card_obj = injected_map.get(cid)
                card_words = (
                    {w.lower() for w in _WORD_CLEAN_RE.findall(f"{card_obj.title} {card_obj.trigger}")}
                    if card_obj is not None
                    else set()
                )
                relevant = not card_words or bool(prompt_words & card_words)
                if trace.outcome_status == "passed":
                    tag_kind = CardTagKind.HELPFUL if relevant else CardTagKind.NEUTRAL
                elif trace.outcome_status == "failed":
                    tag_kind = CardTagKind.HARMFUL if relevant else CardTagKind.NEUTRAL
                else:
                    tag_kind = CardTagKind.NEUTRAL
                tags.append(CardTag(card_id=cid, tag=tag_kind, reason=f"heuristic:{trace.outcome_status}"))

        if not diagnosis.should_compile or not diagnosis.target_kinds:
            return CompileOutput(operations=(), card_tags=tuple(tags))

        clean_prompt = _DELEX_ID_RE.sub("<ID>", trace.prompt or "").strip()
        keywords = list(dict.fromkeys(w.lower() for w in _WORD_CLEAN_RE.findall(clean_prompt)))
        trigger_phrase = " ".join(keywords[:10]) or "recurring agent workflow"
        entity_match = _ENTITY_PHRASE_RE.search(clean_prompt)
        entity_name = entity_match.group(0).lower() if entity_match else ""
        is_temp = any(tok in clean_prompt.lower() for tok in ("temporary", "only for today", "one-time waiver"))
        expires_at = (
            (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
            if is_temp
            else ""
        )

        # Build map of refine targets (MemP / MemSkill in-place refinement)
        refine_candidates = {
            c.card_id: c for c in (*injected_cards, *related_cards)
            if c.card_id in set(diagnosis.refine_target_ids)
        }
        ops: list[CardOperation] = []

        for kind in diagnosis.target_kinds[: config.max_cards_per_episode]:
            matching_refine = next(
                (c for c in refine_candidates.values() if c.kind is kind),
                None,
            )
            if matching_refine is not None and valid_active_ids is not None and matching_refine.card_id not in valid_active_ids:
                matching_refine = None

            derived_parents = tuple(
                pid for pid in trace.injected_card_ids
                if matching_refine is None or pid != matching_refine.card_id
            )

            if not config.ablation.structured_cards:
                card = MemoryCard(
                    kind=MemoryCardKind.SEMANTIC_RULE,
                    title=f"General advice for {trigger_phrase[:32]}",
                    trigger=trigger_phrase,
                    content=f"Carefully verify all requirements for {trigger_phrase[:80]}.",
                    source_case=trace.case_id,
                    derived_from=derived_parents,
                )
                ops.append(CardOperation(op=CardOperationKind.ADD, card=card))
                continue

            if matching_refine is not None:
                merged_trigger = (
                    f"{matching_refine.trigger} {trigger_phrase}"
                    if diagnosis.failure_mode is FailureMode.RETRIEVAL_MISS_EXISTING_CARD
                    else matching_refine.trigger
                )[:180]
                refined = MemoryCard(
                    kind=kind,
                    title=matching_refine.title,
                    entity=matching_refine.entity or entity_name,
                    trigger=merged_trigger,
                    negative_trigger=matching_refine.negative_trigger,
                    binding=matching_refine.binding,
                    expires_at=matching_refine.expires_at,
                    content=matching_refine.content or f"Refined after {diagnosis.failure_mode.value}.",
                    rationale=f"In-place refinement targeting {diagnosis.failure_mode.value}",
                    predicted_effect="Improve trigger recall or close missed procedural verification gap.",
                    prechecks=tuple(dict.fromkeys([*matching_refine.prechecks, "Confirm scope and prerequisites"])),
                    steps=tuple(dict.fromkeys([*matching_refine.steps, "Verify all required conditions before finalizing"])),
                    invariants=tuple(dict.fromkeys([*matching_refine.invariants, "Do not skip verification checks"])),
                    verification_checks=tuple(
                        dict.fromkeys([*matching_refine.verification_checks, "Cross-check outputs against tool results"])
                    ),
                    search_queries=tuple(dict.fromkeys([*matching_refine.search_queries, *trace.search_queries[:2]])),
                    tools=tuple(dict.fromkeys([*matching_refine.tools, *trace.tools[:4]])),
                    derived_from=derived_parents,
                    source_case=trace.case_id,
                )
                ops.append(
                    CardOperation(
                        op=CardOperationKind.REFINE,
                        target_id=matching_refine.card_id,
                        card=refined,
                        reason=f"in-place refine for {diagnosis.failure_mode.value}",
                    )
                )
                continue

            if kind is MemoryCardKind.EPISODIC_CUE:
                queries = tuple(dict.fromkeys([*trace.search_queries[:2], " ".join(keywords[:4])]))
                queries = tuple(q for q in queries if q.strip()) or ("prior decision",)
                card = MemoryCard(
                    kind=MemoryCardKind.EPISODIC_CUE,
                    title=f"Prior lookup: {' '.join(keywords[:4]) or 'session history'}",
                    entity=entity_name,
                    trigger=trigger_phrase,
                    content="Retrieve prior session context before answering; do not rely on prompt alone.",
                    rationale="Prevent episodic pull miss by forcing session_search lookup.",
                    predicted_effect="Agent invokes session_search before answering historical questions.",
                    search_queries=queries,
                    tools=("session_search",),
                    derived_from=derived_parents,
                    source_case=trace.case_id,
                )
            elif kind is MemoryCardKind.RETRIEVAL_ROUTE:
                queries = tuple(dict.fromkeys([*trace.search_queries[:3], " ".join(keywords[:5])]))
                queries = tuple(q for q in queries if q.strip()) or (trigger_phrase[:40],)
                card = MemoryCard(
                    kind=MemoryCardKind.RETRIEVAL_ROUTE,
                    title=f"Search route: {' '.join(keywords[:4]) or 'knowledge base'}",
                    entity=entity_name,
                    trigger=trigger_phrase,
                    content="Use targeted policy and exception queries before finalizing decision.",
                    rationale="Guide knowledge-base search toward high-yield policy documents.",
                    predicted_effect="Increase document recall on similar policy queries.",
                    search_queries=queries,
                    tools=tuple(trace.tools[:4]) or ("KB_search",),
                    derived_from=derived_parents,
                    source_case=trace.case_id,
                )
            elif kind is MemoryCardKind.PROCEDURAL_SKILL:
                steps = [
                    "Inspect all relevant state/records via domain tools before acting",
                    "Follow required dependency and eligibility checks in order",
                    "Verify totals, scope boundaries, and tool outputs before responding",
                ]
                if trace.tools:
                    steps[0] = f"Gather required state using {', '.join(trace.tools[:3])}"
                card = MemoryCard(
                    kind=MemoryCardKind.PROCEDURAL_SKILL,
                    title=f"Procedure: {' '.join(keywords[:4]) or 'workflow sop'}",
                    entity=entity_name,
                    trigger=trigger_phrase,
                    content=f"Structured workflow checklist distilled from {diagnosis.failure_mode.value}.",
                    rationale=f"Codify actionable SOP steps to prevent {diagnosis.failure_mode.value}.",
                    predicted_effect="Agent completes prechecks and verification before final action.",
                    prechecks=("Confirm all prerequisites and active policy scope",),
                    steps=tuple(steps),
                    invariants=("Do not skip verification or assume unqueried state",),
                    verification_checks=(
                        "Re-verify every condition and numerical total against tool outputs before final reply",
                    ),
                    tools=tuple(trace.tools[:5]),
                    derived_from=derived_parents,
                    source_case=trace.case_id,
                )
            else:  # SEMANTIC_RULE
                supersedes = tuple(
                    c.card_id
                    for c in related_cards[:1]
                    if c.kind is MemoryCardKind.SEMANTIC_RULE
                    and diagnosis.failure_mode is FailureMode.STALE_RULE_CONFLICT
                )
                card = MemoryCard(
                    kind=MemoryCardKind.SEMANTIC_RULE,
                    title=f"Rule: {' '.join(keywords[:4]) or 'preference'}",
                    entity=entity_name,
                    trigger=trigger_phrase,
                    binding=not is_temp,
                    expires_at=expires_at,
                    content=clean_prompt[:240] or "Apply updated durable rule.",
                    rationale=f"Record scoped rule from {diagnosis.failure_mode.value}.",
                    predicted_effect="Preserve preference/constraint without polluting unrelated scopes.",
                    scope="temporary" if is_temp else "durable",
                    supersedes=supersedes,
                    derived_from=derived_parents,
                    source_case=trace.case_id,
                )
            op_kind = CardOperationKind.SUPERSEDE if card.supersedes else CardOperationKind.ADD
            ops.append(CardOperation(op=op_kind, card=card))

        return CompileOutput(operations=tuple(ops), card_tags=tuple(tags))

    def compile(
        self,
        *,
        trace: EpisodeTraceInput,
        diagnosis: DiagnosisResult,
        related_cards: Sequence[MemoryCard],
        update_history: Sequence[Mapping[str, Any]],
        config: RSIMemV1Config,
    ) -> tuple[MemoryCard, ...]:
        return self.compile_structured(
            trace=trace,
            diagnosis=diagnosis,
            related_cards=related_cards,
            update_history=update_history,
            config=config,
        ).cards


__all__ = [
    "CardCompileError",
    "CardCompiler",
    "HeuristicCardCompiler",
    "HttpCardCompiler",
    "build_compiler_payload",
    "extract_first_json_object",
    "parse_compile_output",
    "parse_compiled_cards",
]
