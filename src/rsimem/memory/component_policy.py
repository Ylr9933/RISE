"""Component-aware policy substrate for static memory lifecycle control.

This module deliberately models *where* a method may act separately from the
memory kind it acts on.  It provides executable reference policies for
semantic extraction and persistence, while the remaining components can be
represented as explicit, fail-closed capability envelopes.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .contracts import MemoryKind, MemoryMutationAction


COMPONENT_POLICY_SCHEMA = "rsimem-component-policy-v1"
COMPONENT_POLICY_SCHEMA_VERSION = 1
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,255}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_FORBIDDEN = {
    "answer", "gold_answer", "golden_feedback", "grader", "judge",
    "judge_score", "official_score", "score", "hidden_answer", "reference_answer",
    "future_evaluation", "future_evaluation_answer", "task_score",
}


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _require_id(value: object, name: str) -> str:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise ValueError(f"{name} must be a stable identifier")
    return value


def _require_digest(value: object, name: str) -> str:
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ValueError(f"{name} must be sha256")
    return value


def _content_safe(value: object) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if normalized in _FORBIDDEN:
                raise ValueError(f"component evidence contains forbidden field: {normalized}")
            _content_safe(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _content_safe(child)


class MemoryComponent(StrEnum):
    EXTRACTION = "extraction"
    PERSISTENCE = "persistence"
    ORGANIZATION = "organization"
    RETRIEVAL = "retrieval"
    EXPOSURE = "exposure"
    USE = "use"


class ComponentStatus(StrEnum):
    NOT_TRIGGERED = "not_triggered"
    NOT_APPLICABLE = "not_applicable"
    ABSTAINED = "abstained"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class ComponentOperation(StrEnum):
    FORM_CANDIDATE = "form_candidate"
    ADD = "add"
    MERGE = "merge"
    OVERWRITE = "overwrite"
    EXPIRE = "expire"
    DELETE = "delete"
    OBSERVE = "observe"
    CONSOLIDATE = "consolidate"
    QUERY = "query"
    ROUTE = "route"
    SELECT = "select"
    RENDER = "render"
    ATTRIBUTE = "attribute"


class LifecycleStage(StrEnum):
    FORMATION = "formation"
    PERSISTENCE = "persistence"
    ORGANIZATION = "organization"
    RETRIEVAL = "retrieval"
    EXPOSURE = "exposure"
    USE = "use"
    OUTCOME = "outcome"


COMPONENT_LIFECYCLE_STAGES: dict[MemoryComponent, LifecycleStage] = {
    MemoryComponent.EXTRACTION: LifecycleStage.FORMATION,
    MemoryComponent.PERSISTENCE: LifecycleStage.PERSISTENCE,
    MemoryComponent.ORGANIZATION: LifecycleStage.ORGANIZATION,
    MemoryComponent.RETRIEVAL: LifecycleStage.RETRIEVAL,
    MemoryComponent.EXPOSURE: LifecycleStage.EXPOSURE,
    MemoryComponent.USE: LifecycleStage.USE,
}

#: The thin components whose decision is *ours* to parameterise, so a method may
#: declare a policy body for them.  Their operation vocabularies already carry the
#: operations such a body needs -- RETRIEVAL has QUERY and ROUTE (top-k, fusion) and
#: EXPOSURE has SELECT and RENDER (what, and how much) -- which is why exactly these
#: two can be lifted out of observation-only.  ORGANIZATION and USE stay as they
#: are: their decision is the method's, not ours.
_POLICY_UPDATABLE_THIN: frozenset[MemoryComponent] = frozenset({
    MemoryComponent.RETRIEVAL, MemoryComponent.EXPOSURE,
})

from .selection_policy import (
    IDENTITY_EXPOSURE_POLICY,
    IDENTITY_RETRIEVAL_POLICY,
    ExposurePolicyBody,
    RetrievalPolicyBody,
)

_THIN_COMPONENT_OPERATIONS: dict[MemoryComponent, tuple[ComponentOperation, ...]] = {
    MemoryComponent.ORGANIZATION: (ComponentOperation.OBSERVE, ComponentOperation.CONSOLIDATE),
    MemoryComponent.RETRIEVAL: (ComponentOperation.OBSERVE, ComponentOperation.QUERY, ComponentOperation.ROUTE),
    MemoryComponent.EXPOSURE: (ComponentOperation.OBSERVE, ComponentOperation.SELECT, ComponentOperation.RENDER),
    MemoryComponent.USE: (ComponentOperation.OBSERVE, ComponentOperation.ATTRIBUTE),
}

_THIN_EVIDENCE_FIELDS: dict[MemoryComponent, frozenset[str]] = {
    MemoryComponent.ORGANIZATION: frozenset({"source_ids", "candidate_artifact_ids"}),
    MemoryComponent.RETRIEVAL: frozenset({"source_id", "query_id", "ranked_artifact_ids", "selected_artifact_ids"}),
    MemoryComponent.EXPOSURE: frozenset({"candidate_artifact_ids", "decision_id", "position", "token_budget", "render_identity"}),
    MemoryComponent.USE: frozenset({"adopted_artifact_ids", "verified_artifact_ids", "rejected_artifact_ids", "deployment_signal_id"}),
}


_PERSISTENCE_ACTIONS = {
    ComponentOperation.ADD: MemoryMutationAction.ADD,
    ComponentOperation.MERGE: MemoryMutationAction.UPDATE,
    ComponentOperation.OVERWRITE: MemoryMutationAction.UPDATE,
    ComponentOperation.EXPIRE: MemoryMutationAction.DELETE,
    ComponentOperation.DELETE: MemoryMutationAction.DELETE,
}


@dataclass(frozen=True, slots=True)
class ComponentPolicy:
    """An immutable, content-safe static policy for one component and kind."""

    policy_id: str
    version: str
    component: MemoryComponent
    memory_kind: MemoryKind
    allowed_operations: tuple[ComponentOperation, ...]
    static_decision: ComponentStatus
    owner: str = "rsimem-static-reference"
    schema: str = COMPONENT_POLICY_SCHEMA
    schema_version: int = COMPONENT_POLICY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema != COMPONENT_POLICY_SCHEMA or self.schema_version != COMPONENT_POLICY_SCHEMA_VERSION:
            raise ValueError("unsupported component policy schema")
        _require_id(self.policy_id, "component policy ID")
        _require_id(self.version, "component policy version")
        _require_id(self.owner, "component policy owner")
        object.__setattr__(self, "component", MemoryComponent(self.component))
        object.__setattr__(self, "memory_kind", MemoryKind(self.memory_kind))
        operations = tuple(ComponentOperation(value) for value in self.allowed_operations)
        if not operations or len(operations) != len(set(operations)):
            raise ValueError("component policy operations must be non-empty and unique")
        object.__setattr__(self, "allowed_operations", operations)
        object.__setattr__(self, "static_decision", ComponentStatus(self.static_decision))
        if self.static_decision not in {ComponentStatus.EXECUTED, ComponentStatus.ABSTAINED}:
            raise ValueError("reference policy decision must be executed or abstained")
        if self.component is MemoryComponent.EXTRACTION:
            if operations != (ComponentOperation.FORM_CANDIDATE,):
                raise ValueError("extraction policy may only form candidates")
        elif self.component is MemoryComponent.PERSISTENCE:
            if any(operation not in _PERSISTENCE_ACTIONS for operation in operations):
                raise ValueError("persistence policy has an invalid mutation operation")
        else:
            raise ValueError("only extraction and persistence have fixed policy contracts")

    @property
    def digest(self) -> str:
        return _digest(self.payload())

    def payload(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "schema_version": self.schema_version,
            "policy_id": self.policy_id,
            "version": self.version,
            "owner": self.owner,
            "component": self.component.value,
            "memory_kind": self.memory_kind.value,
            "allowed_operations": [item.value for item in self.allowed_operations],
            "static_decision": self.static_decision.value,
        }


def semantic_extraction_reference_policy() -> ComponentPolicy:
    return ComponentPolicy(
        policy_id="component-policy.semantic.extraction.reference",
        version="component-policy.semantic.extraction.v1",
        component=MemoryComponent.EXTRACTION,
        memory_kind=MemoryKind.SEMANTIC,
        allowed_operations=(ComponentOperation.FORM_CANDIDATE,),
        static_decision=ComponentStatus.EXECUTED,
    )


def semantic_persistence_reference_policy() -> ComponentPolicy:
    return ComponentPolicy(
        policy_id="component-policy.semantic.persistence.reference",
        version="component-policy.semantic.persistence.v1",
        component=MemoryComponent.PERSISTENCE,
        memory_kind=MemoryKind.SEMANTIC,
        allowed_operations=(
            ComponentOperation.ADD, ComponentOperation.MERGE,
            ComponentOperation.OVERWRITE, ComponentOperation.EXPIRE,
            ComponentOperation.DELETE,
        ),
        static_decision=ComponentStatus.EXECUTED,
    )


def write_reference_policies(directory: Path) -> tuple[Path, Path]:
    """Freeze the two reference policies as versioned artifacts."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for policy in (semantic_extraction_reference_policy(), semantic_persistence_reference_policy()):
        path = directory / f"{policy.component.value}_{policy.memory_kind.value}_root.json"
        path.write_text(json.dumps(policy.payload(), ensure_ascii=True, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        paths.append(path)
    return tuple(paths)  # type: ignore[return-value]


@dataclass(frozen=True, slots=True)
class ComponentCapability:
    backend_id: str
    method_id: str
    component: MemoryComponent
    memory_kind: MemoryKind
    operations: tuple[ComponentOperation, ...]
    policy_hook: bool
    evidence_hook: bool
    reason_code: str = "supported"

    def __post_init__(self) -> None:
        for value, name in ((self.backend_id, "backend ID"), (self.method_id, "method ID"), (self.reason_code, "capability reason")):
            _require_id(value, name)
        object.__setattr__(self, "component", MemoryComponent(self.component))
        object.__setattr__(self, "memory_kind", MemoryKind(self.memory_kind))
        operations = tuple(ComponentOperation(value) for value in self.operations)
        if len(operations) != len(set(operations)):
            raise ValueError("capability operations must be unique")
        object.__setattr__(self, "operations", operations)
        if self.policy_hook and not self.evidence_hook:
            raise ValueError("policy hook requires an evidence hook")
        if self.policy_hook and not operations:
            raise ValueError("policy hook requires operations")

    @property
    def available(self) -> bool:
        return self.policy_hook and self.evidence_hook


class ComponentCapabilityRegistry:
    def __init__(self, capabilities: Sequence[ComponentCapability]) -> None:
        entries = tuple(capabilities)
        keys = [(item.backend_id, item.method_id, item.component, item.memory_kind) for item in entries]
        if len(keys) != len(set(keys)):
            raise ValueError("component capabilities must have unique identities")
        self._entries = {key: item for key, item in zip(keys, entries)}

    def get(self, *, backend_id: str, method_id: str, component: MemoryComponent | str, memory_kind: MemoryKind | str) -> ComponentCapability | None:
        return self._entries.get((backend_id, method_id, MemoryComponent(component), MemoryKind(memory_kind)))

    def require(self, *, backend_id: str, method_id: str, component: MemoryComponent | str, memory_kind: MemoryKind | str, operation: ComponentOperation | str) -> ComponentCapability:
        capability = self.get(backend_id=backend_id, method_id=method_id, component=component, memory_kind=memory_kind)
        operation = ComponentOperation(operation)
        if capability is None or not capability.available or operation not in capability.operations:
            reason = capability.reason_code if capability is not None else "not_registered"
            raise ValueError(f"component capability is fail-closed: {reason}")
        return capability


def reference_component_capabilities() -> ComponentCapabilityRegistry:
    """Current concrete capability declarations; unavailable means fail closed."""
    semantic_ops = tuple(_PERSISTENCE_ACTIONS)
    thin = []
    for component, operations in _THIN_COMPONENT_OPERATIONS.items():
        for kind in MemoryKind:
            updatable = component in _POLICY_UPDATABLE_THIN
            thin.append(ComponentCapability(
                f"rsimem-thin-{component.value}-v1",
                f"thin-{component.value}", component, kind, operations,
                updatable, True,
                "supported" if updatable else "observation_only_policy_hook_unavailable",
            ))
    return ComponentCapabilityRegistry((
        ComponentCapability("static-writeback-hermes-v1", "static-writeback", MemoryComponent.EXTRACTION, MemoryKind.SEMANTIC, (ComponentOperation.FORM_CANDIDATE,), True, True),
        ComponentCapability("static-writeback-hermes-v1", "static-writeback", MemoryComponent.PERSISTENCE, MemoryKind.SEMANTIC, semantic_ops, True, True),
        # Hermes' native background review has an independently bound policy
        # prompt and immutable binding receipt. Its native memory tool remains
        # the sole writer; persistence is intentionally not policy-controlled.
        ComponentCapability("hermes-native-semantic-v1", "hermes-native", MemoryComponent.EXTRACTION, MemoryKind.SEMANTIC, (ComponentOperation.FORM_CANDIDATE,), True, True),
        ComponentCapability("hermes-native-semantic-v1", "hermes-native", MemoryComponent.PERSISTENCE, MemoryKind.SEMANTIC, semantic_ops, False, True, "native_persistence_policy_hook_unavailable"),
        # Recuris distils experiential cards from prior failures, which is
        # organization.  Its meta-agent authors the plan, so the hook observes and
        # does not drive: RSIMem narrows what a method *sees*, never what it is
        # allowed to *do*.
        ComponentCapability("recuris-skill-memory-v1", "recuris", MemoryComponent.ORGANIZATION, MemoryKind.SEMANTIC, (ComponentOperation.OBSERVE, ComponentOperation.CONSOLIDATE), False, True, "recuris_organization_policy_hook_unavailable"),
        *thin,
    ))


@dataclass(frozen=True, slots=True)
class ComponentEnvelope:
    """Stable observation-only boundary for a component without a learner."""

    component_id: str
    component: MemoryComponent
    owner_memory_kind: MemoryKind
    hook: str
    evidence_schema: str
    capability_backend_id: str
    capability_method_id: str
    policy_hook: bool = False
    policy_body: RetrievalPolicyBody | ExposurePolicyBody | None = None
    lifecycle_stage: LifecycleStage | None = None
    schema: str = COMPONENT_POLICY_SCHEMA

    def __post_init__(self) -> None:
        _require_id(self.component_id, "component ID")
        object.__setattr__(self, "component", MemoryComponent(self.component))
        object.__setattr__(self, "owner_memory_kind", MemoryKind(self.owner_memory_kind))
        object.__setattr__(self, "lifecycle_stage", LifecycleStage(self.lifecycle_stage or COMPONENT_LIFECYCLE_STAGES[self.component]))
        for value, name in ((self.hook, "component hook"), (self.evidence_schema, "evidence schema"), (self.capability_backend_id, "capability backend ID"), (self.capability_method_id, "capability method ID")):
            _require_id(value, name)
        if self.component in _POLICY_UPDATABLE_THIN:
            # A policy-updatable component must say *what* policy it runs, or the
            # decision would be unattributable after the fact.
            if self.policy_hook and self.policy_body is None:
                raise ValueError("a policy-updatable thin component requires a policy body")
            if self.policy_hook:
                expected = (RetrievalPolicyBody if self.component is MemoryComponent.RETRIEVAL
                            else ExposurePolicyBody)
                if not isinstance(self.policy_body, expected):
                    raise ValueError(
                        f"{self.component.value} policy body must be of type {expected.__name__}"
                    )
        elif self.policy_hook or self.policy_body is not None:
            raise ValueError("thin component envelope cannot expose a policy hook")

    def payload(self) -> dict[str, object]:
        return {
            "schema": self.schema, "component_id": self.component_id,
            "component": self.component.value, "owner_memory_kind": self.owner_memory_kind.value,
            "hook": self.hook, "evidence_schema": self.evidence_schema,
            "capability_backend_id": self.capability_backend_id,
            "capability_method_id": self.capability_method_id,
            "policy_hook": self.policy_hook,
            "policy_body": self.policy_body.payload() if self.policy_body else None,
            "lifecycle_stage": self.lifecycle_stage.value,
        }


@dataclass(frozen=True, slots=True)
class ComponentObservationEvidence:
    """Content-safe evidence emitted by any thin component hook."""

    run_id: str
    episode_id: str
    task_id: str
    envelope: ComponentEnvelope
    operation: ComponentOperation
    status: ComponentStatus
    input_digest: str
    output_digest: str | None
    reason_code: str
    evidence_id: str
    policy_version: str | None = None

    def __post_init__(self) -> None:
        for value, name in ((self.run_id, "run ID"), (self.episode_id, "episode ID"), (self.task_id, "task ID"), (self.reason_code, "reason code"), (self.evidence_id, "evidence ID")):
            _require_id(value, name)
        object.__setattr__(self, "operation", ComponentOperation(self.operation))
        object.__setattr__(self, "status", ComponentStatus(self.status))
        _require_digest(self.input_digest, "observation input digest")
        if self.output_digest is not None:
            _require_digest(self.output_digest, "observation output digest")
        if self.policy_version is not None:
            raise ValueError("observation-only evidence cannot carry a policy version")
        expected = "component-observation." + _digest(self.identity_payload())[:40]
        if self.evidence_id != expected:
            raise ValueError("component observation identity mismatch")

    def identity_payload(self) -> dict[str, object]:
        return {
            "run_id": self.run_id, "episode_id": self.episode_id, "task_id": self.task_id,
            "component_id": self.envelope.component_id, "component": self.envelope.component.value,
            "memory_kind": self.envelope.owner_memory_kind.value, "operation": self.operation.value,
            "status": self.status.value, "input_digest": self.input_digest,
            "output_digest": self.output_digest, "reason_code": self.reason_code,
        }

    def payload(self) -> dict[str, object]:
        return {"schema": "rsimem-component-observation-v1", "evidence_id": self.evidence_id, **self.identity_payload(), "lifecycle_stage": self.envelope.lifecycle_stage.value}


def reference_thin_component_envelopes() -> tuple[ComponentEnvelope, ...]:
    return tuple(
        ComponentEnvelope(
            component_id=f"component.{component.value}.observation.v1",
            component=component, owner_memory_kind=kind,
            hook=f"rsimem.{component.value}.observation_hook",
            evidence_schema="rsimem-component-observation-v1",
            capability_backend_id=f"rsimem-thin-{component.value}-v1",
            capability_method_id=f"thin-{component.value}",
            policy_hook=component in _POLICY_UPDATABLE_THIN,
            policy_body=(
                IDENTITY_RETRIEVAL_POLICY if component is MemoryComponent.RETRIEVAL
                else IDENTITY_EXPOSURE_POLICY if component is MemoryComponent.EXPOSURE
                else None
            ),
        )
        for component in _THIN_COMPONENT_OPERATIONS
        for kind in MemoryKind
    )


class ComponentObservationRuntime:
    """Emit thin-layer evidence and reject all policy/mutation attempts."""

    def __init__(self, envelope: ComponentEnvelope, registry: ComponentCapabilityRegistry | None = None) -> None:
        self.envelope = envelope
        self.registry = registry or reference_component_capabilities()
        capability = self.registry.get(backend_id=envelope.capability_backend_id, method_id=envelope.capability_method_id, component=envelope.component, memory_kind=envelope.owner_memory_kind)
        if capability is None or not capability.evidence_hook:
            raise ValueError("thin component envelope capability is invalid")
        if capability.policy_hook != envelope.policy_hook:
            raise ValueError("thin component envelope and capability disagree about the policy hook")

    def observe(self, *, run_id: str, episode_id: str, task_id: str, operation: ComponentOperation | str, status: ComponentStatus | str, input_value: Mapping[str, object], output_value: Mapping[str, object] | None = None, reason_code: str = "observation_recorded") -> ComponentObservationEvidence:
        _content_safe(input_value)
        if output_value is not None:
            _content_safe(output_value)
        operation = ComponentOperation(operation)
        if operation not in _THIN_COMPONENT_OPERATIONS[self.envelope.component]:
            raise ValueError("thin component operation is fail-closed")
        status = ComponentStatus(status)
        if status is ComponentStatus.EXECUTED:
            required = _THIN_EVIDENCE_FIELDS[self.envelope.component]
            missing = required.difference(input_value)
            if missing:
                raise ValueError("thin component evidence lacks required identity fields: " + ",".join(sorted(missing)))
        identity = {
            "run_id": run_id, "episode_id": episode_id, "task_id": task_id,
            "component_id": self.envelope.component_id, "component": self.envelope.component.value,
            "memory_kind": self.envelope.owner_memory_kind.value, "operation": operation.value,
            "status": status.value, "input_digest": _digest(input_value),
            "output_digest": _digest(output_value) if output_value is not None else None,
            "reason_code": reason_code,
        }
        return ComponentObservationEvidence(
            run_id=run_id, episode_id=episode_id, task_id=task_id, envelope=self.envelope,
            operation=operation, status=status, input_digest=identity["input_digest"],
            output_digest=identity["output_digest"], reason_code=reason_code,
            evidence_id="component-observation." + _digest(identity)[:40],
        )

    def require_policy_update(self, *_: object, **__: object) -> None:
        """The gate in front of a thin-layer policy update.

        It fails closed for the components whose decision belongs to the method
        (organization, use) and opens for the two whose decision is ours
        (retrieval, exposure), where the envelope carries the body naming the
        policy in force so the decision stays attributable.
        """
        if self.envelope.component in _POLICY_UPDATABLE_THIN:
            if self.envelope.policy_body is None:
                raise ValueError("a policy-updatable thin component requires a policy body")
            return
        raise ValueError("thin component is observation-only; policy update is fail-closed")


@dataclass(frozen=True, slots=True)
class ComponentPolicyBinding:
    run_id: str
    policy: ComponentPolicy
    backend_id: str
    method_id: str
    binding_id: str

    def __post_init__(self) -> None:
        for value, name in ((self.run_id, "run ID"), (self.backend_id, "backend ID"), (self.method_id, "method ID"), (self.binding_id, "binding ID")):
            _require_id(value, name)
        expected = "component-binding." + _digest(self.identity_payload())[:40]
        if self.binding_id != expected:
            raise ValueError("component policy binding identity mismatch")

    def identity_payload(self) -> dict[str, object]:
        return {"run_id": self.run_id, "policy_digest": self.policy.digest, "backend_id": self.backend_id, "method_id": self.method_id}

    def payload(self) -> dict[str, object]:
        return {"schema": COMPONENT_POLICY_SCHEMA, "binding_id": self.binding_id, **self.identity_payload(), "policy": self.policy.payload()}

    @classmethod
    def create(cls, *, run_id: str, policy: ComponentPolicy, backend_id: str, method_id: str) -> "ComponentPolicyBinding":
        identity = {"run_id": run_id, "policy_digest": policy.digest, "backend_id": backend_id, "method_id": method_id}
        return cls(run_id, policy, backend_id, method_id, "component-binding." + _digest(identity)[:40])


@dataclass(frozen=True, slots=True)
class ComponentEvidence:
    run_id: str
    episode_id: str
    task_id: str
    component: MemoryComponent
    memory_kind: MemoryKind
    operation: ComponentOperation
    status: ComponentStatus
    policy_version: str | None
    binding_id: str | None
    input_digest: str
    output_digest: str | None
    reason_code: str
    evidence_id: str
    parent_evidence_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for value, name in ((self.run_id, "run ID"), (self.episode_id, "episode ID"), (self.task_id, "task ID"), (self.reason_code, "reason code"), (self.evidence_id, "evidence ID")):
            _require_id(value, name)
        object.__setattr__(self, "component", MemoryComponent(self.component))
        object.__setattr__(self, "memory_kind", MemoryKind(self.memory_kind))
        object.__setattr__(self, "operation", ComponentOperation(self.operation))
        object.__setattr__(self, "status", ComponentStatus(self.status))
        _require_digest(self.input_digest, "component input digest")
        if self.output_digest is not None:
            _require_digest(self.output_digest, "component output digest")
        if self.policy_version is not None:
            _require_id(self.policy_version, "policy version")
        if self.binding_id is not None:
            _require_id(self.binding_id, "binding ID")
        parents = tuple(self.parent_evidence_ids)
        if len(parents) != len(set(parents)):
            raise ValueError("component evidence parents must be unique")
        for parent in parents:
            _require_id(parent, "parent evidence ID")
        object.__setattr__(self, "parent_evidence_ids", parents)
        if self.evidence_id != "component-evidence." + _digest(self.identity_payload())[:40]:
            raise ValueError("component evidence identity mismatch")

    def identity_payload(self) -> dict[str, object]:
        return {"run_id": self.run_id, "episode_id": self.episode_id, "task_id": self.task_id, "component": self.component.value, "memory_kind": self.memory_kind.value, "operation": self.operation.value, "status": self.status.value, "policy_version": self.policy_version, "binding_id": self.binding_id, "input_digest": self.input_digest, "output_digest": self.output_digest, "reason_code": self.reason_code, "parent_evidence_ids": list(self.parent_evidence_ids)}

    def payload(self) -> dict[str, object]:
        return {"schema": COMPONENT_POLICY_SCHEMA, "evidence_id": self.evidence_id, **self.identity_payload()}

    @classmethod
    def create(cls, **values: object) -> "ComponentEvidence":
        identity = dict(values)
        identity["component"] = MemoryComponent(identity["component"]).value
        identity["memory_kind"] = MemoryKind(identity["memory_kind"]).value
        identity["operation"] = ComponentOperation(identity["operation"]).value
        identity["status"] = ComponentStatus(identity["status"]).value
        identity["parent_evidence_ids"] = list(identity.get("parent_evidence_ids", ()))
        return cls(evidence_id="component-evidence." + _digest(identity)[:40], **values)


class ComponentRuntime:
    """Execute only declared static component decisions, with fail-closed links."""

    def __init__(self, *, registry: ComponentCapabilityRegistry, extraction: ComponentPolicy, persistence: ComponentPolicy, backend_id: str, method_id: str) -> None:
        if extraction.component is not MemoryComponent.EXTRACTION or persistence.component is not MemoryComponent.PERSISTENCE:
            raise ValueError("component runtime requires extraction and persistence policies")
        if extraction.memory_kind != persistence.memory_kind:
            raise ValueError("component runtime policies must own one memory kind")
        self.registry, self.extraction, self.persistence = registry, extraction, persistence
        self.backend_id, self.method_id = backend_id, method_id

    def binding(self, *, run_id: str, component: MemoryComponent | str) -> ComponentPolicyBinding:
        policy = self.extraction if MemoryComponent(component) is MemoryComponent.EXTRACTION else self.persistence
        return ComponentPolicyBinding.create(run_id=run_id, policy=policy, backend_id=self.backend_id, method_id=self.method_id)

    def extract(self, *, binding: ComponentPolicyBinding, episode_id: str, task_id: str, evidence: Mapping[str, object]) -> ComponentEvidence:
        _content_safe(evidence)
        if binding.policy != self.extraction:
            raise ValueError("extraction binding must use the extraction policy")
        try:
            self.registry.require(backend_id=self.backend_id, method_id=self.method_id, component=MemoryComponent.EXTRACTION, memory_kind=self.extraction.memory_kind, operation=ComponentOperation.FORM_CANDIDATE)
        except ValueError as exc:
            return self._evidence(binding, episode_id, task_id, ComponentOperation.FORM_CANDIDATE, ComponentStatus.NOT_APPLICABLE, evidence, None, str(exc).split(": ")[-1])
        status = self.extraction.static_decision
        return self._evidence(binding, episode_id, task_id, ComponentOperation.FORM_CANDIDATE, status, evidence, {"candidate": status is ComponentStatus.EXECUTED}, "candidate_formed" if status is ComponentStatus.EXECUTED else "policy_abstained")

    def persist(self, *, binding: ComponentPolicyBinding, candidate: ComponentEvidence, operation: ComponentOperation | str, episode_id: str, task_id: str, evidence: Mapping[str, object], execute: Callable[[MemoryMutationAction], str]) -> ComponentEvidence:
        _content_safe(evidence)
        operation = ComponentOperation(operation)
        if binding.policy != self.persistence:
            raise ValueError("persistence binding must use the persistence policy")
        if candidate.component is not MemoryComponent.EXTRACTION or candidate.status is not ComponentStatus.EXECUTED:
            return self._evidence(binding, episode_id, task_id, operation, ComponentStatus.REJECTED, evidence, None, "candidate_dependency_unsatisfied", (candidate.evidence_id,))
        if candidate.run_id != binding.run_id or candidate.memory_kind != binding.policy.memory_kind:
            return self._evidence(binding, episode_id, task_id, operation, ComponentStatus.REJECTED, evidence, None, "cross_surface_or_run_dependency", (candidate.evidence_id,))
        try:
            self.registry.require(backend_id=self.backend_id, method_id=self.method_id, component=MemoryComponent.PERSISTENCE, memory_kind=self.persistence.memory_kind, operation=operation)
        except ValueError as exc:
            return self._evidence(binding, episode_id, task_id, operation, ComponentStatus.NOT_APPLICABLE, evidence, None, str(exc).split(": ")[-1], (candidate.evidence_id,))
        if operation not in self.persistence.allowed_operations:
            return self._evidence(binding, episode_id, task_id, operation, ComponentStatus.REJECTED, evidence, None, "operation_not_allowed", (candidate.evidence_id,))
        if self.persistence.static_decision is ComponentStatus.ABSTAINED:
            return self._evidence(binding, episode_id, task_id, operation, ComponentStatus.ABSTAINED, evidence, None, "policy_abstained", (candidate.evidence_id,))
        try:
            receipt = execute(_PERSISTENCE_ACTIONS[operation])
        except Exception:
            return self._evidence(binding, episode_id, task_id, operation, ComponentStatus.FAILED, evidence, None, "mutation_execution_failed", (candidate.evidence_id,))
        _require_id(receipt, "mutation receipt")
        return self._evidence(binding, episode_id, task_id, operation, ComponentStatus.EXECUTED, evidence, {"mutation_receipt": receipt}, "mutation_committed", (candidate.evidence_id,))

    @staticmethod
    def _evidence(binding: ComponentPolicyBinding, episode_id: str, task_id: str, operation: ComponentOperation, status: ComponentStatus, input_value: Mapping[str, object], output_value: Mapping[str, object] | None, reason: str, parents: tuple[str, ...] = ()) -> ComponentEvidence:
        return ComponentEvidence.create(run_id=binding.run_id, episode_id=episode_id, task_id=task_id, component=binding.policy.component, memory_kind=binding.policy.memory_kind, operation=operation, status=status, policy_version=binding.policy.version, binding_id=binding.binding_id, input_digest=_digest(input_value), output_digest=_digest(output_value) if output_value is not None else None, reason_code=reason, parent_evidence_ids=parents)


__all__ = [
    "COMPONENT_POLICY_SCHEMA", "COMPONENT_POLICY_SCHEMA_VERSION", "ComponentCapability",
    "COMPONENT_LIFECYCLE_STAGES", "ComponentCapabilityRegistry", "ComponentEnvelope",
    "ComponentEvidence", "ComponentObservationEvidence", "ComponentObservationRuntime", "ComponentOperation",
    "ComponentPolicy", "ComponentPolicyBinding", "ComponentRuntime", "ComponentStatus",
    "LifecycleStage", "MemoryComponent", "reference_component_capabilities", "reference_thin_component_envelopes", "semantic_extraction_reference_policy",
    "semantic_persistence_reference_policy", "write_reference_policies",
]
