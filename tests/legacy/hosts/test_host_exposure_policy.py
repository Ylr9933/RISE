"""Step 4: the exposure half of the hook, and the two hard conditions.

The retrieval half is covered next door (`test_episodic_limit_policy.py`).  This file
covers the other half -- what of the selected material actually reaches the model --
and pins the two conditions that make the whole hook trustworthy:

* **no policy is byte-identical to the status quo**, so an unwired run is unchanged;
* **`request_digest` is unchanged**, so controlling the host's surface can never
  quietly change what the method under test is fed.

The five groups below are: selection, evidence truthfulness, byte-identity,
digest invariance, and a structural guard that every injection site stays wired.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from _paths import REPOSITORY_ROOT

import pytest

from rsimem.hosts.hermes.hermes_integration import (
    EXPOSURE_SOURCES,
    _AdapterPromptMemoryStore,
    _exposed_hits,
    _exposed_indices,
    _render_semantic_block,
)
from rsimem.memory import MemoryArtifact, MemoryHit, MemoryKind
from rsimem.memory.selection_policy import (
    ExposurePolicyBody,
    IDENTITY_EXPOSURE_POLICY,
    RetrievalPolicyBody,
    SelectionPolicies,
    active_selection_policies,
    reset_selection_policies,
    set_selection_policies,
    use_selection_policies,
)

_INTEGRATION = (
    REPOSITORY_ROOT
    / "src" / "rsimem" / "hosts" / "hermes" / "hermes_integration.py"
)


def _hit(artifact_id: str, content: str, *, rank: int = 1, score: float | None = 1.0) -> MemoryHit:
    return MemoryHit(
        artifact=MemoryArtifact(
            artifact_id=artifact_id,
            kind=MemoryKind.SEMANTIC,
            content=content,
            namespace="memory",
        ),
        rank=rank,
        score=score,
        backend="hermes-native-semantic",
    )


def _hits(*contents: str) -> tuple[MemoryHit, ...]:
    return tuple(
        _hit(f"artifact.{index}", content, rank=index + 1)
        for index, content in enumerate(contents)
    )


def _exposure(**kwargs: object):
    """Install one exposure body for the duration of a `with` block."""
    return use_selection_policies(
        SelectionPolicies(exposure=ExposurePolicyBody(**kwargs))  # type: ignore[arg-type]
    )


# -- group 1: selection --------------------------------------------------------


def test_no_policy_keeps_every_index_in_the_runtimes_order() -> None:
    assert active_selection_policies().is_identity is True
    assert _exposed_indices("memory", (3, 4, 5)) == (0, 1, 2)
    assert _exposed_hits("memory", _hits("a", "b", "c")) == _hits("a", "b", "c")


def test_an_identity_exposure_body_is_the_default() -> None:
    with use_selection_policies(SelectionPolicies(exposure=IDENTITY_EXPOSURE_POLICY)):
        assert _exposed_indices("memory", (3, 4, 5)) == (0, 1, 2)


def test_a_per_source_quota_caps_one_source_only() -> None:
    with _exposure(per_source_quota={"memory": 2}):
        assert _exposed_indices("memory", (3, 3, 3, 3)) == (0, 1)
        # An unquoted source is untouched rather than silently emptied.
        assert _exposed_indices("user", (3, 3, 3, 3)) == (0, 1, 2, 3)


def test_a_zero_quota_exposes_nothing_without_touching_other_sources() -> None:
    with _exposure(per_source_quota={"skills": 0}):
        assert _exposed_indices("skills", (3, 3)) == ()
        assert _exposed_indices("episodic", (3, 3)) == (0, 1)


def test_the_char_budget_drops_whole_items_that_do_not_fit() -> None:
    with _exposure(max_context_chars=10):
        # 4 + 4 = 8 fits, the third item would make 13, so it is dropped.
        assert _exposed_indices("memory", (4, 4, 5)) == (0, 1)


def test_an_item_larger_than_the_budget_is_skipped_not_admitted() -> None:
    with _exposure(max_context_chars=5):
        assert _exposed_indices("memory", (9, 2, 2)) == (1, 2)


def test_quota_and_budget_compose_and_never_reorder() -> None:
    with _exposure(per_source_quota={"memory": 3}, max_context_chars=10):
        assert _exposed_indices("memory", (4, 4, 4, 4)) == (0, 1)


def test_every_exposure_source_is_named_and_unknown_ones_are_refused() -> None:
    assert EXPOSURE_SOURCES == ("memory", "user", "episodic", "skills")
    with _exposure(per_source_quota={"memory": 1}):
        with pytest.raises(ValueError, match="unknown exposure source"):
            _exposed_indices("not_a_surface", (1,))


def test_a_policy_cannot_widen_past_what_was_selected() -> None:
    with _exposure(per_source_quota={"memory": 99}):
        assert _exposed_indices("memory", (1, 1)) == (0, 1)


# -- group 2: exposure evidence is about what was exposed -----------------------


class _RecordingRuntime:
    """The two runtime calls the prompt store makes, with the events kept."""

    def __init__(self, hits: dict[str, tuple[MemoryHit, ...]]) -> None:
        self._hits = hits
        self.injected: list[tuple[tuple[str, ...], str]] = []

    def query(self, query: object) -> tuple[MemoryHit, ...]:
        return self._hits.get(str(getattr(query, "namespace")), ())

    def mark_injected(self, hits: object, *, surface: str) -> None:
        self.injected.append(
            (tuple(hit.artifact.artifact_id for hit in hits), surface)  # type: ignore[union-attr]
        )


def test_narrowing_false_reports_only_the_artifacts_it_exposed() -> None:
    """Evidence about a withheld artifact would claim an exposure that did not happen."""

    store_hits = {
        "memory": _hits("m0", "m1", "m2"),
        "user": _hits("u0", "u1"),
    }
    runtime = _RecordingRuntime(store_hits)
    store = _AdapterPromptMemoryStore(runtime)  # type: ignore[arg-type]
    with _exposure(per_source_quota={"memory": 2}):
        store.format_for_system_prompt("memory")
        store.format_for_system_prompt("user")
    assert runtime.injected == [
        (("artifact.0", "artifact.1"), "system_prompt"),
        (("artifact.0", "artifact.1"), "system_prompt"),
    ]


def test_a_policy_that_exposes_nothing_returns_no_block_and_injects_nothing() -> None:
    runtime = _RecordingRuntime({"memory": _hits("m0", "m1"), "user": ()})
    store = _AdapterPromptMemoryStore(runtime)  # type: ignore[arg-type]
    with _exposure(per_source_quota={"memory": 0}):
        assert store.format_for_system_prompt("memory") is None
    assert runtime.injected == []


# -- group 3: the hard condition -- no policy is byte-identical ----------------


def test_the_rendered_block_is_byte_identical_without_a_policy() -> None:
    hits = _hits("first note", "second note")
    runtime = _RecordingRuntime({"memory": hits, "user": ()})
    store = _AdapterPromptMemoryStore(runtime)  # type: ignore[arg-type]
    rendered = store.format_for_system_prompt("memory")
    assert rendered == _render_semantic_block(
        "memory", tuple(hit.artifact.content for hit in hits)
    )


def test_the_injected_event_shape_is_unchanged_without_a_policy() -> None:
    hits = _hits("first note", "second note")
    runtime = _RecordingRuntime({"memory": hits, "user": ()})
    store = _AdapterPromptMemoryStore(runtime)  # type: ignore[arg-type]
    store.format_for_system_prompt("memory")
    # One event, every artifact, in the runtime's order -- the pre-hook behaviour.
    assert runtime.injected == [
        (("artifact.0", "artifact.1"), "system_prompt"),
    ]


def test_an_identity_body_under_an_installed_policy_still_changes_nothing() -> None:
    hits = _hits("first note", "second note")
    runtime = _RecordingRuntime({"memory": hits, "user": ()})
    store = _AdapterPromptMemoryStore(runtime)  # type: ignore[arg-type]
    with use_selection_policies(
        SelectionPolicies(
            retrieval=RetrievalPolicyBody(top_k_episodic=1, policy_version="p.narrow"),
            exposure=ExposurePolicyBody(policy_version="p.identity"),
        )
    ):
        rendered = store.format_for_system_prompt("memory")
    assert rendered == _render_semantic_block(
        "memory", tuple(hit.artifact.content for hit in hits)
    )


def test_the_policy_holder_is_restored_even_when_the_body_raises() -> None:
    """A half-applied policy would leak into the next arm of the matrix."""

    before = active_selection_policies()
    with pytest.raises(RuntimeError):
        with use_selection_policies(
            SelectionPolicies(exposure=ExposurePolicyBody(max_context_chars=4))
        ):
            raise RuntimeError("arm failed")
    assert active_selection_policies() == before
    assert active_selection_policies().is_identity is True


# -- group 4: the other hard condition -- request_digest is unchanged ----------


def _digest(value: object) -> str:
    canonical = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_a_host_surface_policy_cannot_move_the_methods_request_digest() -> None:
    """The hook narrows what the *host* shows; it must never edit the method's input."""

    from rsimem.memory_systems.adamem.adapter import (
        AdaMemFeedbackView,
        AdaMemPolicy,
        build_feedback_request,
    )

    root = AdaMemPolicy.root()
    feedback = {
        "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}],
        "tool_calls": [],
        "visible_output": ["hi"],
    }
    baseline = build_feedback_request(
        policy=root,
        feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
        feedback=dict(feedback),
    )
    with use_selection_policies(
        SelectionPolicies(
            retrieval=RetrievalPolicyBody(top_k_episodic=1, policy_version="p.narrow"),
            exposure=ExposurePolicyBody(
                max_context_chars=8, per_source_quota={"memory": 1}, policy_version="p.tight"
            ),
        )
    ):
        under_policy = build_feedback_request(
            policy=root,
            feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY,
            feedback=dict(feedback),
        )
    assert under_policy == baseline
    # The frozen pin from the AdaMem channel work, restated here as the contract.
    assert _digest(under_policy) == (
        "278d246ec42f4f400c44d5981a5c778860c8b6ac70dfe36218c90eeb58e2d833"
    )


def test_the_exposure_policy_is_not_read_by_the_feedback_builder(tmp_path: Path) -> None:
    """A policy installed process-wide must not reach the method's feedback path."""

    from experiments.adamem.adamem_runtime import build_pure_process_feedback
    from rsimem.memory_systems.adamem.adapter import AdaMemFeedbackView

    trace = tmp_path / "exposure_probe.jsonl"
    trace.write_text(
        '{"type":"message","message":{"role":"user","content":[{"type":"text","text":"hi"}]}}\n',
        encoding="utf-8",
    )
    try:
        before = build_pure_process_feedback(
            feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY, trace_paths=(trace,)
        )
        with _exposure(max_context_chars=1):
            after = build_pure_process_feedback(
                feedback_view=AdaMemFeedbackView.TRAJECTORY_ONLY, trace_paths=(trace,)
            )
        assert before == after
    finally:
        trace.unlink(missing_ok=True)


# -- group 5: every injection site stays wired ---------------------------------


def test_every_mark_injected_call_is_reached_through_the_exposure_helper() -> None:
    """A new injection site that bypassed the helper would ignore the policy."""

    source = _INTEGRATION.read_text(encoding="utf-8")
    injected = [line for line in source.splitlines() if "mark_injected(" in line]
    exposed = [line for line in source.splitlines() if "_exposed_hits(" in line]
    # The helper's own definition is the one call site without a matching injection.
    assert len(exposed) - 1 == len(injected) == 7


def test_no_native_reference_surface_is_narrowed() -> None:
    """The native path is the comparison baseline; narrowing it would fake parity."""

    source = _INTEGRATION.read_text(encoding="utf-8")
    assert "_exposed_hits" not in source[source.index("def _native_semantic"):source.index("def _effective_episodic_limit")]


def test_set_and_reset_are_available_for_batch_drivers() -> None:
    selection = SelectionPolicies(exposure=ExposurePolicyBody(max_context_chars=4))
    set_selection_policies(selection)
    try:
        assert active_selection_policies() == selection
    finally:
        reset_selection_policies()
    assert active_selection_policies().is_identity is True
