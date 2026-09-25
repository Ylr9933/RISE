"""Stable repository paths for tests, independent of test-file placement.

Resolved by walking up from this file to the directory holding ``pyproject.toml``
rather than by counting ``..`` levels: tests live both in the active suite and in
``tests/legacy``, and a fixed parent count would silently compute a different
repository root for one of them.
"""

from __future__ import annotations

from pathlib import Path


def _repository_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "pyproject.toml").is_file():
            return candidate
    raise RuntimeError(f"no pyproject.toml above {here}")


REPOSITORY_ROOT = _repository_root()
TESTS_ROOT = REPOSITORY_ROOT / "tests"
PAST_BENCH_ROOT = REPOSITORY_ROOT / "benchmarks" / "past-bench"
