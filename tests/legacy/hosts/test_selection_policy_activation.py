"""A declared retrieval/exposure policy must actually reach the injection sites.

The hook was built, wired at every site and tested there -- but the only thing that could
*install* a policy was a test.  A run therefore always executed the identity bodies, which
is invisible in a results file: full exposure and a deliberately narrowed one produce
numbers of the same shape, and the difference they are supposed to measure is the one
thing the evidence would not show.

These tests cover the path a real run takes: a payload in the configuration, through the
bridge, to the site.  Three properties matter.

* It arrives -- the narrowed value is what the site computes, not the host's request.
* It is restored -- a second bridge in the same process must not inherit the first one's
  narrowing, or a policy-free run would be recorded as a narrowed one.
* It is refused when malformed -- a misspelled key silently falling back to identity is
  the same failure in the other direction.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from rsimem.hosts.hermes.hermes_integration import (
    HermesEquivalenceProbe,
    _effective_episodic_limit,
    _exposed_indices,
)
from rsimem.hosts.hermes.hermes_integration import HermesExecutionMode, HermesExperimentConfig
from rsimem.hosts.hermes.hermes_past_bridge import HermesPastBenchBridge
from rsimem.memory.selection_policy import (
    SelectionPolicies,
    active_selection_policies,
)
from rsimem.memory_systems.registry import HERMES_NATIVE_BINDING


def _home(path: Path) -> Path:
    memories = path / "memories"
    memories.mkdir(parents=True)
    (memories / "MEMORY.md").write_text("Prefers short answers.", encoding="utf-8")
    (path / "skills").mkdir(parents=True, exist_ok=True)
    return path


def _bridge(tmp_path: Path, **kwargs) -> HermesPastBenchBridge:
    return HermesPastBenchBridge(
        _home(tmp_path / "home"),
        HermesExperimentConfig(
            HermesExecutionMode.NATIVE_LEDGER, binding=HERMES_NATIVE_BINDING
        ),
        evidence_path=tmp_path / "artifacts" / "events.jsonl",
        run_id="run-selection-policy",
        trace_id="trace-selection-policy",
        episode_id="episode-selection-policy",
        session_id="session-selection-policy",
        task_id="task-selection-policy",
        experiment_variant="native+ledger",
        **kwargs,
    )


# -- the payload is the run layer's entry point ----------------------------------------


def test_a_declared_payload_parses_into_both_bodies() -> None:
    policies = SelectionPolicies.from_payload(
        {
            "retrieval": {"top_k_episodic": 2, "policy_version": "p.narrow"},
            "exposure": {"per_source_quota": {"episodic": 1}, "policy_version": "e.narrow"},
        }
    )
    assert policies.retrieval.top_k_episodic == 2
    assert policies.retrieval.policy_version == "p.narrow"
    assert policies.exposure.per_source_quota == {"episodic": 1}
    assert policies.is_identity is False
    assert SelectionPolicies.from_payload(policies.payload()) == policies


def test_an_absent_payload_is_the_identity_policy() -> None:
    """The unwired behaviour, reachable from the same entry point."""

    assert SelectionPolicies.from_payload(None).is_identity is True
    assert SelectionPolicies.from_payload({}).is_identity is True


@pytest.mark.parametrize(
    "payload",
    [
        {"retrieval": {"top_k_episodic_typo": 2}},
        {"exposure": {"nonsense": 1}},
        {"unknown_section": {}},
        {"retrieval": 3},
        {"retrieval": {"top_k_episodic": 0}},
    ],
)
def test_a_malformed_payload_is_refused_rather_than_ignored(payload) -> None:
    """Ignoring it would label full exposure as a declared narrowing."""

    with pytest.raises(ValueError):
        SelectionPolicies.from_payload(payload)


# -- and it arrives at the sites -------------------------------------------------------


def test_a_bridge_installs_the_declared_policy_at_the_retrieval_site(tmp_path: Path) -> None:
    assert _effective_episodic_limit(HermesEquivalenceProbe(episodic_query="q", episodic_limit=5)) == 5
    bridge = _bridge(
        tmp_path,
        selection_policies=SelectionPolicies.from_payload(
            {"retrieval": {"top_k_episodic": 2, "policy_version": "p.narrow"}}
        ),
    )
    try:
        assert active_selection_policies().retrieval.policy_version == "p.narrow"
        assert (
            _effective_episodic_limit(HermesEquivalenceProbe(episodic_query="q", episodic_limit=5))
            == 2
        )
    finally:
        bridge.close()


def test_a_bridge_installs_the_declared_policy_at_the_exposure_site(tmp_path: Path) -> None:
    sizes = (10, 10, 10)
    assert _exposed_indices("memory", sizes) == (0, 1, 2)
    bridge = _bridge(
        tmp_path,
        selection_policies=SelectionPolicies.from_payload(
            {"exposure": {"per_source_quota": {"memory": 1}, "policy_version": "e.narrow"}}
        ),
    )
    try:
        assert _exposed_indices("memory", sizes) == (0,)
    finally:
        bridge.close()


def test_a_bridge_without_a_declared_policy_changes_nothing(tmp_path: Path) -> None:
    """The acceptance condition of the original hook: no policy, no difference."""

    bridge = _bridge(tmp_path)
    try:
        assert active_selection_policies().is_identity is True
        assert _exposed_indices("memory", (10, 10, 10)) == (0, 1, 2)
        assert (
            _effective_episodic_limit(HermesEquivalenceProbe(episodic_query="q", episodic_limit=4))
            == 4
        )
    finally:
        bridge.close()


def test_closing_the_bridge_restores_the_identity_policy(tmp_path: Path) -> None:
    """Otherwise the next run in the same process inherits a narrowing it never declared."""

    bridge = _bridge(
        tmp_path,
        selection_policies=SelectionPolicies.from_payload(
            {"exposure": {"per_source_quota": {"memory": 0}, "policy_version": "e.narrow"}}
        ),
    )
    bridge.close()
    assert active_selection_policies().is_identity is True
    assert _exposed_indices("memory", (10, 10, 10)) == (0, 1, 2)


def test_the_declared_policy_is_readable_from_the_bridge_for_evidence(tmp_path: Path) -> None:
    """A results file has to be able to say which policy produced its numbers."""

    declared = SelectionPolicies.from_payload(
        {"retrieval": {"top_k_episodic": 3, "policy_version": "p.narrow"}}
    )
    bridge = _bridge(tmp_path, selection_policies=declared)
    try:
        assert bridge.selection_policies.payload()["retrieval"]["top_k_episodic"] == 3
        assert bridge.selection_policies.payload()["retrieval"]["policy_version"] == "p.narrow"
    finally:
        bridge.close()
