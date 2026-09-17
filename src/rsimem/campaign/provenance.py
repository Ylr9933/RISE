"""What a run was made of: revision, environment, and the benchmark's pinned data.

A results file without this is a number whose provenance lives in a shell history.  The
question it has to answer six months later is not "which models" -- the rows already say
that -- but "which *code*, and which benchmark data, produced these numbers", and for tau2
the second half is not in the repository at all: the 734 MB of task data is fetched at a
pinned tag rather than committed, so the pin is the only record of it.

Three deliberate choices.

**No machine details.**  Absolute paths, hostnames and editable install locations are left
out: they identify a machine rather than a revision, and the same run repeated elsewhere
would then look like a different one.

**Nothing fails closed on absence.**  Git may be unavailable and a distribution may be
missing -- the tau2 environment legitimately does not have the PAST bench installed -- and a
run must still be able to record what it can.  What *is* recorded is recorded exactly; what
could not be read is named as missing rather than left to look empty.

**The pin is read, not trusted.**  ``benchmarks/tau2-bench/PIN`` is the fetched data's
identity, and it is copied verbatim so a reader can compare it with the upstream repository
rather than taking this project's word for what it fetched.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from importlib.metadata import distributions
from pathlib import Path
from typing import Any, Mapping, Sequence

#: Distributions worth naming even when absent, because their absence changes what a result
#: means.  ``tau2-bench`` is the benchmark, ``hermes-agent`` the host, ``rsimem`` this code.
NAMED_DISTRIBUTIONS = ("rsimem", "tau2-bench", "hermes-agent", "litellm", "openai", "recuris")


def _git(repo_root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ("git", *args),
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def git_provenance(repo_root: Path) -> dict[str, Any]:
    """The revision a run was made from, and whether the tree had uncommitted changes.

    A dirty tree is recorded rather than refused: refusing would stop the work, and hiding
    it would make the revision a lie.  Naming it is what lets a reader decide.
    """

    revision = _git(repo_root, "rev-parse", "HEAD")
    status = _git(repo_root, "status", "--porcelain=v1")
    return {
        "revision": revision,
        "workingTreeClean": None if status is None else status == "",
    }


def environment_provenance() -> dict[str, Any]:
    """Interpreter and installed distributions, with the named ones called out."""

    installed: dict[str, str] = {}
    for distribution in distributions():
        name = distribution.metadata.get("Name")
        if isinstance(name, str) and name:
            installed[name.lower().replace("_", "-")] = distribution.version
    return {
        "pythonVersion": ".".join(str(value) for value in sys.version_info[:3]),
        "distributions": dict(sorted(installed.items())),
        "missingNamedDistributions": sorted(
            name for name in NAMED_DISTRIBUTIONS if name not in installed
        ),
    }


def read_pin(pin_path: Path) -> dict[str, Any]:
    """The benchmark's pinned code commit and data identity, copied verbatim.

    Read as lines rather than parsed into a schema: the file is written by the fetch script
    and its format is that script's business, so anything this module does not recognise is
    kept under ``raw`` instead of being dropped.
    """

    if not pin_path.is_file():
        return {"present": False, "path": str(pin_path.name)}
    pin: dict[str, Any] = {"present": True, "path": str(pin_path.name), "raw": {}}
    for line in pin_path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            pin["raw"][key.strip()] = value.strip()
    return pin


def capture_provenance(
    *,
    repo_root: Path,
    tau2_root: Path | None = None,
    configuration: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Everything a reader needs to place a run, in one JSON-serialisable object."""

    root = Path(repo_root)
    record: dict[str, Any] = {
        "capturedAt": datetime.now(timezone.utc).isoformat(),
        "git": git_provenance(root),
        "environment": environment_provenance(),
    }
    if tau2_root is not None:
        record["benchmark"] = {
            "name": "tau2-bench",
            "code": "vendored in this repository (see benchmarks/tau2-bench/RSIMEM_MODIFICATIONS.md)",
            "data": read_pin(Path(tau2_root) / "PIN"),
        }
    if configuration is not None:
        record["configuration"] = {str(key): value for key, value in configuration.items()}
    return record


def write_provenance(path: Path, record: Mapping[str, Any]) -> Path:
    """Write it beside the results, rewriting only the file it was given."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(dict(record), indent=2, ensure_ascii=True, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return target


__all__ = [
    "NAMED_DISTRIBUTIONS",
    "capture_provenance",
    "environment_provenance",
    "git_provenance",
    "read_pin",
    "write_provenance",
]
