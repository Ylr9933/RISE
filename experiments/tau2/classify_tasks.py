"""Classify tasks from measured pass rates, and write the selection that follows.

A comparison has to run on tasks that can distinguish the two arms.  This reads the results
of a baseline arm and a candidate arm, aggregates each task's pass rate over however many
replicates it was given, sorts every task into the four kinds, and can write the selection
that the next run should use.

    # a headroom check: baseline only, to see which tasks are saturated
    .scratch/w10/.venv/bin/python experiments/tau2/classify_tasks.py \\
        --domain airline --selection experiments/tau2/splits/airline_from0_v3.json \\
        --baseline .scratch/pilots/hr_final_r1.jsonl .scratch/pilots/hr_final_r2.jsonl ...

    # after measuring a candidate as well
    ... --baseline <none*.jsonl> --candidate <memory*.jsonl> --write-selection out.json

The written file has the same shape as the borrowed selections -- ``train`` and ``dev`` --
so it can be passed straight back in with ``--selection``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")

from rsimem.benchmarks.tau2.adapter import Tau2BenchmarkAdapter, load_selection  # noqa: E402
from rsimem.campaign.task_selection import (  # noqa: E402
    ANCHOR,
    FIXABLE,
    IMPROVABLE,
    UNSORTED,
    WALL_SUSPECT,
    as_selection,
    classify,
    counts,
    headroom,
    pass_rates,
)
from rsimem.run_contract import BenchmarkSplit  # noqa: E402


def _rows(paths: list[Path]) -> list[dict]:
    rows: list[dict] = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", default="airline")
    parser.add_argument("--selection", default=None, help="the selection these runs used")
    parser.add_argument("--baseline", nargs="+", required=True)
    parser.add_argument("--candidate", nargs="+", default=None)
    parser.add_argument("--write-selection", default=None)
    parser.add_argument("--train-role", default="train")
    parser.add_argument("--dev-role", default="dev")
    args = parser.parse_args()

    root = Path("benchmarks/tau2-bench")
    selection = None
    if args.selection:
        selection = load_selection(
            Path(args.selection),
            roles={"train": BenchmarkSplit.TRAIN, "dev": BenchmarkSplit.FINAL},
        )
    adapter = Tau2BenchmarkAdapter(root, args.domain, selection=selection)
    # case_id -> task id, through the adapter rather than a guess: the results carry hashed
    # case ids precisely so that nothing else can map them back.
    to_task: dict[str, str] = {}
    for role in (BenchmarkSplit.TRAIN, BenchmarkSplit.FINAL):
        for task_id, case in zip(adapter.task_ids_for(role), adapter.enumerate_cases(role)):
            to_task[case.case_id] = str(task_id)

    baseline = pass_rates(_rows([Path(p) for p in args.baseline]))
    candidate = pass_rates(_rows([Path(p) for p in args.candidate])) if args.candidate else None
    kinds = classify(baseline, candidate)

    runs = {outcome.runs for outcome in baseline.values()}
    print(f"baseline rows measured per task: {sorted(runs)}")
    if candidate is not None:
        print(f"candidate rows measured per task: {sorted({o.runs for o in candidate.values()})}")
    print(f"\n{'task':>5} {'baseline':>10} {'candidate':>10}   kind")
    order = (FIXABLE, IMPROVABLE, WALL_SUSPECT, ANCHOR, UNSORTED)
    for kind in order:
        for case_id, value in sorted(
            kinds.items(), key=lambda item: int(to_task.get(item[0], 0))
        ):
            if value != kind:
                continue
            base = baseline[case_id]
            cand = (candidate or {}).get(case_id)
            cand_text = f"{cand.passes}/{cand.runs}" if cand else "-"
            print(f"{to_task.get(case_id, '?'):>5} {base.passes:>4}/{base.runs:<5} "
                  f"{cand_text:>10}   {value}")

    summary = counts(kinds)
    print(f"\n{summary}")
    room = headroom(kinds)
    print(f"headroom cases: {len(room)}")
    if not room and candidate is None:
        print("  nothing has headroom yet -- every measured task is one the baseline always "
              "passes, so this set cannot show a difference")
    elif not room:
        print("  no task is fixed by the candidate either: this pair cannot distinguish "
              "memory from no memory on this domain")

    by_task = {to_task.get(case_id, case_id): kind for case_id, kind in kinds.items()}
    if args.write_selection:
        train = sorted(
            (task for task, kind in by_task.items() if kind in (FIXABLE, IMPROVABLE)),
            key=int,
        )
        dev = sorted(
            (task for task, kind in by_task.items() if kind == ANCHOR), key=int
        ) or sorted((task for task, kind in by_task.items() if kind == UNSORTED), key=int)
        if not train or not dev:
            print("\ncannot write a selection: it needs both a training set with headroom "
                  "and a measured set")
            return 1
        payload = as_selection(
            train=train,
            dev=dev,
            comment=(
                f"derived from measured pass rates: train = tasks classified "
                f"{FIXABLE}/{IMPROVABLE}, dev = {ANCHOR} sentinels. "
                f"baseline={[str(p) for p in args.baseline]}"
                + (f" candidate={[str(p) for p in args.candidate]}" if args.candidate else "")
            ),
            provenance={"domain": args.domain, "counts": summary},
        )
        Path(args.write_selection).write_text(
            json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
        )
        print(f"\nselection written to {args.write_selection}: "
              f"train={len(train)} dev={len(dev)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
