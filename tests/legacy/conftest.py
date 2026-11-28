"""Add test helper directories to the import path."""

import sys
from pathlib import Path

TEST_ROOT = Path(__file__).parent.resolve()
for directory in [TEST_ROOT, *sorted(path for path in TEST_ROOT.rglob("*") if path.is_dir())]:
    if "__pycache__" not in directory.parts and str(directory) not in sys.path:
        sys.path.append(str(directory))
