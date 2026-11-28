"""Parameter bodies and pure selection for the retrieval / exposure components.

Two of RSIMem's six components are thin: ``retrieval`` decides *which* candidate
artifacts are surfaced, and ``exposure`` decides *how much* of them reaches the
model.  Both already publish their decision inputs and their current decision --
``hermes_integration.py`` emits ``candidate_artifact_ids`` and
``selected_artifact_ids`` at six sites.  At five of them the second is the identity
of the first, so those decisions were placeholders: semantic memory is injected in
full with no top-k.  The sixth is not -- the procedural ``skill_view`` site selects
the skills matching the probe's name, a genuine subset of the ``skills_list``
candidates it publishes alongside -- and an earlier version of this paragraph
claimed otherwise, which is worth knowing before trusting any summary of "which
sites narrow".

This module supplies the missing half: a *data* body describing a selection, and
pure functions applying it.  Deliberately not a prompt: a retrieval or exposure
policy is a configuration, not an instruction, so it cannot smuggle task material
into a method's input the way free text could.

The identity bodies matter more than the interesting ones.  ``identity_*``
reproduces today's behaviour exactly, which is what makes the hook safe to wire:
with no policy declared, ``selected`` must stay byte-identical to what the
unwired code produced, so adding the channel cannot change an existing run.
"""

from __future__ import annotations

import math
import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Mapping, Sequence

#: Keys that would carry task material through a policy body.  Declared locally,
#: for the same reason as in the campaign ledger: importing the benchmark's guard
#: would point the memory layer at ``rsimem.benchmarks``.
_FORBIDDEN_KEYS = frozenset({
    "answer", "gold_answer", "golden_feedback", "grader", "judge", "official_score",
    "score", "hidden_answer", "reference_answer", "future_evaluation", "task_score",
    "raw_payload", "source_messages", "expected_actions", "nl_assertions",
})
_NORMALIZED_FORBIDDEN = frozenset(
    re.sub(r"[^a-z0-9]", "", key.lower()) for key in _FORBIDDEN_KEYS
)

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,255}$")


def _identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{name} must be a stable identifier")
    return value


def _assert_content_free(value: object, *, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if normalized in _NORMALIZED_FORBIDDEN:
                raise ValueError(f"selection policy carries forbidden field at {path}: {key}")
            _assert_content_free(child, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _assert_content_free(child, path=f"{path}[{index}]")


def _payload_fields(value: object, body: type, label: str) -> dict[str, object]:
    """A declared body's fields, with unknown or misspelled keys refused.

    Shared by both bodies so they cannot drift in how strictly they read a config.
    """

    if not isinstance(value, Mapping):
        raise ValueError(f"{label} payload must be a mapping")
    known = set(getattr(body, "__dataclass_fields__", {}))
    unknown = sorted(str(key) for key in value if key not in known)
    if unknown:
        raise ValueError(f"unknown {label} fields: {', '.join(unknown)}")
    return dict(value)


def _positive_or_none(value: object, name: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer or None")
    return value


def _ratio_or_none(value: object, name: str) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{name} must be a number or None")
    number = float(value)
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise ValueError(f"{name} must be within [0, 1]")
    return number


@dataclass(frozen=True, slots=True)
class RetrievalPolicyBody:
    """Which candidates a retrieval step surfaces, and in what proportion.

    ``None`` everywhere is the identity body: every candidate is surfaced in the
    order the implementation produced it, which is exactly today's behaviour.
    """

    top_k_semantic: int | None = None
    top_k_episodic: int | None = None
    min_episodic_score: float | None = None
    fusion_weights: Mapping[str, float] | None = None
    policy_version: str = "retrieval-policy.none"

    def __post_init__(self) -> None:
        object.__setattr__(self, "top_k_semantic", _positive_or_none(self.top_k_semantic, "top_k_semantic"))
        object.__setattr__(self, "top_k_episodic", _positive_or_none(self.top_k_episodic, "top_k_episodic"))
        object.__setattr__(self, "min_episodic_score", _ratio_or_none(self.min_episodic_score, "min_episodic_score"))
        _identifier(self.policy_version, "retrieval policy version")
        if self.fusion_weights is not None:
            if not isinstance(self.fusion_weights, Mapping) or not self.fusion_weights:
                raise ValueError("fusion_weights must be a non-empty mapping or None")
            weights: dict[str, float] = {}
            for source, weight in self.fusion_weights.items():
                _identifier(source, "fusion weight source")
                if not isinstance(weight, (int, float)) or isinstance(weight, bool):
                    raise ValueError("fusion weights must be numbers")
                if not math.isfinite(float(weight)) or float(weight) < 0:
                    raise ValueError("fusion weights must be finite and non-negative")
                weights[source] = float(weight)
            _assert_content_free(weights, path="$.fusion_weights")
            object.__setattr__(self, "fusion_weights", weights)

    @property
    def is_identity(self) -> bool:
        return (self.top_k_semantic is None and self.top_k_episodic is None
                and self.min_episodic_score is None and self.fusion_weights is None)

    def payload(self) -> dict[str, object]:
        return {
            "top_k_semantic": self.top_k_semantic, "top_k_episodic": self.top_k_episodic,
            "min_episodic_score": self.min_episodic_score,
            "fusion_weights": dict(self.fusion_weights) if self.fusion_weights else None,
            "policy_version": self.policy_version,
        }

    @classmethod
    def from_payload(cls, value: object) -> "RetrievalPolicyBody":
        """Parse a declared body, refusing anything this code does not understand.

        Fail-closed on purpose.  A run that misspells ``top_k_episodic`` and is silently
        given the identity body would produce a full-exposure number labelled as a
        narrowed one -- the exact confusion the payload is supposed to prevent.
        """

        fields = _payload_fields(value, cls, "retrieval policy")
        return cls(
            top_k_semantic=fields.get("top_k_semantic"),
            top_k_episodic=fields.get("top_k_episodic"),
            min_episodic_score=fields.get("min_episodic_score"),
            fusion_weights=fields.get("fusion_weights"),
            policy_version=fields.get("policy_version") or "retrieval-policy.none",
        )


@dataclass(frozen=True, slots=True)
class ExposurePolicyBody:
    """How much of the selected material reaches the model, and in what order.

    ``None`` everywhere is the identity body: everything selected is exposed, in
    the implementation's own order.
    """

    max_context_chars: int | None = None
    per_source_quota: Mapping[str, int] | None = None
    render_order: tuple[str, ...] | None = None
    policy_version: str = "exposure-policy.none"

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_context_chars", _positive_or_none(self.max_context_chars, "max_context_chars"))
        _identifier(self.policy_version, "exposure policy version")
        if self.per_source_quota is not None:
            if not isinstance(self.per_source_quota, Mapping) or not self.per_source_quota:
                raise ValueError("per_source_quota must be a non-empty mapping or None")
            quotas: dict[str, int] = {}
            for source, quota in self.per_source_quota.items():
                _identifier(source, "quota source")
                if type(quota) is not int or quota < 0:
                    raise ValueError("per-source quota must be a non-negative integer")
                quotas[source] = quota
            _assert_content_free(quotas, path="$.per_source_quota")
            object.__setattr__(self, "per_source_quota", quotas)
        if self.render_order is not None:
            order = tuple(self.render_order)
            if not order or any(not isinstance(name, str) or not name for name in order):
                raise ValueError("render_order must be a non-empty sequence of names or None")
            if len(set(order)) != len(order):
                raise ValueError("render_order must not repeat a source")
            object.__setattr__(self, "render_order", order)

    @property
    def is_identity(self) -> bool:
        return (self.max_context_chars is None and self.per_source_quota is None
                and self.render_order is None)

    def payload(self) -> dict[str, object]:
        return {
            "max_context_chars": self.max_context_chars,
            "per_source_quota": dict(self.per_source_quota) if self.per_source_quota else None,
            "render_order": list(self.render_order) if self.render_order else None,
            "policy_version": self.policy_version,
        }

    @classmethod
    def from_payload(cls, value: object) -> "ExposurePolicyBody":
        """Parse a declared body.  See ``RetrievalPolicyBody.from_payload``."""

        fields = _payload_fields(value, cls, "exposure policy")
        order = fields.get("render_order")
        return cls(
            max_context_chars=fields.get("max_context_chars"),
            per_source_quota=fields.get("per_source_quota"),
            render_order=tuple(order) if order is not None else None,
            policy_version=fields.get("policy_version") or "exposure-policy.none",
        )


#: The bodies that reproduce the unwired behaviour.  Step 3 of the hook plan wires
#: the call sites against these first, so that "no policy declared" is provably the
#: status quo before any interesting policy exists.
IDENTITY_RETRIEVAL_POLICY = RetrievalPolicyBody()
IDENTITY_EXPOSURE_POLICY = ExposurePolicyBody()


@dataclass(frozen=True, slots=True)
class SelectionPolicies:
    """The retrieval and exposure policies in force for one configuration."""

    retrieval: RetrievalPolicyBody = IDENTITY_RETRIEVAL_POLICY
    exposure: ExposurePolicyBody = IDENTITY_EXPOSURE_POLICY

    @property
    def is_identity(self) -> bool:
        return self.retrieval.is_identity and self.exposure.is_identity

    def payload(self) -> dict[str, object]:
        return {"retrieval": self.retrieval.payload(), "exposure": self.exposure.payload()}

    @classmethod
    def from_payload(cls, value: object) -> "SelectionPolicies":
        """Parse ``{"retrieval": {...}, "exposure": {...}}``, either half optional.

        This is the run layer's entry point: it is what makes the retrieval/exposure
        decision settable from a configuration file rather than only from Python, so a
        declared policy can be attached to a run -- and recorded with it -- instead of
        living in a test.
        """

        if value is None:
            return cls()
        if not isinstance(value, Mapping):
            raise ValueError("selection policy payload must be a mapping")
        unknown = sorted(str(key) for key in value if key not in {"retrieval", "exposure"})
        if unknown:
            raise ValueError(f"unknown selection policy fields: {', '.join(unknown)}")
        retrieval = value.get("retrieval")
        exposure = value.get("exposure")
        return cls(
            retrieval=(
                IDENTITY_RETRIEVAL_POLICY
                if retrieval is None
                else RetrievalPolicyBody.from_payload(retrieval)
            ),
            exposure=(
                IDENTITY_EXPOSURE_POLICY
                if exposure is None
                else ExposurePolicyBody.from_payload(exposure)
            ),
        )


#: The policies in force when a caller has declared none.  Identity by construction,
#: which is what makes the hook safe to wire: an unwired run must stay byte-identical.
_DEFAULT_SELECTION_POLICIES = SelectionPolicies()
_active_selection_policies: SelectionPolicies = _DEFAULT_SELECTION_POLICIES


def active_selection_policies() -> SelectionPolicies:
    """The policies in force for this process.

    Deliberately process-wide rather than a parameter threaded through every call
    site: one of the sites is ``search_messages``, a duck-typed method the *agent*
    calls, so no caller of ours exists to pass a parameter through.  The cost is
    that this is not thread-safe and holds one configuration at a time, which the
    campaign's shape already assumes -- a run is one configuration.
    """
    return _active_selection_policies


def set_selection_policies(policies: SelectionPolicies) -> None:
    """Install the policies for this process.  Prefer ``use_selection_policies``."""
    global _active_selection_policies
    if not isinstance(policies, SelectionPolicies):
        raise ValueError("selection policies must be a SelectionPolicies")
    _active_selection_policies = policies


@contextmanager
def use_selection_policies(policies: SelectionPolicies) -> Iterator[SelectionPolicies]:
    """Install policies for a block and restore the previous ones afterwards."""
    global _active_selection_policies
    previous = _active_selection_policies
    set_selection_policies(policies)
    try:
        yield policies
    finally:
        _active_selection_policies = previous


def reset_selection_policies() -> None:
    """Return to the identity policies.  Tests should not rely on process order."""
    set_selection_policies(_DEFAULT_SELECTION_POLICIES)


def truncate_candidates(
    candidate_ids: Sequence[str], *, top_k: int | None, min_score: float | None = None,
    scores: Mapping[str, float] | None = None,
) -> tuple[str, ...]:
    """Apply a top-k and an optional score floor, preserving the given order.

    Ordering is the implementation's business (the episodic store already ranks by
    bm25); this only ever *removes*, so a policy cannot reorder retrieval behind
    the store's back.  Both arguments ``None`` returns the input unchanged, which
    is what keeps an unwired run byte-identical.
    """
    if top_k is not None and (type(top_k) is not int or top_k < 1):
        raise ValueError("top_k must be a positive integer or None")
    ids = tuple(candidate_ids)
    if min_score is not None:
        if scores is None:
            raise ValueError("a score floor needs scores")
        floor = float(min_score)
        ids = tuple(item for item in ids if float(scores.get(item, 0.0)) >= floor)
    if top_k is None:
        return ids
    return ids[:top_k]


def apply_char_budget(
    entries: Iterable[tuple[str, int]], *, max_chars: int | None,
) -> tuple[str, ...]:
    """Take entries in order until the character budget would be exceeded.

    An entry larger than the whole budget is skipped rather than allowed through:
    a budget that the first item can blow past is not a budget.  ``None`` keeps
    every entry.
    """
    items = tuple(entries)
    if max_chars is None:
        return tuple(name for name, _ in items)
    if type(max_chars) is not int or max_chars < 1:
        raise ValueError("max_chars must be a positive integer or None")
    kept: list[str] = []
    used = 0
    for name, size in items:
        if type(size) is not int or size < 0:
            raise ValueError("entry sizes must be non-negative integers")
        if used + size > max_chars:
            continue
        kept.append(name)
        used += size
    return tuple(kept)


__all__ = [
    "ExposurePolicyBody", "IDENTITY_EXPOSURE_POLICY", "IDENTITY_RETRIEVAL_POLICY",
    "RetrievalPolicyBody", "SelectionPolicies", "active_selection_policies",
    "apply_char_budget", "reset_selection_policies", "set_selection_policies",
    "truncate_candidates", "use_selection_policies",
]
