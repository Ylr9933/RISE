#!/usr/bin/env python3
"""Build the local harbor registry that pins Terminal-Bench 2.1.

Why this exists
---------------
Two independent problems have to be solved before harbor can resolve the
dataset, and neither is fixable by editing the subject:

1. **harbor cannot fetch its own default registry.** ``DEFAULT_REGISTRY_URL`` is
   ``https://raw.githubusercontent.com/laude-institute/harbor/main/registry.json``
   (13.6 MB). Its httpx client dies with ``ConnectError: [Errno 104] Connection
   reset by peer`` on every attempt, while plain ``urllib`` retrieves the same URL
   without trouble.
2. **That registry has no TB2.1 anyway.** It carries ``terminal-bench@2.0``
   pinned to ``laude-institute/terminal-bench-2@69671fba``, a commit that
   predates the 2.1 task fixes.

So the dataset spec is materialised here and handed to harbor through
``--registry-path``, which patch 0002 passes explicitly.

The version string is ``terminal-bench-2-1``, not ``2.1``
---------------------------------------------------------
RRSI's coding adapter builds its per-task include filter as
``f"{DATASET_NAME}/{task}"`` (``domains/coding/adapter.py``), giving
``terminal-bench/extract-elf``. Harbor reads a filter of that shape as "dataset
``terminal-bench``, task ``extract-elf``" -- the version plays no part in the
lookup. Naming the version ``terminal-bench-2-1`` makes ``terminal-bench`` the
name harbor matches, so the adapter's filter resolves with no edit to the
subject. Naming it ``2.1`` instead yields
``ValueError: No tasks matched the filter(s) ['terminal-bench/extract-elf', ...]``.

Usage
-----
    python3 make_tb21_registry.py                    # writes tb21_registry.json
    python3 make_tb21_registry.py --out /tmp/reg.json
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

GIT_URL = "https://github.com/harbor-framework/terminal-bench-2-1.git"
GIT_COMMIT = "7131e4375048a0e408a8fb404b5f499d726b695b"  # default branch, 2026-08-11
TASKS_API = ("https://api.github.com/repos/harbor-framework/terminal-bench-2-1"
             "/contents/tasks")
DATASET_NAME = "terminal-bench"
VERSION = "terminal-bench-2-1"

#: Cross-check: the task list RRSI itself ships. A pin is only correct if the
#: repository it names actually holds the tasks the subject expects, so every
#: generation re-verifies it rather than trusting the commit hash.
RRSI_TASK_LIST = "domains/coding/data/tb21_tasks.txt"


def api(url: str):
    request = urllib.request.Request(
        url, headers={"User-Agent": "rise-registry", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="tb21_registry.json")
    parser.add_argument("--rrsi-root", default=".",
                        help="RRSI checkout, for the task-list cross-check")
    args = parser.parse_args()

    entries = api(TASKS_API)
    names = sorted(entry["name"] for entry in entries if entry.get("type") == "dir")
    if not names:
        print("no task directories returned by the GitHub API", file=sys.stderr)
        return 1

    task_list = Path(args.rrsi_root) / RRSI_TASK_LIST
    if task_list.is_file():
        local = sorted(line.strip() for line in
                       task_list.read_text(encoding="utf-8").splitlines() if line.strip())
        if local == names:
            print(f"task list cross-check: OK ({len(names)} == {len(local)})")
        else:
            print(f"task list cross-check: MISMATCH "
                  f"(repo {len(names)} vs RRSI {len(local)})", file=sys.stderr)
            print(f"  only in repo: {sorted(set(names) - set(local))[:10]}", file=sys.stderr)
            print(f"  only in RRSI: {sorted(set(local) - set(names))[:10]}", file=sys.stderr)
            return 1
    else:
        print(f"warning: {task_list} not found; skipping the cross-check",
              file=sys.stderr)

    registry = [{
        "name": DATASET_NAME,
        "version": VERSION,
        "description": "Terminal-Bench 2.1 (89 tasks), pinned to the TB2.1 fixes.",
        "tasks": [{"name": name, "git_url": GIT_URL, "git_commit_id": GIT_COMMIT,
                   "path": f"tasks/{name}"} for name in names],
    }]

    Path(args.out).write_text(json.dumps(registry, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {len(names)} tasks, "
          f"{DATASET_NAME}@{VERSION}, commit {GIT_COMMIT[:12]}")
    print(f"use with:  --registry-path {args.out}  and  -d {DATASET_NAME}@{VERSION}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
