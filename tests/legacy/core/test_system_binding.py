"""The injection seam: what a binding accepts, and what it refuses.

``MemorySystemBinding`` is the single object that carries a memory system across the slot
boundary, so its validation is the only thing standing between a run and a mislabelled
one.  A binding that silently accepted a non-callable factory would fail much later, in
the middle of a run, with an error that says nothing about the injection; one that
accepted an empty system id would put an unattributable name into every evidence record
the run writes.
"""

from __future__ import annotations

import pytest

from rsimem.memory.artifact_identity import content_artifact_id, opaque_artifact_id
from rsimem.memory.runtime import MemoryBackendRegistry
from rsimem.memory.system_binding import MemorySystemBinding


def _factory(home):
    return MemoryBackendRegistry()


def test_a_binding_carries_a_name_and_a_factory() -> None:
    binding = MemorySystemBinding("hermes_native", _factory)
    assert binding.system_id == "hermes_native"
    assert binding.registry_factory is _factory


def test_a_binding_may_carry_a_policy_binder() -> None:
    """Optional: only a run configured with a policy artifact needs one."""

    def bind(payload):
        return {"bound": payload}

    binding = MemorySystemBinding("adamem", _factory, policy_binder=bind)
    assert binding.policy_binder({"schema": "x"}) == {"bound": {"schema": "x"}}
    assert MemorySystemBinding("plain", _factory).policy_binder is None


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"system_id": ""}, "non-empty string"),
        ({"system_id": "   "}, "non-empty string"),
        ({"system_id": 7}, "non-empty string"),
        ({"registry_factory": "not callable"}, "must be callable"),
        ({"policy_binder": "not callable"}, "must be callable"),
    ],
)
def test_a_malformed_binding_is_refused_at_construction(kwargs, message) -> None:
    """Fail where the mistake is made, not inside a run."""

    fields = {"system_id": "x", "registry_factory": _factory, **kwargs}
    with pytest.raises((TypeError, ValueError), match=message):
        MemorySystemBinding(**fields)


def test_the_binding_is_frozen_so_a_run_cannot_repoint_it_halfway() -> None:
    binding = MemorySystemBinding("hermes_native", _factory)
    with pytest.raises(Exception):
        binding.system_id = "other"  # type: ignore[misc]


# -- content identities ----------------------------------------------------------------


def test_an_identity_is_stable_and_prefix_scoped() -> None:
    first = content_artifact_id("hermes-semantic", "memory", "Prefers short answers.")
    again = content_artifact_id("hermes-semantic", "memory", "Prefers short answers.")
    other_prefix = content_artifact_id("other", "memory", "Prefers short answers.")
    other_namespace = content_artifact_id("hermes-semantic", "user", "Prefers short answers.")
    assert first == again
    assert len({first, other_prefix, other_namespace}) == 3
    assert first.startswith("hermes-semantic:")


def test_the_namespace_and_content_cannot_be_confused_with_one_another() -> None:
    """A printable separator would let ``("a", "b\\nc")`` collide with ``("a\\nb", "c")``."""

    assert content_artifact_id("p", "a", "b\nc") != content_artifact_id("p", "a\nb", "c")


def test_the_digest_is_truncated_to_the_documented_width() -> None:
    from rsimem.memory.artifact_identity import DIGEST_CHARS

    value = content_artifact_id("hermes-semantic", "memory", "x")
    assert len(value.split(":", 1)[1]) == DIGEST_CHARS


@pytest.mark.parametrize("prefix", ["", "   "])
def test_an_empty_prefix_is_refused(prefix: str) -> None:
    with pytest.raises(ValueError, match="non-empty string"):
        opaque_artifact_id(prefix, "value")


def test_non_string_identity_input_is_refused() -> None:
    with pytest.raises(TypeError, match="string namespace and content"):
        content_artifact_id("p", b"bytes", "content")
