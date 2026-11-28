"""Persistent local semantic memory shared by host integrations."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable

from .contracts import (
    MemoryAccessMode,
    MemoryArtifact,
    MemoryBackendDescriptor,
    MemoryHit,
    MemoryKind,
    MemoryKindCapability,
    MemoryMutation,
    MemoryMutationAction,
    MemoryMutationResult,
    MemoryObserver,
    MemoryQuery,
)
from .runtime import MemoryBackendRegistry, MemoryRuntime


class LocalSemanticBackend:
    """Store semantic artifacts in SQLite, with transactional revision checks."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS semantic_memory (
                    artifact_id TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    content TEXT NOT NULL,
                    title TEXT,
                    revision TEXT NOT NULL,
                    metadata TEXT NOT NULL
                )"""
            )

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @property
    def descriptor(self) -> MemoryBackendDescriptor:
        return MemoryBackendDescriptor(
            name="local-semantic",
            capabilities=(MemoryKindCapability(MemoryKind.SEMANTIC, MemoryAccessMode.SEARCH),),
        )

    @staticmethod
    def _artifact(row: sqlite3.Row) -> MemoryArtifact:
        return MemoryArtifact(
            artifact_id=row["artifact_id"],
            kind=MemoryKind.SEMANTIC,
            content=row["content"],
            namespace=row["namespace"],
            title=row["title"],
            revision=row["revision"],
            metadata=json.loads(row["metadata"]),
        )

    def get(self, artifact_id: str) -> MemoryArtifact | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM semantic_memory WHERE artifact_id = ?", (artifact_id,)
            ).fetchone()
        return self._artifact(row) if row is not None else None

    def query(self, query: MemoryQuery) -> tuple[MemoryHit, ...]:
        if query.kind != MemoryKind.SEMANTIC:
            raise ValueError("local backend supports semantic memory only")
        if query.filters:
            raise ValueError("local semantic memory does not support filters")
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM semantic_memory WHERE namespace = ? ORDER BY artifact_id",
                (query.namespace,),
            ).fetchall()
        terms = []
        for token in re.findall(r"[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+", query.text.casefold()):
            if "\u3400" <= token[0] <= "\u9fff" and len(token) > 1:
                terms.extend(token[index:index + 2] for index in range(len(token) - 1))
            else:
                terms.append(token)
        if query.text.strip() and not terms:
            return ()
        matches = []
        for row in rows:
            artifact = self._artifact(row)
            haystack = f"{artifact.title or ''} {artifact.content}".casefold()
            score = sum(haystack.count(term) for term in terms) if terms else 1
            if score:
                matches.append((score, artifact))
        matches.sort(key=lambda item: (-item[0], item[1].artifact_id))
        return tuple(
            MemoryHit(artifact, rank, float(score), self.descriptor.name)
            for rank, (score, artifact) in enumerate(matches[:query.limit], start=1)
        )

    def mutate(self, mutation: MemoryMutation) -> MemoryMutationResult:
        if mutation.kind != MemoryKind.SEMANTIC:
            raise ValueError("local backend supports semantic memory only")
        artifact_id = mutation.resolved_artifact_id
        artifact = mutation.artifact
        if artifact is not None and artifact.artifact_id != artifact_id:
            return self._result(mutation, False, "artifact_id_mismatch")
        metadata = json.dumps(dict(artifact.metadata), ensure_ascii=False, sort_keys=True) if artifact else None
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM semantic_memory WHERE artifact_id = ?", (artifact_id,)
            ).fetchone()
            if mutation.action == MemoryMutationAction.ADD:
                assert artifact is not None
                if row is not None:
                    same = (
                        row["namespace"] == artifact.namespace
                        and row["content"] == artifact.content
                        and row["title"] == artifact.title
                        and json.loads(row["metadata"]) == dict(artifact.metadata)
                    )
                    return self._result(mutation, same, "already_present" if same else "already_exists", row["revision"])
                revision = uuid.uuid4().hex
                connection.execute(
                    "INSERT INTO semantic_memory VALUES (?, ?, ?, ?, ?, ?)",
                    (artifact_id, artifact.namespace, artifact.content, artifact.title, revision, metadata),
                )
                return self._result(mutation, True, revision=revision)
            if row is None:
                return self._result(mutation, False, "not_found")
            if mutation.expected_revision is not None and mutation.expected_revision != row["revision"]:
                return self._result(mutation, False, "revision_conflict", row["revision"])
            if mutation.action == MemoryMutationAction.DELETE:
                connection.execute("DELETE FROM semantic_memory WHERE artifact_id = ?", (artifact_id,))
                return self._result(mutation, True)
            assert artifact is not None
            revision = uuid.uuid4().hex
            connection.execute(
                "UPDATE semantic_memory SET namespace = ?, content = ?, title = ?, revision = ?, metadata = ? WHERE artifact_id = ?",
                (artifact.namespace, artifact.content, artifact.title, revision, metadata, artifact_id),
            )
            return self._result(mutation, True, revision=revision)

    def _result(
        self, mutation: MemoryMutation, accepted: bool, reason: str | None = None,
        revision: str | None = None,
    ) -> MemoryMutationResult:
        return MemoryMutationResult(
            accepted=accepted,
            backend=self.descriptor.name,
            action=mutation.action,
            artifact_id=mutation.resolved_artifact_id,
            revision=revision,
            reason_code=reason,
        )

    def close(self) -> None:
        pass


def build_local_runtime(
    path: str | Path, *, observers: Iterable[MemoryObserver] = (),
) -> MemoryRuntime:
    """Build a runtime backed by a local semantic memory database."""
    registry = MemoryBackendRegistry()
    registry.register(LocalSemanticBackend(path))
    return MemoryRuntime(registry, observers=observers)
