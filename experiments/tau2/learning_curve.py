"""A learning arm's *curve*, not only its endpoint.

Everything this campaign has reported so far is a terminal number: a pass rate over a set of
tasks.  A self-improving memory has a second, more direct observable -- whether the thing it
builds gets better as it builds it -- and a run that reports only the endpoint throws that away,
because the endpoint is then compared against a baseline and nothing says whether the artifact
was doing anything in between.

    .scratch/w10/.venv/bin/python experiments/tau2/learning_curve.py \\
        --results .scratch/pilots/bank_mem_L1.jsonl --blocks 5 --trajectories

What it prints, per block of episodes: how many passed, the mean recall of the documents the
task required (when the arm stored its episodes), and how many lessons the artifact held by
then.  Recall is the more sensitive of the two here -- it counts documents the agent never read,
so it moves on every episode rather than only on the ones that ended in a failure.

**What this is not.**  Blocks are *different tasks*, so a rising curve is a trend, not a
controlled comparison; the controlled comparison is the frozen phase against the paired
baseline, and `compare_arms.py` is what computes it.  A curve that rises while the frozen phase
does not is evidence that the method learned *these* tasks rather than a procedure, which is
exactly the distinction a memory paper has to keep straight.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, "src")

DOC_ID = re.compile(r"doc_[a-z0-9_]+")


def _lessons_written(state_dir: Path | None) -> list[int]:
    """The update index of every lesson in a store, in file order (append-only)."""

    if state_dir is None:
        return []
    path = Path(state_dir) / "lessons" / "lessons.jsonl"
    if not path.is_file():
        return []
    indices: list[int] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                indices.append(int(json.loads(line).get("update_index") or 0))
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
    return indices


def _recall(payload: dict, required: dict[str, set[str]]) -> float | None:
    wanted = required.get(str(payload.get("task_id")))
    if not wanted:
        return None
    found = set(DOC_ID.findall(" ".join(str(m.get("content") or "") for m in payload.get("messages") or ())))
    return len(wanted & found) / len(wanted)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True)
    parser.add_argument("--blocks", type=int, default=5, help="how many equal blocks to report")
    parser.add_argument("--trajectories", action="store_true",
                        help="read the stored episodes for the recall column")
    parser.add_argument("--state-dir", default=None, help="for the artifact-size column")
    parser.add_argument(
        "--tasks",
        default="benchmarks/tau2-bench/data/tau2/domains/banking_knowledge/tasks.json",
    )
    args = parser.parse_args()

    rows = [json.loads(line) for line in Path(args.results).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        print("no rows yet")
        return 1
    arm = str(rows[0].get("arm") or Path(args.results).stem)
    measured = [row for row in rows if row.get("reward") is not None]

    required: dict[str, set[str]] = {}
    trajectories = None
    if args.trajectories:
        tasks = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
        required = {str(t["id"]): set(t.get("required_documents") or ()) for t in tasks}
        root = Path(".scratch/arms")
        candidates = [root / arm, root / arm.replace("-", "_"), root / arm.replace("_", "-")]
        for candidate in candidates:
            if (candidate / "trajectories").is_dir():
                trajectories = candidate / "trajectories"
                break

    lessons = _lessons_written(Path(args.state_dir) if args.state_dir else None)
    if not lessons and trajectories is not None:
        lessons = _lessons_written(trajectories.parent)

    print(f"{arm}: {len(measured)} measured episode(s) in file order")
    print(f"{'block':<8}{'episodes':>9}{'passed':>8}{'rate':>7}{'recall':>9}{'lessons':>9}")
    size = max(1, len(measured) // max(args.blocks, 1))
    for start in range(0, len(measured), size):
        block = measured[start : start + size]
        if not block:
            continue
        passes = sum(1 for row in block if row["reward"] == 1.0)
        recalls: list[float] = []
        if trajectories is not None:
            for row in block:
                path = trajectories / f"{row['case_id']}.json"
                if path.is_file():
                    value = _recall(json.loads(path.read_text(encoding="utf-8")), required)
                    if value is not None:
                        recalls.append(value)
        written = len(lessons)
        if lessons:
            # How many lessons existed by the end of this block: the store is append-only and
            # one update per episode, so the index of the block's last episode bounds it.
            written = sum(1 for index in lessons if index < start + len(block))
        print(
            f"{start:>3}-{start + len(block) - 1:<4}{len(block):>9}{passes:>8}"
            f"{passes / len(block):>7.2f}"
            f"{(statistics.mean(recalls) if recalls else float('nan')):>9.2f}"
            f"{written:>9}"
        )
    if len(measured) >= 2 * size:
        first, last = measured[:size], measured[-size:]
        print(f"\nfirst {size} episodes: {sum(1 for r in first if r['reward'] == 1.0)}/{size}"
              f"   last {size}: {sum(1 for r in last if r['reward'] == 1.0)}/{size}")
        print("blocks are different tasks: a trend, not a controlled comparison.  The controlled")
        print("one is the frozen phase against the paired baseline (compare_arms.py).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
