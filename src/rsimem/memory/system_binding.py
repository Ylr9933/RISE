"""How a memory system is handed to a host, without the host naming one.

The three slots are benchmark, host and method, and the point of the split is that each
can be replaced without editing the others: a new memory system must not require a host
change.  A host therefore cannot import a method, so something has to carry the method
across -- and that something is this binding, built by the run layer (the experiment that
composes one benchmark, one host and one method) and passed in.

``system_id`` names the arrangement in the host's own evidence, ``registry_factory`` is
how the host constructs that method's typed read surface for an isolated host home, and
``policy_binder`` is how it turns that method's policy artifact into a runtime binding.
Every field is neutral vocabulary or an opaque callable, which is what keeps the host
ignorant of *which* method it is running.

Nothing here decides anything: the run layer picks a binding, and a host that is given one
uses it.  A host given none is running its own native memory only, which is the baseline
row rather than a special case.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from .runtime import MemoryBackendRegistry

#: Builds the method's typed read surface for one isolated host home.
RegistryFactory = Callable[[Path], MemoryBackendRegistry]

#: Turns a parsed policy artifact into whatever the method's runtime needs.  The host
#: does the file handling; what the payload *means* is the method's business.
PolicyBinder = Callable[[Mapping[str, Any]], Any]


@dataclass(frozen=True, slots=True)
class MemorySystemBinding:
    """One memory system, packaged for injection into a host.

    Deliberately just two fields.  Anything more -- route names, capability lists, hooks
    for the host to call -- would put method vocabulary back into the host through the
    binding, which is the coupling the injection exists to remove.  A host that needs to
    describe the arrangement uses ``system_id``; a host that needs the method's data calls
    ``registry_factory``.
    """

    system_id: str
    registry_factory: RegistryFactory
    #: Optional: required only by a run whose config points at a policy artifact.  A host
    #: given a path but no binder refuses the run rather than ignoring the policy, because
    #: silently dropping it would measure a different method than the one configured.
    policy_binder: PolicyBinder | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.system_id, str) or not self.system_id.strip():
            raise ValueError("memory system ID must be a non-empty string")
        if not callable(self.registry_factory):
            raise TypeError("registry_factory must be callable")
        if self.policy_binder is not None and not callable(self.policy_binder):
            raise TypeError("policy_binder must be callable when present")


__all__ = ["MemorySystemBinding", "PolicyBinder", "RegistryFactory"]
