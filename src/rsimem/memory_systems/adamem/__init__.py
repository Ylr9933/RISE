"""AdaMem as a method under test: its policy state and its native binding."""

from typing import Any, Mapping

from rsimem.memory.system_binding import MemorySystemBinding
from rsimem.memory_systems.registry import HERMES_NATIVE_BINDING

from .adapter import (
    AdaMemFeedbackView,
    AdaMemPolicy,
    bind_to_static_writeback,
    build_feedback_request,
    update_policy,
)
from .native_policy import bind_to_hermes_native


def bind_policy_artifact(payload: Mapping[str, Any]) -> Any:
    """Hydrate an AdaMem policy artifact, as the host's injected binder.

    The host hands over the parsed JSON and takes back an opaque binding; that this
    artifact happens to hold an AdaMem policy is knowledge that stays in this slot.
    """

    return bind_to_static_writeback(AdaMemPolicy.from_payload(payload))


#: AdaMem composes the Hermes-native surfaces -- it adds a policy to their writeback rather
#: than replacing them -- so it shares that registry and adds only the policy binder.
ADAMEM_BINDING = MemorySystemBinding(
    "adamem",
    HERMES_NATIVE_BINDING.registry_factory,
    policy_binder=bind_policy_artifact,
)


__all__ = [
    "ADAMEM_BINDING",
    "AdaMemFeedbackView",
    "AdaMemPolicy",
    "bind_policy_artifact",
    "bind_to_hermes_native",
    "build_feedback_request",
    "update_policy",
]
