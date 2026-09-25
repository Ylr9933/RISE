from __future__ import annotations

import pytest

from experiments.adamem.feedback_channel_matrix import build_feedback_channel_matrix


def test_matrix_has_stable_add_one_and_leave_one_out_arms() -> None:
    matrix = build_feedback_channel_matrix(channels={"trajectory", "terminal_outcome", "canonical_events"})
    assert matrix["full_channels"] == ["canonical_events", "terminal_outcome", "trajectory"]
    assert [item["channels"] for item in matrix["add_one"]] == [
        ["canonical_events"], ["terminal_outcome"], ["trajectory"],
    ]
    assert [item["omitted_channel"] for item in matrix["leave_one_out"]] == [
        "canonical_events", "terminal_outcome", "trajectory",
    ]
    assert matrix["leave_one_out"][1]["channels"] == ["canonical_events", "trajectory"]


def test_matrix_rejects_unknown_channels() -> None:
    with pytest.raises(ValueError, match="unknown feedback channel"):
        build_feedback_channel_matrix(channels={"not-a-channel"})
