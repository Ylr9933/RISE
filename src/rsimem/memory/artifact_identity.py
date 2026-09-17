"""Stable content identities for memory entries, shared across the three slots.

A memory entry's identity is content-addressed and prefix-scoped: the prefix names the
surface that holds it (``hermes-semantic`` for Hermes' own ``memories/`` files, and the
like), and the namespace separates the buckets within one prefix.  The same function has
to be reachable from a host that records what it injected *and* from a memory system that
stores it, so it lives in the neutral core rather than in either slot -- a host and a
method that disagreed about an entry's identity would produce evidence that cannot be
joined, which is exactly the failure the ledger exists to catch.

The digest is truncated to 24 hex characters because these identities travel in evidence
records and event attributes, where a full digest costs context and buys nothing: content
addresses here detect disagreement between two writers, not collisions by an adversary.
"""

from __future__ import annotations

import hashlib

#: How much of the SHA-256 digest an identity carries.
DIGEST_CHARS = 24

#: The surface prefix Hermes' own ``memories/`` files are identified under.  It names a
#: host's on-disk surface rather than a method, which is why it belongs here: the host
#: records the identities of what it injected and the memory system stores them under the
#: same scheme.
HERMES_SEMANTIC_PREFIX = "hermes-semantic"


def opaque_artifact_id(prefix: str, value: str) -> str:
    """``prefix:digest`` for one already-composed value."""

    if not prefix or not prefix.strip():
        raise ValueError("artifact identity prefix must be a non-empty string")
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:DIGEST_CHARS]
    return f"{prefix}:{digest}"


def content_artifact_id(prefix: str, namespace: str, content: str) -> str:
    """The identity of one entry, from the surface prefix, its namespace and its content.

    The separator is a NUL byte rather than a printable character: namespaces and content
    are both free text, so a printable separator would let two different pairs collide
    (``("a", "b\\nc")`` against ``("a\\nb", "c")``).
    """

    if not isinstance(namespace, str) or not isinstance(content, str):
        raise TypeError("artifact identity needs string namespace and content")
    return opaque_artifact_id(prefix, f"{namespace}\0{content}")


__all__ = [
    "DIGEST_CHARS",
    "HERMES_SEMANTIC_PREFIX",
    "content_artifact_id",
    "opaque_artifact_id",
]
