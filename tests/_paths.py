"""Stable repository paths for tests, independent of test-file placement."""

from __future__ import annotations

from pathlib import Path


TESTS_ROOT = Path(__file__).parent.resolve()
REPOSITORY_ROOT = TESTS_ROOT.parent
PAST_BENCH_ROOT = REPOSITORY_ROOT / "benchmarks" / "past-bench"
