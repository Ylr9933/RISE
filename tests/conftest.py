"""Repository path setup for active tests."""

from __future__ import annotations

import sys

from _paths import PAST_BENCH_ROOT, REPOSITORY_ROOT, TESTS_ROOT


for path in (REPOSITORY_ROOT / "src", REPOSITORY_ROOT / "experiments", REPOSITORY_ROOT, PAST_BENCH_ROOT / "src", PAST_BENCH_ROOT / "agents" / "hermes-agent"):
    value = str(path)
    if value not in sys.path:
        sys.path.insert(0, value)

for relative in (
    ".",
    "benchmarks",
    "campaign",
    "core",
    "components/extraction",
    "components/persistence",
    "components/thin_layer",
    "hosts",
    "experiments/adamem",
    "experiments/base_memory",
    "quality",
):
    path = str(TESTS_ROOT / relative)
    if path not in sys.path:
        sys.path.append(path)


def pytest_ignore_collect(collection_path: Path, config: object) -> bool:
    """Treat compatibility resource links as data roots, never test roots."""

    return collection_path.is_symlink()
