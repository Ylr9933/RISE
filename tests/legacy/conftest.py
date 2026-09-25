"""The retired memory-experiment test line.

Every test under here belongs to the direction RISE replaced: the RSIMem memory
self-improvement study (semantic / episodic / procedural memory lifecycle,
AdaMem, Mem0, Recuris, the hermes memory host). The code it tests still exists
in ``src/rsimem`` and ``experiments`` -- frozen, not deleted, because the
negative results it produced are the evidence for why the project changed
direction -- and so do these tests.

They are marked ``legacy`` and therefore **not collected by a bare pytest run**.
That is a statement about relevance, not about quality: most of them still pass
when their environment is present.

Two consequences worth knowing:

* Several of them need the external ``hermes-agent`` package
  (``hermes_state``, ``tools.registry``, ``tools.memory_tool``), which is not
  installed here. Run them with that on ``PYTHONPATH`` to see them pass.
* Dropping them from the default run is safe for the active suite because
  nothing outside this directory imports them; ``tests/quality/test_rise_boundaries``
  enforces that ``src/rise`` in particular reaches into none of it.

To run them anyway:

    pytest -m legacy                       # the whole archive
    pytest tests/legacy/core/test_ledger.py  # one file
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_LEGACY_ROOT = Path(__file__).parent.resolve()
if str(_LEGACY_ROOT) not in sys.path:
    sys.path.insert(0, str(_LEGACY_ROOT))

# Flat sibling imports are the convention in this suite (`from test_foo import
# _helper`), and the paths that used to make them work lived in tests/conftest.py
# listing the active tree's subdirectories. After the move those directories are
# here instead, so the same list is rebuilt from what is actually on disk -- a
# hand-kept list silently rots as soon as a directory is added.
for directory in sorted(p for p in _LEGACY_ROOT.rglob("*") if p.is_dir()):
    if "__pycache__" in directory.parts:
        continue
    value = str(directory)
    if value not in sys.path:
        sys.path.append(value)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark this directory's tests, and only these.

    The path check is not redundant. This hook receives *every* collected item in
    the session, not only those under ``tests/legacy``: with just
    ``item.add_marker(...)`` here, a bare ``pytest`` deselected the entire suite
    -- active tests included -- and reported "no tests collected". The marker is
    therefore applied by explicit path membership rather than by relying on hook
    scoping.
    """
    legacy_prefix = str(_LEGACY_ROOT) + os.sep
    for item in items:
        if str(Path(str(item.fspath)).resolve()).startswith(legacy_prefix):
            item.add_marker(pytest.mark.legacy)
