"""Deterministic preparation contracts for the AdaMem PAST trajectory baseline.

This module does not execute PAST or grade a task.  It turns one frozen family
manifest into the only admissible causal ordering for an extraction-policy
update: prefix writes under P_n, then update/abstain, then later writes and
N+1 evaluation under P_n+1.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from rsimem.memory_systems.adamem.adapter import (
    AdaMemFeedbackView,
    AdaMemPolicy,
    AdaMemUpdateResult,
    resolve_feedback_channels,
)


SCHEMA = "rsimem-adamem-runtime-v1"
_FORBIDDEN_KEYS = {
    "answer", "gold_answer", "golden_feedback", "grader", "judge",
    "official_score", "score", "hidden_answer", "reference_answer",
    "future_evaluation", "task_score",
}


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _channel_digest(channels: Iterable[str]) -> str:
    return _digest(list(sorted(set(channels))))


def _require_identifier(value: object, name: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError(f"{name} must be non-empty text")
    return value


def _assert_content_safe(value: object) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in _FORBIDDEN_KEYS:
                raise ValueError(f"pure-process feedback contains forbidden field: {normalized}")
            _assert_content_safe(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _assert_content_safe(child)


@dataclass(frozen=True, slots=True)
class AdaMemTrajectorySplit:
    """A frozen PAST family split with a post-update extraction opportunity."""

    family_id: str
    source_digest: str
    cutover_label: str
    prefix_episodes: tuple[dict[str, object], ...]
    suffix_episodes: tuple[dict[str, object], ...]
    require_post_update_learning: bool = True

    def __post_init__(self) -> None:
        _require_identifier(self.family_id, "AdaMem family ID")
        _require_identifier(self.cutover_label, "AdaMem cutover label")
        if len(self.source_digest) != 64:
            raise ValueError("AdaMem source digest is invalid")
        if not self.prefix_episodes or not self.suffix_episodes:
            raise ValueError("AdaMem trajectory split requires prefix and suffix episodes")
        if self.require_post_update_learning and not any(item.get("bucket") == "learn" for item in self.suffix_episodes):
            raise ValueError("AdaMem suffix needs a post-update learning episode")
        if not any(item.get("bucket") == "evaluation" for item in self.suffix_episodes):
            raise ValueError("AdaMem suffix needs an N+1 evaluation episode")

    @property
    def split_id(self) -> str:
        return "adamem-split." + _digest(self.payload())[:40]

    def payload(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "family_id": self.family_id,
            "source_digest": self.source_digest,
            "cutover_label": self.cutover_label,
            "require_post_update_learning": self.require_post_update_learning,
            "prefix_episodes": list(self.prefix_episodes),
            "suffix_episodes": list(self.suffix_episodes),
        }


def split_family_manifest(
    source: Mapping[str, object], *, cutover_label: str,
    require_post_update_learning: bool = True,
) -> AdaMemTrajectorySplit:
    """Split after an explicit prefix episode; never infer a causal cutover."""

    episodes = source.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        raise ValueError("PAST sequence requires episodes")
    copied = tuple(copy.deepcopy(item) for item in episodes)
    if any(not isinstance(item, dict) for item in copied):
        raise ValueError("PAST sequence episode is invalid")
    matches = [index for index, item in enumerate(copied) if item.get("label") == cutover_label]
    if len(matches) != 1:
        raise ValueError("AdaMem cutover label must identify one episode")
    index = matches[0]
    if copied[index].get("bucket") != "learn":
        raise ValueError("AdaMem cutover must end on a learning episode")
    family_ids = {item.get("family_id") for item in copied}
    if len(family_ids) != 1 or not isinstance(next(iter(family_ids)), str):
        raise ValueError("AdaMem sequence must contain one family")
    # Controls neither create the train feedback nor define matched N+1.
    suffix = tuple(item for item in copied[index + 1:] if item.get("bucket") in {"learn", "evaluation"})
    return AdaMemTrajectorySplit(
        family_id=next(iter(family_ids)), source_digest=_digest(source),
        cutover_label=cutover_label, prefix_episodes=copied[:index + 1], suffix_episodes=suffix,
        require_post_update_learning=require_post_update_learning,
    )


def materialize_phase_manifest(
    source: Mapping[str, object], *, split: AdaMemTrajectorySplit, phase: str,
    initial_home_fixture_dir: str = "",
) -> dict[str, object]:
    """Create a PAST manifest with exactly the frozen phase episodes."""

    if _digest(source) != split.source_digest:
        raise ValueError("AdaMem source manifest differs from split")
    if phase not in {"prefix", "suffix"}:
        raise ValueError("AdaMem phase is invalid")
    document = copy.deepcopy(dict(source))
    hermes = document.get("hermes")
    if isinstance(hermes, dict):
        # Keep Luna tool requests compatible with the OpenAI-compatible chat
        # endpoint across all AdaMem phases and feedback conditions.
        hermes["reasoning_effort"] = "none"
    episodes = split.prefix_episodes if phase == "prefix" else split.suffix_episodes
    document["episodes"] = [copy.deepcopy(item) for item in episodes]
    for episode in document["episodes"]:
        if isinstance(episode, dict):
            # Formal trajectories own their full state; never import a shared
            # cold result from a different replicate/condition.
            episode["shared_cold_run"] = False
    document["name"] = f"{source.get('name', split.family_id)}_adamem_{phase}"
    if phase == "suffix":
        if not initial_home_fixture_dir:
            raise ValueError("AdaMem suffix requires isolated prefix state")
        first = document["episodes"][0]
        if not isinstance(first, dict):
            raise ValueError("AdaMem suffix episode is invalid")
        first["initial_home_fixture_dir"] = initial_home_fixture_dir
        # Prefix state is copied into the suffix process, but PAST's in-memory
        # history-anchor map is process-local.  Continue from that copied state
        # instead of attempting to resolve an anchor that cannot exist here.
        for episode in document["episodes"]:
            if isinstance(episode, dict) and episode.get("history_mode") == "from_anchor":
                episode["history_mode"] = "continue"
                episode["history_load_anchor"] = ""
    return document


def materialize_static_manifest(source: Mapping[str, object]) -> dict[str, object]:
    """Materialize the full original family for the no-update B0 condition."""
    document = copy.deepcopy(dict(source))
    episodes = document.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        raise ValueError("static manifest requires episodes")
    hermes = document.get("hermes")
    if isinstance(hermes, dict):
        hermes["reasoning_effort"] = "none"
    for episode in episodes:
        if not isinstance(episode, dict):
            raise ValueError("static manifest episode is invalid")
        episode["shared_cold_run"] = False
    document["name"] = f"{source.get('name', 'family')}_adamem_static"
    return document


def _graded_outcomes(trace_paths: Sequence[Path]) -> list[dict[str, object]]:
    """Read only the terminal verdict of each graded episode.

    The probe deliberately keeps just the task identity and the pass/fail bit.
    The grader's own per-dimension numbers and any free-text failure detail stay
    out: an outcome-only arm must not smuggle grader internals through a field
    name the key-based content guard does not list.
    """
    outcomes: list[dict[str, object]] = []
    for path in trace_paths:
        for raw in path.read_text(encoding="utf-8").splitlines():
            event = json.loads(raw)
            if not isinstance(event, Mapping) or event.get("type") != "grading_result":
                continue
            passed = event.get("passed")
            if not isinstance(passed, bool):
                raise ValueError("grading result must declare a boolean pass verdict")
            task_id = event.get("task_id")
            if not isinstance(task_id, str) or not task_id:
                raise ValueError("grading result must carry a task identity")
            outcomes.append({"task_id": task_id, "passed": passed})
    if not outcomes:
        raise ValueError("outcome-only feedback requires at least one graded episode")
    return outcomes


def build_outcome_only_feedback(*, trace_paths: Sequence[Path]) -> dict[str, object]:
    """Terminal outcome only -- the F1 rung of the feedback ladder."""
    outcomes = _graded_outcomes(trace_paths)
    passed = sum(1 for item in outcomes if item["passed"])
    result: dict[str, object] = {
        "terminal_outcome": {
            "graded_episode_count": len(outcomes),
            "passed_count": passed,
            "failed_count": len(outcomes) - passed,
            "outcomes": outcomes,
        }
    }
    _assert_content_safe(result)
    return result


def _trajectory_feedback(trace_paths: Sequence[Path]) -> dict[str, object]:
    """Model-visible task execution, with the grader's verdict held back."""
    messages: list[dict[str, object]] = []
    tool_calls: list[dict[str, object]] = []
    visible_output: list[str] = []
    for path in trace_paths:
        for raw in path.read_text(encoding="utf-8").splitlines():
            event = json.loads(raw)
            if not isinstance(event, Mapping):
                raise ValueError("trace event must be an object")
            event_type = event.get("type")
            if event_type == "grading_result":
                continue
            if event_type == "message":
                message = event.get("message")
                if not isinstance(message, Mapping):
                    raise ValueError("trace message is invalid")
                role = message.get("role")
                content = message.get("content")
                if role not in {"user", "assistant", "tool"} or not isinstance(content, list):
                    raise ValueError("trace message is invalid")
                record = {"role": role, "content": copy.deepcopy(content)}
                messages.append(record)
                if role == "assistant":
                    visible_output.extend(
                        str(part["text"]) for part in content
                        if isinstance(part, Mapping) and part.get("type") == "text"
                        and isinstance(part.get("text"), str)
                    )
            elif event_type in {"runtime_request", "runtime_response"}:
                payload = event.get("payload")
                if not isinstance(payload, Mapping):
                    raise ValueError("runtime tool event is invalid")
                tool_calls.append({"type": event_type, "payload": copy.deepcopy(payload)})
    return {
        "messages": messages,
        "tool_calls": tool_calls,
        "visible_output": visible_output,
    }


def build_pure_process_feedback(
    *,
    feedback_view: AdaMemFeedbackView,
    trace_paths: Sequence[Path],
    channels: Iterable[str] | None = None,
) -> dict[str, object]:
    """Collect the feedback an updater receives for one view or channel subset.

    ``TRAJECTORY_ONLY`` yields only the model-visible task execution: RSIMem
    instrumentation (memory operations, hook events, state summaries) is
    deliberately excluded, so that narrowing the input stays the single variable
    under test.  ``OUTCOME_ONLY`` is its counterpart on the feedback ladder --
    the same episodes reduced to pass/fail identity and nothing about behaviour.

    ``CUSTOM`` is the primitive form: the caller names the channels, and exactly
    those are produced -- so a leave-one-out arm can drop one channel without
    also dragging its neighbours along.  A channel this adapter cannot supply
    fails closed rather than yielding a thinner payload under the same name.

    PAST's grader appends a ``grading_result`` event to the same trace.  The
    trajectory channel skips it before any feedback object is constructed; the
    outcome channel consumes nothing else.
    """

    selected = resolve_feedback_channels(feedback_view=feedback_view, channels=channels)
    result: dict[str, object] = {}
    if "terminal_outcome" in selected:
        result.update(build_outcome_only_feedback(trace_paths=trace_paths))
    if "trajectory" in selected:
        result.update(_trajectory_feedback(trace_paths))
    _assert_content_safe(result)
    return result


@dataclass(frozen=True, slots=True)
class AdaMemPolicyReceipt:
    split_id: str
    feedback_view: AdaMemFeedbackView | None
    parent_policy_version: str
    candidate_policy_version: str
    request_digest: str | None
    patch_digest: str | None
    outcome: str
    reason_code: str
    activation: str
    feedback_channels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_identifier(self.split_id, "AdaMem split ID")
        _require_identifier(self.parent_policy_version, "AdaMem parent policy version")
        _require_identifier(self.candidate_policy_version, "AdaMem candidate policy version")
        if self.feedback_view is not None:
            object.__setattr__(self, "feedback_view", AdaMemFeedbackView(self.feedback_view))
        selected = resolve_feedback_channels(
            feedback_view=self.feedback_view,
            channels=self.feedback_channels if self.feedback_view is AdaMemFeedbackView.CUSTOM else None,
        ) if self.feedback_view is not None else frozenset(self.feedback_channels)
        object.__setattr__(self, "feedback_channels", tuple(sorted(selected)))
        if self.outcome not in {"updated", "no_update", "static"}:
            raise ValueError("AdaMem policy receipt outcome is invalid")
        if self.activation not in {"activated", "retained"}:
            raise ValueError("AdaMem policy receipt activation is invalid")

    @classmethod
    def from_update(cls, *, split: AdaMemTrajectorySplit, result: AdaMemUpdateResult) -> "AdaMemPolicyReceipt":
        return cls(
            split_id=split.split_id, feedback_view=result.feedback_view,
            parent_policy_version=result.parent_policy.version,
            candidate_policy_version=result.candidate_policy.version,
            request_digest=result.request_digest, patch_digest=result.patch_digest,
            outcome=result.outcome, reason_code=result.reason_code,
            activation="activated" if result.outcome == "updated" else "retained",
            feedback_channels=result.channels,
        )

    @classmethod
    def static(
        cls, *, split: AdaMemTrajectorySplit, policy: AdaMemPolicy,
        feedback_channels: Iterable[str] = (),
    ) -> "AdaMemPolicyReceipt":
        return cls(
            split.split_id, None, policy.version, policy.version, None, None,
            "static", "updater_disabled", "retained", tuple(feedback_channels),
        )

    # There is deliberately no ``not_applicable`` receipt here.  AdaMem has no
    # capability-based reason to abstain, so the only way this experiment could
    # produce one is by reading benchmark-declared task metadata
    # (``expected_persistence_signal``) and suppressing the update because the
    # family "was not designed" for semantic memory.  That is an intervention on
    # the method's output decision, which the framework must never make: RSIMem
    # narrows what a method can *see*, not what it is allowed to *do*.
    # Measured on the frozen 26-family set, that gate cost -0.0171 while the
    # families it skipped carried essentially all of the method's benefit.

    def payload(self) -> dict[str, object]:
        return {
            "schema": SCHEMA, "split_id": self.split_id,
            "feedback_view": self.feedback_view.value if self.feedback_view else None,
            "parent_policy_version": self.parent_policy_version,
            "candidate_policy_version": self.candidate_policy_version,
            "request_digest": self.request_digest, "patch_digest": self.patch_digest,
            "outcome": self.outcome, "reason_code": self.reason_code,
            "activation": self.activation,
            "feedback_channels": list(self.feedback_channels),
            "feedback_channel_digest": _channel_digest(self.feedback_channels),
        }

    @classmethod
    def from_payload(cls, value: object) -> "AdaMemPolicyReceipt":
        """Read back a receipt this class wrote, for a run that consumes another's update.

        A borrowed trajectory supplies the prefix state and the policy outcome.  The run
        that borrows it did not perform the update, so it has no receipt of its own and
        must not invent one; reading the original keeps the provenance honest -- the
        receipt still describes the update that actually happened, once.
        """

        if value is None:
            raise ValueError("AdaMem policy receipt is missing")
        if not isinstance(value, Mapping):
            raise TypeError("AdaMem policy receipt must be an object")
        view = value.get("feedback_view")
        request_digest = value.get("request_digest")
        patch_digest = value.get("patch_digest")
        return cls(
            split_id=str(value["split_id"]),
            feedback_view=AdaMemFeedbackView(view) if view is not None else None,
            parent_policy_version=str(value["parent_policy_version"]),
            candidate_policy_version=str(value["candidate_policy_version"]),
            request_digest=request_digest if isinstance(request_digest, str) else None,
            patch_digest=patch_digest if isinstance(patch_digest, str) else None,
            outcome=str(value["outcome"]),
            reason_code=str(value["reason_code"]),
            activation=str(value["activation"]),
            feedback_channels=tuple(value.get("feedback_channels") or ()),
        )


__all__ = [
    "AdaMemPolicyReceipt", "AdaMemTrajectorySplit", "SCHEMA", "build_outcome_only_feedback",
    "build_pure_process_feedback", "materialize_phase_manifest", "materialize_static_manifest",
    "split_family_manifest",
]
