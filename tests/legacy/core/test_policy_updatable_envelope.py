"""Two families of thin component: observation-only, and policy-updatable.

That split is the point of the retrieval/exposure hook.  Retrieval and exposure make
a decision that is ours to parameterise; organization and use make one that belongs
to the method.  Where we parameterise, the envelope must name the policy in force,
so the decision stays attributable afterwards.
"""

from __future__ import annotations

import pytest

from rsimem.memory.component_policy import (
    ComponentEnvelope,
    ComponentObservationRuntime,
    MemoryComponent,
    MemoryKind,
    reference_thin_component_envelopes,
)
from rsimem.memory.selection_policy import (
    IDENTITY_RETRIEVAL_POLICY,
    ExposurePolicyBody,
    RetrievalPolicyBody,
)


def _envelope(component: MemoryComponent, **over: object) -> ComponentEnvelope:
    base: dict[str, object] = dict(
        component_id=f"component.{component.value}.observation.v1",
        component=component, owner_memory_kind=MemoryKind.SEMANTIC,
        hook=f"rsimem.{component.value}.observation_hook",
        evidence_schema="rsimem-component-observation-v1",
        capability_backend_id=f"rsimem-thin-{component.value}-v1",
        capability_method_id=f"thin-{component.value}",
    )
    base.update(over)
    return ComponentEnvelope(**base)  # type: ignore[arg-type]


def test_only_the_two_updatable_components_carry_a_policy() -> None:
    for envelope in reference_thin_component_envelopes():
        if envelope.component in (MemoryComponent.RETRIEVAL, MemoryComponent.EXPOSURE):
            assert envelope.policy_hook is True
            assert envelope.policy_body is not None
            assert envelope.payload()["policy_body"] is not None
        else:
            assert envelope.policy_hook is False
            assert envelope.policy_body is None


def test_the_gate_opens_for_updatable_and_stays_closed_for_the_rest() -> None:
    for envelope in reference_thin_component_envelopes():
        runtime = ComponentObservationRuntime(envelope)
        if envelope.component in (MemoryComponent.RETRIEVAL, MemoryComponent.EXPOSURE):
            runtime.require_policy_update()  # must not raise
        else:
            with pytest.raises(ValueError, match="observation-only"):
                runtime.require_policy_update()


def test_the_fixtures_carry_the_identity_policy() -> None:
    """Wiring starts from the identity, so an unwired run stays the status quo."""
    for envelope in reference_thin_component_envelopes():
        if envelope.policy_body is not None:
            assert envelope.policy_body.is_identity is True


def test_a_policy_hook_without_a_body_is_refused() -> None:
    for component in (MemoryComponent.RETRIEVAL, MemoryComponent.EXPOSURE):
        with pytest.raises(ValueError, match="requires a policy body"):
            _envelope(component, policy_hook=True)


def test_the_body_must_match_the_component() -> None:
    with pytest.raises(ValueError, match="must be of type RetrievalPolicyBody"):
        _envelope(MemoryComponent.RETRIEVAL, policy_hook=True, policy_body=ExposurePolicyBody())
    with pytest.raises(ValueError, match="must be of type ExposurePolicyBody"):
        _envelope(MemoryComponent.EXPOSURE, policy_hook=True, policy_body=RetrievalPolicyBody())


def test_observation_only_components_refuse_a_body_too() -> None:
    """A body on organization or use is as wrong as a hook: not their decision."""
    for component in (MemoryComponent.ORGANIZATION, MemoryComponent.USE):
        with pytest.raises(ValueError, match="cannot expose a policy hook"):
            _envelope(component, policy_hook=True, policy_body=IDENTITY_RETRIEVAL_POLICY)
        with pytest.raises(ValueError, match="cannot expose a policy hook"):
            _envelope(component, policy_body=IDENTITY_RETRIEVAL_POLICY)
