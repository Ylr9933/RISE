"""How much does one arm's score move on its own?  The band a difference has to clear.

A campaign compares arms, and an arm is run once per condition in the simplest design.  If
the same arm re-run on the same cases already moves by ten points, a ten-point difference
between two arms is not a finding -- it is the instrument's own noise.  This reads several
replicates of *the same* arm and reports that movement, per case and overall, so the
threshold is measured rather than assumed.

    .scratch/w10/.venv/bin/python experiments/tau2/noise_report.py \
        .scratch/pilots/noise_off_r1.jsonl .scratch/pilots/noise_off_r2.jsonl ...

What it reports, and why each one exists:

* **cases that never moved** -- the majority, hopefully.  A case that flips under an
  unchanged configuration cannot support a claim about a changed one.
* **flip rate** -- how often a case disagreed with its own other runs.
* **mean spread across replicates** -- the number a comparison has to beat.
* **unmeasured episodes** -- excluded from every figure above, and counted separately,
  because apparatus failures are not readings.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def load(paths: list[Path]) -> list[dict]:
    rows: list[dict] = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    paths = [Path(p) for p in argv]
    rows = load(paths)
    replicates = sorted({row["arm"] for row in rows})

    per_case: dict[str, list[float]] = defaultdict(list)
    unmeasured: list[dict] = []
    for row in rows:
        if row["reward"] is None:
            unmeasured.append(row)
            continue
        per_case[row["case_id"]].append(float(row["reward"]))

    per_replicate = {
        replicate: [r["reward"] for r in rows
                    if r["arm"] == replicate and r["reward"] is not None]
        for replicate in replicates
    }
    means = [sum(values) / len(values) for values in per_replicate.values() if values]

    print(f"replicates      = {len(replicates)}  ({', '.join(replicates)})")
    print(f"episodes        = {len(rows)}  measured={len(rows) - len(unmeasured)}"
          f"  unmeasured={len(unmeasured)}")
    if unmeasured:
        kinds: dict[str, int] = defaultdict(int)
        for row in unmeasured:
            kinds["harness" if row["harness_error"] else "score"] += 1
        print(f"  unmeasured by kind = {dict(kinds)}  <- excluded from every figure below")

    print(f"\nper-replicate mean = " + ", ".join(
        f"{r}={sum(v)/len(v):.3f}" for r, v in per_replicate.items() if v))
    if len(means) > 1:
        print(f"mean spread       = {max(means) - min(means):.3f} "
              f"(sd {statistics.stdev(means):.3f})   <- a difference must beat this")

    print(f"\n{'case':<10}{'runs':>6}{'mean':>8}{'moved':>8}   rewards")
    movers = []
    for case_id, rewards in sorted(per_case.items(), key=lambda kv: kv[0][-8:]):
        moved = len(set(rewards)) > 1
        if moved:
            movers.append(case_id)
        print(f"{case_id[-8:]:<10}{len(rewards):>6}{sum(rewards)/len(rewards):>8.2f}"
              f"{'YES' if moved else 'no':>8}   {rewards}")

    total = len(per_case)
    print(f"\ncases that moved under an unchanged configuration = {len(movers)}/{total}"
          f"  ({len(movers)/total:.0%})" if total else "no measured cases")
    if movers:
        print("  " + ", ".join(c[-8:] for c in movers))
    print("\nA case that flips with nothing changed cannot carry a claim about a change;")
    print("a campaign needs enough replicates that the effect clears this spread.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
