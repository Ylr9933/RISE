from concurrent.futures import ThreadPoolExecutor

from rsimem.memory.contracts import (
    MemoryArtifact, MemoryKind, MemoryMutation, MemoryMutationAction, MemoryQuery,
)
from rsimem.memory.local import build_local_runtime


def artifact(identifier, content, namespace="default"):
    return MemoryArtifact(identifier, MemoryKind.SEMANTIC, content, namespace=namespace)


def test_persistence_search_and_revision_checks(tmp_path):
    path = tmp_path / "memory.sqlite3"
    runtime = build_local_runtime(path)
    original = artifact("one", "项目架构说明")
    result = runtime.mutate(MemoryMutation("add", "semantic", original))
    assert result.accepted and result.revision
    assert runtime.mutate(MemoryMutation("add", "semantic", original)).reason_code == "already_present"
    runtime.mutate(MemoryMutation("add", "semantic", artifact("two", "Python code", "other")))
    runtime.close()

    runtime = build_local_runtime(path)
    assert [hit.artifact.artifact_id for hit in runtime.query(MemoryQuery("semantic", "请检查项目架构"))] == ["one"]
    assert [hit.artifact.artifact_id for hit in runtime.query(MemoryQuery("semantic", ""))] == ["one"]
    assert [hit.artifact.artifact_id for hit in runtime.query(MemoryQuery("semantic", "python", namespace="other"))] == ["two"]
    update = MemoryMutation("update", "semantic", artifact("one", "新架构"), expected_revision=result.revision)
    updated = runtime.mutate(update)
    assert updated.accepted and updated.revision != result.revision
    assert runtime.mutate(update).reason_code == "revision_conflict"
    assert not runtime.mutate(MemoryMutation("delete", "semantic", artifact_id="one", expected_revision=result.revision)).accepted
    assert runtime.mutate(MemoryMutation("delete", "semantic", artifact_id="one", expected_revision=updated.revision)).accepted
    assert not runtime.query(MemoryQuery("semantic", ""))


def test_concurrent_writers_and_compare_and_swap(tmp_path):
    path = tmp_path / "memory.sqlite3"
    runtime = build_local_runtime(path)

    def add(index):
        return build_local_runtime(path).mutate(
            MemoryMutation(MemoryMutationAction.ADD, MemoryKind.SEMANTIC, artifact(str(index), f"memory {index}"))
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        assert all(result.accepted for result in executor.map(add, range(30)))
    assert len(runtime.query(MemoryQuery("semantic", "", limit=50))) == 30

    revision = runtime.registry.resolve(MemoryKind.SEMANTIC).get("0").revision

    def update(index):
        return build_local_runtime(path).mutate(
            MemoryMutation("update", "semantic", artifact("0", f"updated {index}"), expected_revision=revision)
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(update, range(8)))
    assert sum(result.accepted for result in results) == 1
    assert all(result.accepted or result.reason_code == "revision_conflict" for result in results)
