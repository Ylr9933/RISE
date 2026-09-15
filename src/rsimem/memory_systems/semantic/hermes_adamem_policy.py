"""AdaMem policy binding for Hermes' native semantic memory-review hook."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .mem0_flat.adamem_adapter import AdaMemPolicy


SCHEMA = "rsimem-hermes-native-adamem-binding-v1"


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class HermesNativeAdaMemBinding:
    """Immutable binding that changes only native semantic review selection."""

    policy: AdaMemPolicy
    binding_id: str

    def __post_init__(self) -> None:
        expected = "hermes-native-adamem-binding." + _digest(self.identity_payload())[:40]
        if self.binding_id != expected:
            raise ValueError("Hermes native AdaMem binding identity mismatch")

    def identity_payload(self) -> dict[str, object]:
        return {
            "policy_digest": self.policy.digest,
            "policy_version": self.policy.version,
            "component": "extraction",
            "memory_kind": "semantic",
            "hook": "hermes_background_memory_review",
            "writer": "hermes_native_memory_tool",
            "surface_scope": "memory_only",
        }

    def payload(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "binding_id": self.binding_id,
            **self.identity_payload(),
            "policy": self.policy.payload(),
        }

    def render_review_prompt(self) -> str:
        """Render a native review instruction without changing the writer/tool."""
        character_rules = "\n".join(
            f"- {name}: {rule}" for name, rule in self.policy.by_character
        ) or "- No named-person rule is active."
        return (
            "Review the conversation above for durable semantic memory.\n\n"
            "Use the native memory tool only when a durable semantic fact, preference, "
            "commitment, decision, restriction, exception, or relationship should persist. "
            "Do not save one-off task details, temporary instructions, hidden evaluation "
            "material, or unsupported inferences. Use target `memory` only; do not write "
            "the user-profile target.\n\n"
            "Active semantic extraction policy:\n"
            f"{self.policy.general_policy}\n\n"
            "Named policy rules:\n"
            f"{character_rules}\n\n"
            "If no durable semantic memory meets this policy, say 'Nothing to save.' and stop."
        )

    @classmethod
    def create(cls, policy: AdaMemPolicy) -> "HermesNativeAdaMemBinding":
        identity = {
            "policy_digest": policy.digest,
            "policy_version": policy.version,
            "component": "extraction",
            "memory_kind": "semantic",
            "hook": "hermes_background_memory_review",
            "writer": "hermes_native_memory_tool",
            "surface_scope": "memory_only",
        }
        return cls(policy, "hermes-native-adamem-binding." + _digest(identity)[:40])


def bind_to_hermes_native(policy: AdaMemPolicy) -> HermesNativeAdaMemBinding:
    return HermesNativeAdaMemBinding.create(policy)


def load_hermes_native_adamem_policy(path: Path) -> HermesNativeAdaMemBinding:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, Mapping):
        raise ValueError("Hermes native AdaMem policy must be an object")
    return bind_to_hermes_native(AdaMemPolicy.from_payload(value))


__all__ = [
    "HermesNativeAdaMemBinding", "SCHEMA", "bind_to_hermes_native",
    "load_hermes_native_adamem_policy",
]
