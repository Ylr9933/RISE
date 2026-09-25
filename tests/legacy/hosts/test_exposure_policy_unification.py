"""Exposure has a behaviour half and an evidence half; this pins them to one policy.

The behaviour half narrows what reaches the model (`hermes_integration`), and the
evidence half records a decision and binds an injection receipt (`hermes_past_bridge`
via `DeterministicExposurePolicy`).  Until this wiring the evidence half always used
the engine's default config, so the recorded `decision_id` could not name the policy
that actually narrowed the exposure.

Two conditions decide whether the wiring is acceptable:

* with no policy installed the decision must be **exactly** the one produced before,
  including its `decision_id` -- which is why `budget_chars` joins the identity only
  when it is used;
* with a policy installed the decision must *name* it, and the budget must be declared
  in the host's own unit rather than smuggled through the token field.
"""

from __future__ import annotations

import pytest

from rsimem.hosts.hermes.hermes_past_bridge import HermesPastBenchBridge
from rsimem.memory import MemoryArtifact, MemoryHit, MemoryKind
from rsimem.memory.exposure_policy import (
    DeterministicExposurePolicy,
    ExposurePolicyConfig,
)
from rsimem.memory.policy_contracts import DecisionAction, ExposureMode
from rsimem.memory.selection_policy import (
    ExposurePolicyBody,
    SelectionPolicies,
    active_selection_policies,
    use_selection_policies,
)

_IDENTITY_VERSION = "fixed.exposure.parent.v1"


def _hit(artifact_id: str, content: str) -> MemoryHit:
    return MemoryHit(
        artifact=MemoryArtifact(
            artifact_id=artifact_id,
            kind=MemoryKind.SEMANTIC,
            content=content,
            namespace="memory",
        ),
        rank=1,
        score=1.0,
        backend="hermes-native-semantic",
    )


def _config(namespace: str = "memory") -> ExposurePolicyConfig:
    # The helper reads only the process-wide policy, so no bridge instance is needed.
    return HermesPastBenchBridge._exposure_config(object(), namespace)


def _decide(config: ExposurePolicyConfig, ids: tuple[str, ...], char_counts=None):
    from rsimem.memory.policy_contracts import TriggerEvent

    event = TriggerEvent.create(
        event_type="memory_exposure",
        source_revision="context.rev.1",
        input_payload={"namespace": "memory", "artifact_ids": list(ids)},
        session_id="session.test",
        task_id="task.test",
        supported=True,
    )
    return DeterministicExposurePolicy(config).decide(
        event, ids, artifact_char_counts=char_counts
    )


# -- the hard condition: no policy is byte-identical ---------------------------


def test_no_policy_returns_the_engines_own_default_config() -> None:
    assert active_selection_policies().is_identity is True
    config = _config()
    assert config.policy_version == _IDENTITY_VERSION
    assert config.max_artifacts is None
    assert config.max_chars is None
    assert config.mode is ExposureMode.EAGER_SYSTEM_PROMPT


def test_the_decision_under_no_policy_is_identical_to_the_previous_path() -> None:
    """The engine default and the hook's default must produce the same decision_id."""

    ids = ("artifact.0", "artifact.1")
    through_hook = _decide(_config(), ids)
    as_before = _decide(ExposurePolicyConfig(), ids)
    assert through_hook.identity_payload == as_before.identity_payload
    assert through_hook.decision_id == as_before.decision_id
    assert through_hook.action is DecisionAction.RUN
    assert through_hook.selected_artifact_ids == ids


def test_an_unused_char_budget_stays_out_of_the_identity() -> None:
    """The mechanism that keeps every existing decision_id where it was."""

    decision = _decide(ExposurePolicyConfig(), ("artifact.0",))
    assert "budget_chars" not in decision.extra_identity_payload
    assert decision.extra_identity_payload["budget_tokens"] is None


def test_an_installed_identity_body_is_indistinguishable_in_the_decision() -> None:
    """Deliberate: installing a body that narrows nothing must not move an id.

    The trade-off is that an installed-but-identity policy leaves no trace in the
    recorded decision.  That is the price of the hard condition, and it is paid on the
    side that matters less: a decision records the policy that *narrowed* the
    exposure, and an identity body narrows nothing.
    """

    with use_selection_policies(
        SelectionPolicies(exposure=ExposurePolicyBody(policy_version="exposure-policy.none"))
    ):
        config = _config()
    assert config.policy_version == _IDENTITY_VERSION
    assert config.max_artifacts is None
    assert config.max_chars is None


# -- with a policy installed, the decision names it ----------------------------


def test_the_policy_version_and_budgets_travel_into_the_config() -> None:
    with use_selection_policies(
        SelectionPolicies(
            exposure=ExposurePolicyBody(
                per_source_quota={"memory": 1},
                max_context_chars=8,
                policy_version="p.tight",
            )
        )
    ):
        config = _config("memory")
        assert config.policy_version == "p.tight"
        assert config.max_artifacts == 1
        assert config.max_chars == 8
        # A source with no quota is untouched rather than silently emptied.
        assert _config("user").max_artifacts is None


def test_the_decision_records_the_char_budget_in_characters() -> None:
    with use_selection_policies(
        SelectionPolicies(
            exposure=ExposurePolicyBody(max_context_chars=8, policy_version="p.tight")
        )
    ):
        decision = _decide(_config(), ("artifact.0", "artifact.1"), char_counts=(4, 4))
    assert decision.budget_chars == 8
    # Never in the token field: the two units must not be conflated.
    assert decision.budget_tokens is None
    assert decision.extra_identity_payload["budget_chars"] == 8
    assert decision.policy_version == "p.tight"


def test_the_char_budget_actually_narrows_the_selection() -> None:
    with use_selection_policies(
        SelectionPolicies(
            exposure=ExposurePolicyBody(max_context_chars=8, policy_version="p.tight")
        )
    ):
        decision = _decide(
            _config(), ("artifact.0", "artifact.1", "artifact.2"), char_counts=(4, 4, 5)
        )
    assert decision.selected_artifact_ids == ("artifact.0", "artifact.1")


def test_a_char_budget_without_counts_is_refused() -> None:
    """Same rule as `truncate_candidates`: a budget that cannot be applied is an error."""

    with use_selection_policies(
        SelectionPolicies(
            exposure=ExposurePolicyBody(max_context_chars=8, policy_version="p.tight")
        )
    ):
        with pytest.raises(ValueError, match="needs per-artifact char counts"):
            _decide(_config(), ("artifact.0",))


def test_a_zero_quota_selects_nothing_and_says_why() -> None:
    with use_selection_policies(
        SelectionPolicies(
            exposure=ExposurePolicyBody(
                per_source_quota={"memory": 0}, policy_version="p.silent"
            )
        )
    ):
        decision = _decide(_config(), ("artifact.0",))
    assert decision.selected_artifact_ids == ()
    assert decision.action is DecisionAction.SKIP
    assert "budget_exhausted" in decision.reason_codes


def test_the_recorded_decision_changes_when_the_policy_does() -> None:
    """Which is the point: the id now names a policy, not the default."""

    ids = ("artifact.0",)
    baseline = _decide(_config(), ids)
    with use_selection_policies(
        SelectionPolicies(
            exposure=ExposurePolicyBody(max_context_chars=4, policy_version="p.tight")
        )
    ):
        narrowed = _decide(_config(), ids, char_counts=(1,))
    assert narrowed.decision_id != baseline.decision_id


def test_the_injection_receipt_binds_the_narrowed_set() -> None:
    with use_selection_policies(
        SelectionPolicies(
            exposure=ExposurePolicyBody(max_context_chars=4, policy_version="p.tight")
        )
    ):
        decision = _decide(_config(), ("artifact.0", "artifact.1"), char_counts=(3, 3))
    receipt = DeterministicExposurePolicy.bind_injection(
        decision, context_revision="context.rev.1", render_fingerprint="f" * 64
    )
    assert receipt.artifact_ids == decision.selected_artifact_ids == ("artifact.0",)
    assert receipt.decision_id == decision.decision_id


# -- per-artifact char costs from the hits -------------------------------------


def test_char_counts_come_from_the_hits_that_were_retrieved() -> None:
    hits = (_hit("artifact.0", "abcd"), _hit("artifact.1", "efghij"))
    assert HermesPastBenchBridge._exposure_char_counts(
        ("artifact.0", "artifact.1"), hits
    ) == (4, 6)


def test_char_counts_are_none_when_they_cannot_be_known() -> None:
    """`None` is passed through so the engine refuses rather than guessing."""

    assert HermesPastBenchBridge._exposure_char_counts(("artifact.0",), None) is None
    assert HermesPastBenchBridge._exposure_char_counts(("artifact.0",), ()) is None
    hits = (_hit("artifact.0", "abcd"),)
    # An observed artifact with no retrieved hit has no known size.
    assert (
        HermesPastBenchBridge._exposure_char_counts(
            ("artifact.0", "artifact.absent"), hits
        )
        is None
    )


def test_the_config_refuses_a_negative_artifact_budget() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        ExposurePolicyConfig(max_artifacts=-1)


def test_the_config_still_refuses_a_non_positive_char_budget() -> None:
    with pytest.raises(ValueError, match="positive integer"):
        ExposurePolicyConfig(max_chars=0)
