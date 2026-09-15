"""The AdaMem feedback input is a channel subset, not a rung of a ladder.

These tests exist because a necessity matrix (add-one / leave-one-out) is only
measurable if a single channel can be added or removed on its own.  The named
views must keep working, and the two failure modes must stay distinguishable: a
channel the design does not define is a bug, whereas a channel this adapter
cannot supply is information starvation and has to be reported.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping

import pytest

from rsimem.memory_systems.semantic.mem0_flat.adamem_adapter import (
    ADAMEM_FEEDBACK_CHANNELS,
    AdaMemFeedbackView,
    AdaMemPolicy,
    build_feedback_request,
    resolve_feedback_channels,
    update_policy,
)

from experiments.adamem.adamem_runtime import build_pure_process_feedback


def _digest(value: object) -> str:
    """Independent of the adapter's own helper, so the pins also fix the encoding."""
    canonical = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# Digests frozen before the channel set became explicit.  If either moves, every
# historical run's ``request_digest`` moved with it -- so these are the guard on
# the main experiment's input identity, not a style assertion.
_FROZEN_TRAJECTORY_REQUEST_DIGEST = (
    "278d246ec42f4f400c44d5981a5c778860c8b6ac70dfe36218c90eeb58e2d833"
)
_FROZEN_OUTCOME_REQUEST_DIGEST = (
    "f11560913c56c558e0e19d0302fd185798d22e305a7d077b5d6bbaf1eed006df"
)

_TRAJECTORY_FEEDBACK = {
    "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}],
    "tool_calls": [],
    "visible_output": ["hi"],
}
_OUTCOME_FEEDBACK = {
    "terminal_outcome": {
        "graded_episode_count": 1, "passed_count": 1, "failed_count": 0,
        "outcomes": [{"task_id": "t", "passed": True}],
    }
}


def _trace(tmp_path: Path) -> Path:
    trace = tmp_path / "trace.jsonl"
    trace.write_text(
        '{"type":"message","message":{"role":"user","content":[{"type":"text","text":"hello"}]}}\n'
        '{"type":"message","message":{"role":"assistant","content":[{"type":"text","text":"visible"}]}}\n'
        '{"type":"runtime_request","payload":{"name":"memory"}}\n'
        '{"type":"grading_result","task_id":"t","passed":true}\n',
        encoding="utf-8",
    )
    return trace


def test_named_views_resolve_to_the_same_channels_as_before() -> None:
    assert resolve_feedback_channels(
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY
    ) == frozenset({"trajectory"})
    assert resolve_feedback_channels(
        feedback_view=AdaMemFeedbackView.OUTCOME_ONLY
    ) == frozenset({"terminal_outcome"})


def test_frozen_request_digests_are_unchanged() -> None:
    root = AdaMemPolicy.root()
    trajectory = build_feedback_request(
        policy=root,
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        feedback=dict(_TRAJECTORY_FEEDBACK),
    )
    outcome = build_feedback_request(
        policy=root,
        feedback_view=AdaMemFeedbackView.OUTCOME_ONLY,
        feedback=dict(_OUTCOME_FEEDBACK),
    )
    # ``request_digest`` is the digest of this request object (see ``update_policy``).
    assert _digest(trajectory) == _FROZEN_TRAJECTORY_REQUEST_DIGEST
    assert _digest(outcome) == _FROZEN_OUTCOME_REQUEST_DIGEST
    # Named views must not gain the channel-selection key: that would move them.
    assert "channels" not in trajectory and "channels" not in outcome


def test_a_custom_subset_may_skip_trajectory() -> None:
    root = AdaMemPolicy.root()
    request = build_feedback_request(
        policy=root,
        feedback_view=AdaMemFeedbackView.CUSTOM,
        feedback=dict(_OUTCOME_FEEDBACK),
        channels={"terminal_outcome"},
    )
    assert request["feedback_view"] == "custom"
    assert request["channels"] == ["terminal_outcome"]
    # The trajectory fields are not merely absent, they are not permitted.
    with pytest.raises(ValueError, match="disallowed"):
        build_feedback_request(
            policy=root,
            feedback_view=AdaMemFeedbackView.CUSTOM,
            feedback=dict(_TRAJECTORY_FEEDBACK),
            channels={"terminal_outcome"},
        )


def test_add_one_channels_compose() -> None:
    root = AdaMemPolicy.root()
    request = build_feedback_request(
        policy=root,
        feedback_view=AdaMemFeedbackView.CUSTOM,
        feedback={**_OUTCOME_FEEDBACK, **_TRAJECTORY_FEEDBACK},
        channels={"terminal_outcome", "trajectory"},
    )
    assert request["channels"] == ["terminal_outcome", "trajectory"]


def test_channel_selection_is_part_of_the_request_identity() -> None:
    root = AdaMemPolicy.root()
    outcome_only = build_feedback_request(
        policy=root,
        feedback_view=AdaMemFeedbackView.CUSTOM,
        feedback=dict(_OUTCOME_FEEDBACK),
        channels={"terminal_outcome"},
    )
    with_trajectory = build_feedback_request(
        policy=root,
        feedback_view=AdaMemFeedbackView.CUSTOM,
        feedback={**_OUTCOME_FEEDBACK, **_TRAJECTORY_FEEDBACK},
        channels={"terminal_outcome", "trajectory"},
    )
    assert _digest(outcome_only) != _digest(with_trajectory)


def test_custom_view_requires_channels_and_named_views_reject_them() -> None:
    root = AdaMemPolicy.root()
    with pytest.raises(ValueError, match="explicit channel set"):
        build_feedback_request(
            policy=root,
            feedback_view=AdaMemFeedbackView.CUSTOM,
            feedback={},
        )
    with pytest.raises(ValueError, match="require the custom"):
        build_feedback_request(
            policy=root,
            feedback_view=AdaMemFeedbackView.OUTCOME_ONLY,
            feedback=dict(_OUTCOME_FEEDBACK),
            channels={"terminal_outcome"},
        )


def test_undefined_channel_and_unsupplyable_channel_fail_differently() -> None:
    root = AdaMemPolicy.root()
    with pytest.raises(ValueError, match="unsupported feedback channel"):
        build_feedback_request(
            policy=root,
            feedback_view=AdaMemFeedbackView.CUSTOM,
            feedback={},
            channels={"made_up_channel"},
        )
    # ``provenance_joins`` is a legal channel in the design, but the AdaMem path
    # has no producer for it: starvation must be reported, not silently dropped.
    with pytest.raises(ValueError, match="cannot supply"):
        build_feedback_request(
            policy=root,
            feedback_view=AdaMemFeedbackView.CUSTOM,
            feedback={},
            channels={"provenance_joins"},
        )


def test_legacy_view_has_no_channel_decomposition() -> None:
    with pytest.raises(ValueError, match="trajectory_only"):
        resolve_feedback_channels(feedback_view=AdaMemFeedbackView.FULL_TRAJECTORY)


def test_supplyable_channels_are_a_subset_of_the_design_vocabulary() -> None:
    from rsimem.benchmarks.past.adapter_contracts import FEEDBACK_CHANNELS

    assert ADAMEM_FEEDBACK_CHANNELS <= FEEDBACK_CHANNELS


def test_runtime_produces_exactly_the_requested_channels(tmp_path: Path) -> None:
    trace = _trace(tmp_path)

    trajectory = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY, trace_paths=[trace],
    )
    assert set(trajectory) == {"messages", "tool_calls", "visible_output"}

    outcome = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.OUTCOME_ONLY, trace_paths=[trace],
    )
    assert set(outcome) == {"terminal_outcome"}

    both = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.CUSTOM,
        trace_paths=[trace],
        channels={"terminal_outcome", "trajectory"},
    )
    assert set(both) == {"messages", "tool_calls", "visible_output", "terminal_outcome"}

    # Leave-one-out: dropping the trajectory channel must not leave its fields
    # behind under another name.
    left_out = build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.CUSTOM,
        trace_paths=[trace],
        channels={"terminal_outcome"},
    )
    assert set(left_out) == {"terminal_outcome"}


def test_runtime_empty_channel_set_is_the_no_feedback_arm(tmp_path: Path) -> None:
    trace = _trace(tmp_path)
    assert build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.CUSTOM, trace_paths=[trace], channels=set(),
    ) == {}


def test_runtime_outcome_channel_still_requires_a_graded_episode(tmp_path: Path) -> None:
    trace = tmp_path / "trace.jsonl"
    trace.write_text(
        '{"type":"message","message":{"role":"user","content":[{"type":"text","text":"hi"}]}}\n',
        encoding="utf-8",
    )
    # Outcome starvation is reported rather than returning an empty verdict set.
    with pytest.raises(ValueError, match="graded episode"):
        build_pure_process_feedback(
            feedback_view=AdaMemFeedbackView.OUTCOME_ONLY, trace_paths=[trace],
        )
    # The trajectory channel does not depend on the grader having run.
    assert build_pure_process_feedback(
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY, trace_paths=[trace],
    )["visible_output"] == []


def test_runtime_legacy_view_is_still_read_only(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="trajectory_only"):
        build_pure_process_feedback(
            feedback_view=AdaMemFeedbackView.FULL_TRAJECTORY, trace_paths=[_trace(tmp_path)],
        )


def test_update_policy_threads_the_channel_subset() -> None:
    root = AdaMemPolicy.root()
    seen: list[Mapping[str, object]] = []

    def reflect(request: Mapping[str, object]) -> str:
        seen.append(request)
        return '{"set":{"Ava":"Capture Ava\'s commitments."}}'

    result = update_policy(
        parent=root,
        feedback_view=AdaMemFeedbackView.CUSTOM,
        feedback=dict(_OUTCOME_FEEDBACK),
        channels={"terminal_outcome"},
        reflect=reflect,
    )
    assert result.outcome == "updated"
    assert seen[0]["channels"] == ["terminal_outcome"]
    assert "messages" not in str(seen[0]["feedback"])


def test_update_policy_named_view_request_is_unchanged() -> None:
    root = AdaMemPolicy.root()
    seen: list[Mapping[str, object]] = []

    def reflect(request: Mapping[str, object]) -> str:
        seen.append(request)
        return "{}"

    result = update_policy(
        parent=root,
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        feedback=dict(_TRAJECTORY_FEEDBACK),
        reflect=reflect,
    )
    assert result.request_digest == _FROZEN_TRAJECTORY_REQUEST_DIGEST
    assert _digest(seen[0]) == _FROZEN_TRAJECTORY_REQUEST_DIGEST
