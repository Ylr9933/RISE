"""The feedback primitive is a channel set, not a ladder position.

``F0``–``F5`` name six common combinations; a method may be handed *any* subset of
:data:`FEEDBACK_CHANNELS`.  These tests pin both halves:

* the named levels keep behaving exactly as before (frozen artifacts depend on it);
* an explicit subset is expressible, and starvation is decided by **set
  containment** rather than ladder index.

The last point is not cosmetic.  If a method that needs exactly
``{terminal_outcome, provenance_joins}`` were forced to declare the smallest
named level containing them (``F4``), a leave-one-out run that removes
``trajectory`` would report ``trajectory`` as necessary -- a channel the method
never used.  Bare-channel declarations exist so necessity measurements do not
inherit that artifact.
"""

from __future__ import annotations

import pytest

from rsimem.benchmarks.past.adapter_contracts import (
    FEEDBACK_CHANNELS,
    FeedbackCondition,
    FeedbackView,
    channel_starvation,
    named_feedback_channels,
    required_channel_set,
)

CUTOFF = "2026-09-02T00:00:00Z"

NAMED = {
    "F0": frozenset(),
    "F1": frozenset({"terminal_outcome"}),
    "F2": frozenset({"terminal_outcome", "trajectory"}),
    "F3": frozenset({"terminal_outcome", "trajectory", "canonical_events"}),
    "F4": frozenset({"terminal_outcome", "trajectory", "canonical_events", "provenance_joins"}),
    "F5": frozenset({
        "terminal_outcome", "trajectory", "canonical_events",
        "provenance_joins", "counterfactual_replay",
    }),
}


def test_named_levels_are_unchanged() -> None:
    """Backward compatibility: the six names mean exactly what they always did."""
    for name, expected in NAMED.items():
        view = FeedbackView(FeedbackCondition(name), CUTOFF)
        assert view.channel_set == expected, name
        assert named_feedback_channels(name) == expected, name


def test_ladder_is_not_the_primitive() -> None:
    """The two process/cost channels sit outside every named level on purpose."""
    assert "update_process_memory" in FEEDBACK_CHANNELS
    assert "resource_telemetry" in FEEDBACK_CHANNELS
    covered = frozenset().union(*NAMED.values())
    assert {"update_process_memory", "resource_telemetry"}.isdisjoint(covered)


def test_an_arbitrary_subset_is_expressible() -> None:
    """The case the ladder cannot express: provenance without trajectory."""
    view = FeedbackView(
        FeedbackCondition.CUSTOM, CUTOFF,
        {"terminal_outcome": "completed", "provenance_joins": {"a": 1}},
        channels=frozenset({"terminal_outcome", "provenance_joins"}),
    )
    assert view.channel_set == frozenset({"terminal_outcome", "provenance_joins"})
    assert "trajectory" not in view.channel_set


def test_custom_condition_requires_channels_and_vice_versa() -> None:
    with pytest.raises(ValueError, match="requires an explicit channel set"):
        FeedbackView(FeedbackCondition.CUSTOM, CUTOFF)
    with pytest.raises(ValueError, match="require the custom condition"):
        FeedbackView(
            FeedbackCondition.F2, CUTOFF, channels=frozenset({"terminal_outcome"})
        )


def test_unknown_channel_is_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported feedback channel"):
        FeedbackView(
            FeedbackCondition.CUSTOM, CUTOFF, channels=frozenset({"secret_channel"})
        )


def test_values_still_have_to_stay_inside_the_selected_channels() -> None:
    with pytest.raises(ValueError, match="not allowed"):
        FeedbackView(
            FeedbackCondition.CUSTOM, CUTOFF,
            {"trajectory": {"event": "hidden"}},
            channels=frozenset({"terminal_outcome"}),
        )


def test_starvation_is_set_containment_not_ladder_position() -> None:
    # a named requirement is the union of its channels
    assert channel_starvation(required=("F3",), supplied=NAMED["F2"]) == frozenset(
        {"canonical_events"}
    )
    # satisfying a named requirement without wearing the name is fine
    assert channel_starvation(
        required=("F3",),
        supplied={"terminal_outcome", "canonical_events", "trajectory"},
    ) == frozenset()


def test_bare_channels_avoid_the_false_necessity_artifact() -> None:
    """The regression this whole change exists for."""
    needed = ("terminal_outcome", "provenance_joins")
    assert required_channel_set(needed) == frozenset(needed)
    # removing trajectory must NOT starve a method that never asked for it
    assert channel_starvation(
        required=needed,
        supplied={"terminal_outcome", "provenance_joins", "canonical_events"},
    ) == frozenset()
    # ...whereas declaring the enclosing level would have
    assert channel_starvation(
        required=("F4",),
        supplied={"terminal_outcome", "provenance_joins", "canonical_events"},
    ) == frozenset({"trajectory"})


def test_required_channel_set_accepts_levels_and_channels_together() -> None:
    assert required_channel_set(("F1", "provenance_joins")) == frozenset(
        {"terminal_outcome", "provenance_joins"}
    )
    with pytest.raises(ValueError, match="unknown feedback level or channel"):
        required_channel_set(("F9",))


def test_value_digest_is_frozen_for_named_levels() -> None:
    """Pinned: artifacts frozen before the channel set existed must not move.

    ``value_digest`` is a function of ``(condition name, values)`` only.  If this
    value ever changes, every frozen feedback request is invalidated.
    """
    view = FeedbackView(
        FeedbackCondition.F1, CUTOFF, {"terminal_outcome": "completed"}
    )
    assert view.value_digest == (
        "332773260991469fb44c2055610cd44ef15edbec3d8d29612b003627664b0654"
    )


def test_channel_digest_tracks_the_selection_that_value_digest_ignores() -> None:
    """The selection gets its own digest rather than perturbing the frozen one."""
    values = {"terminal_outcome": "completed"}
    left = FeedbackView(
        FeedbackCondition.CUSTOM, CUTOFF, values,
        channels=frozenset({"terminal_outcome"}),
    )
    right = FeedbackView(
        FeedbackCondition.CUSTOM, CUTOFF, values,
        channels=frozenset({"terminal_outcome", "resource_telemetry"}),
    )
    assert left.value_digest == right.value_digest
    assert left.channel_digest != right.channel_digest
