"""Manage the local semantic memory used by host integrations."""

from __future__ import annotations

import argparse
import json
import uuid

from rsimem.memory.contracts import (
    MemoryArtifact,
    MemoryKind,
    MemoryMutation,
    MemoryMutationAction,
    MemoryQuery,
)
from rsimem.memory.local import build_local_runtime


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="SQLite memory database path")
    subparsers = parser.add_subparsers(dest="command", required=True)

    add = subparsers.add_parser("add", help="add a semantic memory")
    add.add_argument("content")
    add.add_argument("--id", default=None)
    add.add_argument("--namespace", default="default")
    add.add_argument("--title")

    listing = subparsers.add_parser("list", help="search or list semantic memories")
    listing.add_argument("--query", default="")
    listing.add_argument("--namespace", default="default")
    listing.add_argument("--limit", type=int, default=100)

    update = subparsers.add_parser("update", help="replace a memory's content")
    update.add_argument("id")
    update.add_argument("content")
    update.add_argument("--revision", help="require this existing revision")
    update.add_argument("--title", help="replace the title")

    delete = subparsers.add_parser("delete", help="delete a memory")
    delete.add_argument("id")
    delete.add_argument("--revision", help="require this existing revision")

    args = parser.parse_args(argv)
    runtime = build_local_runtime(args.db)
    try:
        if args.command == "list":
            hits = runtime.query(MemoryQuery(MemoryKind.SEMANTIC, args.query, args.namespace, args.limit))
            print(json.dumps([
                {"id": hit.artifact.artifact_id, "namespace": hit.artifact.namespace,
                 "title": hit.artifact.title, "content": hit.artifact.content,
                 "revision": hit.artifact.revision}
                for hit in hits
            ], ensure_ascii=False, indent=2))
            return 0
        if args.command == "add":
            artifact = MemoryArtifact(
                artifact_id=args.id or uuid.uuid4().hex, kind=MemoryKind.SEMANTIC,
                content=args.content, namespace=args.namespace, title=args.title,
            )
            mutation = MemoryMutation(MemoryMutationAction.ADD, MemoryKind.SEMANTIC, artifact=artifact)
        elif args.command == "update":
            existing = runtime.registry.resolve(MemoryKind.SEMANTIC).get(args.id)
            if existing is None:
                print(json.dumps({"accepted": False, "reason": "not_found"}))
                return 1
            artifact = MemoryArtifact(
                artifact_id=existing.artifact_id, kind=existing.kind, content=args.content,
                namespace=existing.namespace, title=args.title if args.title is not None else existing.title,
                metadata=existing.metadata,
            )
            mutation = MemoryMutation(
                MemoryMutationAction.UPDATE, MemoryKind.SEMANTIC, artifact=artifact,
                expected_revision=args.revision or existing.revision,
            )
        else:
            mutation = MemoryMutation(
                MemoryMutationAction.DELETE, MemoryKind.SEMANTIC, artifact_id=args.id,
                expected_revision=args.revision,
            )
        result = runtime.mutate(mutation)
        print(json.dumps({"accepted": result.accepted, "id": result.artifact_id,
                          "revision": result.revision, "reason": result.reason_code}, ensure_ascii=False))
        return 0 if result.accepted else 1
    finally:
        runtime.close()


if __name__ == "__main__":
    raise SystemExit(main())
