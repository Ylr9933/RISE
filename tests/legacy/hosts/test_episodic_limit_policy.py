"""The episodic retrieval limit is the first site wired to the retrieval policy.

It was chosen first because the knob already existed: the probe's episodic_limit goes
straight into the SQL LIMIT, so driving it from the policy changes what is retrieved
rather than only what the evidence claims.  The hard condition is that with no policy
installed the limit is the probe's own, so an unwired run is unchanged byte for byte.
"""

from __future__ import annotations

from pathlib import Path

from _paths import REPOSITORY_ROOT

import pytest

from rsimem.hosts.hermes.hermes_integration import (
    HermesEquivalenceProbe,
    _effective_episodic_limit,
)
from rsimem.memory.selection_policy import (
    IDENTITY_RETRIEVAL_POLICY,
    RetrievalPolicyBody,
    SelectionPolicies,
    active_selection_policies,
    use_selection_policies,
)


def _probe(limit: int = 5) -> HermesEquivalenceProbe:
    return HermesEquivalenceProbe(episodic_query="query.one", episodic_limit=limit)


def test_no_policy_leaves_the_hosts_limit_alone() -> None:
    assert active_selection_policies().is_identity is True
    assert _effective_episodic_limit(_probe(5)) == 5
    assert _effective_episodic_limit(_probe(1)) == 1


def test_a_policy_narrows_the_limit() -> None:
    with use_selection_policies(SelectionPolicies(
        retrieval=RetrievalPolicyBody(top_k_episodic=2, policy_version="p.narrow"),
    )):
        assert _effective_episodic_limit(_probe(5)) == 2


def test_a_policy_cannot_widen_beyond_the_hosts_request() -> None:
    """The probe's limit is the host's own request; a policy may not exceed it."""
    with use_selection_policies(SelectionPolicies(
        retrieval=RetrievalPolicyBody(top_k_episodic=50, policy_version="p.wide"),
    )):
        assert _effective_episodic_limit(_probe(3)) == 3


def test_the_identity_body_and_the_default_agree() -> None:
    with use_selection_policies(SelectionPolicies(retrieval=IDENTITY_RETRIEVAL_POLICY)):
        assert _effective_episodic_limit(_probe(5)) == 5


def test_a_non_positive_policy_limit_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="positive integer"):
        RetrievalPolicyBody(top_k_episodic=0)


def test_every_episodic_limit_consumer_goes_through_the_helper() -> None:
    """A bare probe.episodic_limit would silently ignore the policy at that site."""
    source = (
        REPOSITORY_ROOT
        / "src" / "rsimem" / "hosts" / "hermes" / "hermes_integration.py"
    ).read_text(encoding="utf-8")
    bare = [
        line.strip() for line in source.splitlines()
        if "probe.episodic_limit" in line and "_effective_episodic_limit" not in line
        and not line.lstrip().startswith("#")
        and "_capped_retrieval_limit(" not in line
    ]
    assert bare == [], bare


# -- the shared cap, and the agent-facing search -------------------------------


def test_the_shared_cap_narrows_and_never_widens() -> None:
    from rsimem.hosts.hermes.hermes_integration import _capped_retrieval_limit

    assert _capped_retrieval_limit(7) == 7  # identity leaves the request alone
    with use_selection_policies(SelectionPolicies(
        retrieval=RetrievalPolicyBody(top_k_episodic=2),
    )):
        assert _capped_retrieval_limit(7) == 2
    with use_selection_policies(SelectionPolicies(
        retrieval=RetrievalPolicyBody(top_k_episodic=99),
    )):
        assert _capped_retrieval_limit(7) == 7  # cannot claim more than asked


class _RecordingDb:
    """Stands in for Hermes' SessionDB and records what it was asked for."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def search_messages(self, *, query: str, **kwargs: object) -> list[dict[str, object]]:
        self.calls.append({"query": query, **kwargs})
        return []


class _RecordingObserver:
    def __init__(self) -> None:
        self.events: list[object] = []

    def record(self, event: object) -> None:
        self.events.append(event)


def _wrapper() -> tuple[object, _RecordingDb, _RecordingObserver]:
    from rsimem.hosts.hermes.hermes_integration import _ObservedNativeSessionDb

    db, observer = _RecordingDb(), _RecordingObserver()
    return _ObservedNativeSessionDb(db, observer), db, observer


def test_search_messages_caps_the_agents_own_limit() -> None:
    wrapper, db, _ = _wrapper()
    with use_selection_policies(SelectionPolicies(
        retrieval=RetrievalPolicyBody(top_k_episodic=2),
    )):
        wrapper.search_messages(query="q", limit=10)
    assert db.calls == [{"query": "q", "limit": 2}]


def test_search_messages_leaves_the_request_alone_with_no_policy() -> None:
    wrapper, db, _ = _wrapper()
    wrapper.search_messages(query="q", limit=10)
    assert db.calls == [{"query": "q", "limit": 10}]


def test_search_messages_does_not_invent_a_limit_the_caller_omitted() -> None:
    """The store's default is not ours to guess: absent must stay absent."""
    wrapper, db, _ = _wrapper()
    with use_selection_policies(SelectionPolicies(
        retrieval=RetrievalPolicyBody(top_k_episodic=2),
    )):
        wrapper.search_messages(query="q")
    assert db.calls == [{"query": "q"}]
