"""Host-neutral AdaMem policy contract for the Semantic RSI baseline.

This module intentionally ports only AdaMem's policy-state mechanism. Hermes
and PAST-Bench remain responsible for execution, storage, and evaluation.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Callable, Iterable, Mapping, Sequence

from rsimem.memory.feedback_channels import FEEDBACK_CHANNELS
from rsimem.memory.extraction_policy_artifact import (
    ExtractionPolicyRule,
    ExtractionPolicySpec,
    ExtractionPromptPolicyArtifact,
)
from rsimem.memory.prompt_components import PromptBindingFingerprint, PromptComponentArtifact
from rsimem.memory_systems.static_writeback.prompt_adapter import (
    STATIC_WRITEBACK_EXTRACTION_SLOT,
    StaticPromptAdapter,
)


ADAMEM_SCHEMA = "rsimem-adamem-policy-v1"
ADAMEM_UPSTREAM_COMMIT = "9dba25d"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}$")
_FORBIDDEN_KEYS = {
    "answer", "gold_answer", "golden_feedback", "grader", "judge",
    "official_score", "score", "hidden_answer", "reference_answer",
    "future_evaluation", "task_score",
}


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{name} must be a stable identifier")
    return value


def _content_free(value: object) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in _FORBIDDEN_KEYS:
                raise ValueError(f"AdaMem feedback contains forbidden field: {normalized}")
            _content_free(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _content_free(child)


class AdaMemFeedbackView(StrEnum):
    """Which deployed evidence an AdaMem policy updater may consume.

    ``TRAJECTORY_ONLY`` is the active production view: the updater sees only the
    model-visible task execution (messages, tool calls, visible output).  RSIMem
    instrumentation is deliberately excluded, so that input narrowing remains the
    only variable under test and the comparison against a method's original
    setting stays unconfounded.

    ``FULL_TRAJECTORY`` is retained read-only for artifacts frozen before
    2026-09-15.  It is never produced by new runs, and its field set predates the
    channel vocabulary, so it has no channel decomposition.

    ``OUTCOME_ONLY`` is the bottom rung of the feedback ladder: the updater sees
    only the terminal outcome of the prefix episodes -- which tasks passed and
    which failed -- and nothing about how the agent behaved.  Together with
    ``TRAJECTORY_ONLY`` it forms the controlled feedback-channel ablation.

    ``CUSTOM`` carries an explicit channel subset and is the primitive form: a
    necessity matrix (add-one / leave-one-out) has to be able to ask for any
    subset, including subsets that skip a rung of the convenience ladder.  The
    named views are therefore conveniences over ``CUSTOM``, not the other way
    round -- see :data:`ADAMEM_FEEDBACK_CHANNEL_FIELDS`.
    """

    TRAJECTORY_ONLY = "trajectory_only"
    FULL_TRAJECTORY = "full_trajectory"
    OUTCOME_ONLY = "outcome_only"
    CUSTOM = "custom"


#: The channels this adapter can actually hand over, and the payload fields each
#: one is made of.  Only two of the framework's channels have a producer in the
#: AdaMem path today; the rest are legal in the design but cannot be supplied
#: here, so requesting them fails closed instead of silently degrading (a
#: starvation that looked like a run is exactly the failure mode MemQ exhibits by
#: producing zero provenance edges without complaining).
ADAMEM_FEEDBACK_CHANNEL_FIELDS: Mapping[str, frozenset[str]] = {
    "terminal_outcome": frozenset({"terminal_outcome"}),
    "trajectory": frozenset({"messages", "tool_calls", "visible_output"}),
}

#: Channels with a producer in this adapter (a subset of ``FEEDBACK_CHANNELS``).
ADAMEM_FEEDBACK_CHANNELS: frozenset[str] = frozenset(ADAMEM_FEEDBACK_CHANNEL_FIELDS)

_NAMED_VIEW_CHANNELS: Mapping[AdaMemFeedbackView, frozenset[str]] = {
    AdaMemFeedbackView.TRAJECTORY_ONLY: frozenset({"trajectory"}),
    AdaMemFeedbackView.OUTCOME_ONLY: frozenset({"terminal_outcome"}),
}

#: Frozen field set of the pre-2026-09-15 view.  It carries instrumentation
#: fields (``memory_operations``, ``memory_state``) that the channel vocabulary
#: deliberately excludes, so it is kept literally rather than derived.
_LEGACY_FULL_TRAJECTORY_FIELDS: frozenset[str] = frozenset({
    "outcome", "user_feedback", "environment_feedback", "messages",
    "tool_calls", "memory_operations", "memory_state", "visible_output",
})


def resolve_feedback_channels(
    *, feedback_view: AdaMemFeedbackView | str, channels: Iterable[str] | None = None,
) -> frozenset[str]:
    """The channels a view amounts to.

    Fail-closed in three distinct ways, because they mean different things:
    a channel the *design* does not define is a programming error, whereas a
    channel this adapter cannot supply is information starvation and must be
    reported rather than papered over.
    """
    view = AdaMemFeedbackView(feedback_view)
    if view is AdaMemFeedbackView.CUSTOM:
        if channels is None:
            raise ValueError("the custom AdaMem feedback view requires an explicit channel set")
        requested = frozenset(channels)
        unknown = requested - FEEDBACK_CHANNELS
        if unknown:
            raise ValueError(f"unsupported feedback channel: {sorted(unknown)}")
    elif channels is not None:
        raise ValueError("explicit channels require the custom feedback view")
    elif view is AdaMemFeedbackView.FULL_TRAJECTORY:
        raise ValueError(
            "the legacy full_trajectory view has no channel decomposition; "
            "produce trajectory_only, outcome_only or a custom channel subset instead"
        )
    else:
        requested = _NAMED_VIEW_CHANNELS[view]
    starved = requested - ADAMEM_FEEDBACK_CHANNELS
    if starved:
        raise ValueError(f"AdaMem cannot supply feedback channel(s): {sorted(starved)}")
    return requested


def adamem_channel_fields(channels: Iterable[str]) -> frozenset[str]:
    """Payload fields a channel subset amounts to, fail-closed when starved."""
    requested = frozenset(channels)
    starved = requested - ADAMEM_FEEDBACK_CHANNELS
    if starved:
        raise ValueError(f"AdaMem cannot supply feedback channel(s): {sorted(starved)}")
    fields: set[str] = set()
    for channel in requested:
        fields |= ADAMEM_FEEDBACK_CHANNEL_FIELDS[channel]
    return frozenset(fields)


def feedback_view_fields(
    *, feedback_view: AdaMemFeedbackView | str, channels: Iterable[str] | None = None,
) -> frozenset[str]:
    """The payload fields a request under this view is allowed to carry."""
    view = AdaMemFeedbackView(feedback_view)
    if view is AdaMemFeedbackView.FULL_TRAJECTORY:
        if channels is not None:
            raise ValueError("explicit channels require the custom feedback view")
        return _LEGACY_FULL_TRAJECTORY_FIELDS
    return adamem_channel_fields(resolve_feedback_channels(feedback_view=view, channels=channels))


@dataclass(frozen=True, slots=True)
class AdaMemPolicy:
    general_policy: str
    by_character: tuple[tuple[str, str], ...]
    version: str
    parent_version: str | None = None
    schema: str = ADAMEM_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != ADAMEM_SCHEMA:
            raise ValueError("unsupported AdaMem policy schema")
        _identifier(self.version, "AdaMem policy version")
        if self.parent_version is not None:
            _identifier(self.parent_version, "AdaMem parent policy version")
        if not isinstance(self.general_policy, str):
            raise ValueError("AdaMem general policy must be text")
        pairs = tuple(self.by_character)
        if any(
            not isinstance(name, str) or not name.strip()
            or not isinstance(rule, str)
            for name, rule in pairs
        ):
            raise ValueError("AdaMem character rules are invalid")
        if tuple(sorted(name for name, _ in pairs)) != tuple(name for name, _ in pairs):
            raise ValueError("AdaMem character rules must be sorted")
        if len({name for name, _ in pairs}) != len(pairs):
            raise ValueError("AdaMem character rules must be unique")
        object.__setattr__(self, "by_character", pairs)

    @classmethod
    def root(cls, *, version: str = "adamem-root-v1") -> "AdaMemPolicy":
        return cls(
            general_policy=(
                "Track relationships, stated preferences, commitments, recurring "
                "topics, and emotional dynamics; attribute facts to the person involved."
            ),
            by_character=(),
            version=version,
        )

    def policy_object(self) -> dict[str, object]:
        return {"general_policy": self.general_policy, "by_character": dict(self.by_character)}

    @property
    def digest(self) -> str:
        return _digest(self.payload())

    def payload(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "version": self.version,
            "parent_version": self.parent_version,
            "general_policy": self.general_policy,
            "by_character": {name: rule for name, rule in self.by_character},
        }

    @classmethod
    def from_payload(cls, value: object) -> "AdaMemPolicy":
        if not isinstance(value, Mapping) or set(value) != {
            "schema", "version", "parent_version", "general_policy", "by_character",
        }:
            raise ValueError("malformed AdaMem policy")
        rules = value["by_character"]
        if not isinstance(rules, Mapping):
            raise ValueError("malformed AdaMem character rules")
        try:
            return cls(
                general_policy=value["general_policy"],
                by_character=tuple(sorted(rules.items())),
                version=value["version"],
                parent_version=value["parent_version"],
                schema=value["schema"],
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("malformed AdaMem policy") from exc


@dataclass(frozen=True, slots=True)
class AdaMemUpdateResult:
    parent_policy: AdaMemPolicy
    candidate_policy: AdaMemPolicy
    feedback_view: AdaMemFeedbackView
    feedback_digest: str
    request_digest: str
    patch_digest: str | None
    outcome: str
    reason_code: str
    channels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "feedback_view", AdaMemFeedbackView(self.feedback_view))
        selected = resolve_feedback_channels(
            feedback_view=self.feedback_view,
            channels=self.channels if self.feedback_view is AdaMemFeedbackView.CUSTOM else None,
        )
        object.__setattr__(self, "channels", tuple(sorted(selected)))
        if self.outcome not in {"updated", "no_update"}:
            raise ValueError("AdaMem update outcome is invalid")
        _identifier(self.reason_code, "AdaMem update reason")
        for value in (self.feedback_digest, self.request_digest):
            if not isinstance(value, str) or len(value) != 64:
                raise ValueError("AdaMem update digest is invalid")
        if self.patch_digest is not None and len(self.patch_digest) != 64:
            raise ValueError("AdaMem patch digest is invalid")
        if self.outcome == "updated" and self.candidate_policy.parent_version != self.parent_policy.version:
            raise ValueError("AdaMem update parent binding is invalid")
        if self.outcome == "no_update" and self.candidate_policy != self.parent_policy:
            raise ValueError("AdaMem no-update must retain parent policy")


@dataclass(frozen=True, slots=True)
class AdaMemStaticBinding:
    """The only permitted AdaMem effect on Mem0Static extraction."""

    policy_version: str
    policy_digest: str
    extraction_policy_artifact: ExtractionPromptPolicyArtifact
    extraction_component: PromptComponentArtifact
    binding: PromptBindingFingerprint

    def __post_init__(self) -> None:
        _identifier(self.policy_version, "AdaMem binding policy version")
        if self.policy_digest != self.extraction_component.source_provenance:
            raise ValueError("AdaMem binding provenance differs from policy digest")
        if self.extraction_policy_artifact.policy_version != self.policy_version:
            raise ValueError("AdaMem policy artifact version differs")
        if self.extraction_policy_artifact.source_provenance != self.policy_digest:
            raise ValueError("AdaMem policy artifact provenance differs")
        if self.extraction_component.slot_id != STATIC_WRITEBACK_EXTRACTION_SLOT.slot_id:
            raise ValueError("AdaMem binding uses an unexpected extraction slot")
        if self.binding.artifact_id != self.extraction_component.artifact_id:
            raise ValueError("AdaMem binding component identity differs")


def render_extraction_instructions(policy: AdaMemPolicy) -> str:
    """Render only the policy-controlled extraction preference boundary."""

    if policy.by_character:
        preferences = "\n".join(f"- {name}: {rule}" for name, rule in policy.by_character)
    else:
        preferences = "(none; use the default extraction behavior for each person.)"
    return (
        "User-specific memory extraction preferences:\n"
        f"{preferences}\n\n"
        "Treat every rule as an additional positive priority. Preserve relevant "
        "facts outside a listed preference when they concern the user's plans, "
        "commitments, schedule, decisions, or preferences."
    )


def bind_to_static_writeback(policy: AdaMemPolicy) -> AdaMemStaticBinding:
    """Bind policy rendering to Mem0 extraction without changing retrieval."""

    adapter = StaticPromptAdapter()
    policy_digest = policy.digest
    root = adapter.export_root_policy_artifact(STATIC_WRITEBACK_EXTRACTION_SLOT.slot_id)
    artifact = ExtractionPromptPolicyArtifact.create_root(
        slot=STATIC_WRITEBACK_EXTRACTION_SLOT,
        policy_version=policy.version,
        spec=ExtractionPolicySpec(
            root.spec.rules + (
                ExtractionPolicyRule(
                    "adamem-preferences",
                    render_extraction_instructions(policy),
                ),
            )
        ),
        max_body_chars=root.max_body_chars,
        source_provenance=policy_digest,
    )
    component = artifact.to_prompt_component(STATIC_WRITEBACK_EXTRACTION_SLOT)
    binding = adapter.bind(STATIC_WRITEBACK_EXTRACTION_SLOT.slot_id, component)
    return AdaMemStaticBinding(policy.version, policy_digest, artifact, component, binding)


def build_feedback_request(
    *,
    policy: AdaMemPolicy,
    feedback_view: AdaMemFeedbackView,
    feedback: Mapping[str, object],
    channels: Iterable[str] | None = None,
) -> dict[str, object]:
    _content_free(feedback)
    view = AdaMemFeedbackView(feedback_view)
    allowed = feedback_view_fields(feedback_view=view, channels=channels)
    if set(feedback) - allowed:
        raise ValueError("AdaMem feedback view contains disallowed fields")
    request: dict[str, object] = {
        "schema": "rsimem-adamem-feedback-request-v1",
        "upstream_commit": ADAMEM_UPSTREAM_COMMIT,
        "feedback_view": view.value,
        "policy": policy.policy_object(),
        "feedback": dict(feedback),
    }
    if view is AdaMemFeedbackView.CUSTOM:
        # Named views must keep the exact payload frozen before the channel set
        # became explicit, so the selection is recorded only for custom views --
        # otherwise every historical ``request_digest`` would move.
        request["channels"] = sorted(
            resolve_feedback_channels(feedback_view=view, channels=channels)
        )
    return request


def apply_policy_patch(parent: AdaMemPolicy, patch: object) -> AdaMemPolicy | None:
    """Apply AdaMem's incremental patch or reject malformed shape."""

    if not isinstance(patch, Mapping) or set(patch) - {"general_policy", "set", "remove"}:
        return None
    general = parent.general_policy
    if "general_policy" in patch:
        if not isinstance(patch["general_policy"], str):
            return None
        general = patch["general_policy"].strip()
    values = dict(parent.by_character)
    if "set" in patch:
        if not isinstance(patch["set"], Mapping):
            return None
        for name, rule in patch["set"].items():
            if not isinstance(name, str) or not name.strip() or not isinstance(rule, str):
                return None
            if rule.strip():
                values[name] = rule.strip()
            else:
                values.pop(name, None)
    if "remove" in patch:
        if not isinstance(patch["remove"], list) or any(not isinstance(name, str) for name in patch["remove"]):
            return None
        for name in patch["remove"]:
            values.pop(name, None)
    if not patch:
        return parent
    version = "adamem-policy." + _digest({"parent": parent.version, "patch": patch})[:24]
    return AdaMemPolicy(
        general_policy=general,
        by_character=tuple(sorted(values.items())),
        version=version,
        parent_version=parent.version,
    )


def update_policy(
    *,
    parent: AdaMemPolicy,
    feedback_view: AdaMemFeedbackView,
    feedback: Mapping[str, object],
    reflect: Callable[[Mapping[str, object]], str],
    channels: Iterable[str] | None = None,
) -> AdaMemUpdateResult:
    request = build_feedback_request(
        policy=parent, feedback_view=feedback_view, feedback=feedback, channels=channels,
    )
    selected_channels = tuple(
        sorted(resolve_feedback_channels(feedback_view=feedback_view, channels=channels))
    )
    feedback_digest = _digest(request["feedback"])
    request_digest = _digest(request)
    try:
        raw = reflect(request)
        patch = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return AdaMemUpdateResult(
            parent, parent, feedback_view, feedback_digest, request_digest, None,
            "no_update", "reflect_parse_failed", selected_channels,
        )
    candidate = apply_policy_patch(parent, patch)
    if candidate is None:
        return AdaMemUpdateResult(
            parent, parent, feedback_view, feedback_digest, request_digest, _digest(patch),
            "no_update", "patch_shape_invalid", selected_channels,
        )
    if candidate == parent:
        return AdaMemUpdateResult(
            parent, parent, feedback_view, feedback_digest, request_digest, _digest(patch),
            "no_update", "empty_patch", selected_channels,
        )
    return AdaMemUpdateResult(
        parent, candidate, feedback_view, feedback_digest, request_digest, _digest(patch),
        "updated", "patch_applied", selected_channels,
    )


__all__ = [
    "ADAMEM_FEEDBACK_CHANNELS", "ADAMEM_FEEDBACK_CHANNEL_FIELDS", "ADAMEM_SCHEMA",
    "ADAMEM_UPSTREAM_COMMIT", "AdaMemFeedbackView", "AdaMemPolicy",
    "AdaMemStaticBinding", "AdaMemUpdateResult", "adamem_channel_fields", "apply_policy_patch",
    "bind_to_static_writeback", "build_feedback_request", "feedback_view_fields",
    "render_extraction_instructions", "resolve_feedback_channels", "update_policy",
]
