"""Compare two arms case by case, and say whether the difference is bigger than chance.

Two arms run over the *same* cases are a paired comparison, and the pairing is most of the
information: what matters is not each arm's mean but the cases where they disagree.  A
difference of two cases out of thirty is a different claim from two out of ten, and only a
paired test can tell them apart.

    .scratch/w10/.venv/bin/python experiments/tau2/compare_arms.py \\
        .scratch/pilots/airline30_off.jsonl .scratch/pilots/airline30_mem.jsonl

Reports, in the order a reader needs them:

* **unmeasured episodes first**, per arm, excluded from everything else -- an apparatus
  failure is not a reading, and hiding one inside a mean is how a broken run becomes a
  result;
* **the paired table**, so a reader can see which cases moved rather than trusting a mean;
* **discordant pairs and an exact McNemar test** (binomial, no dependencies): under the null
  that the two arms are the same, each disagreement is a coin flip, so ``p`` is the chance
  of seeing this lopsided a split;
* **cases both arms fail**, which are constants, not measurements, and should be named
  before anyone aggregates them.

The test is deliberately conservative about its own reach: thirty cases can resolve a
handful of disagreements, not one.
"""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path


def load(path: Path) -> dict[str, dict]:
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["case_id"]] = row
    return rows


def binomial_two_sided(wins: int, losses: int) -> float:
    """Exact McNemar: the chance of a split this lopsided, given the disagreements."""

    total = wins + losses
    if total == 0:
        return 1.0
    extreme = min(wins, losses)
    tail = sum(math.comb(total, k) for k in range(extreme + 1)) / (2**total)
    return min(1.0, 2 * tail)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    left_path, right_path = (Path(a) for a in argv)
    left, right = load(left_path), load(right_path)
    left_name, right_name = left_path.stem, right_path.stem
    width = max(len(left_name), len(right_name), 12)

    for name, rows in ((left_name, left), (right_name, right)):
        broken = [r for r in rows.values() if r["reward"] is None]
        kinds: dict[str, int] = defaultdict(int)
        for row in broken:
            kinds["harness" if row["harness_error"] else "score"] += 1
        print(f"{name:<28} episodes={len(rows):>3} measured={len(rows) - len(broken):>3}"
              + (f"  unmeasured={len(broken)} {dict(kinds)}  <- excluded" if broken else ""))

    shared = sorted(set(left) & set(right))
    if not shared:
        print("\nthe two arms share no cases; there is nothing paired to compare")
        return 1

    wins = losses = ties = both_fail = 0
    moved: list[tuple[str, float, float]] = []
    for case in shared:
        a, b = left[case], right[case]
        if a["reward"] is None or b["reward"] is None:
            continue
        if a["reward"] == b["reward"]:
            ties += 1
            if a["reward"] == 0.0:
                both_fail += 1
            continue
        moved.append((case, a["reward"], b["reward"]))
        if a["reward"] > b["reward"]:
            wins += 1
        else:
            losses += 1

    print(f"\npaired cases = {len(shared)}   ties = {ties}   disagreements = {len(moved)}")
    if moved:
        print(f"\n{'case':<10}{left_name:>{width + 2}}{right_name:>{width + 2}}")
        for case, a, b in sorted(moved, key=lambda item: item[0][-8:]):
            print(f"{case[-8:]:<10}{a:>{width + 2}.1f}{b:>{width + 2}.1f}")

    for name, rows in ((left_name, left), (right_name, right)):
        rewards = [r["reward"] for r in rows.values() if r["reward"] is not None]
        if rewards:
            print(f"\n{name:<28} mean={sum(rewards)/len(rewards):.3f} over {len(rewards)} cases")

    print(f"\n{left_name} better on {wins} case(s), {right_name} better on {losses} case(s)")
    p = binomial_two_sided(wins, losses)
    print(f"exact McNemar p = {p:.3f}   "
          f"({'a difference worth chasing' if p < 0.05 else 'not distinguishable from chance'})")
    if len(shared) < 20:
        print(f"  note: {len(shared)} paired cases is a small sample; a single disagreement "
              "moves the mean by "
              f"{1/len(shared):.2f}")
    if both_fail:
        shared_failures = sorted(c[-8:] for c in shared
                                 if left[c]["reward"] == right[c]["reward"] == 0.0)
        print(f"\ncases BOTH arms fail ({both_fail}) -- constants, not measurements: "
              f"{', '.join(shared_failures)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
