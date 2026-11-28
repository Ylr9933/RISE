"""Compare two arms case by case, and say whether the difference is bigger than chance.

Two arms run over the *same* cases are a paired comparison, and the pairing is most of the
information: what matters is not each arm's mean but the cases where they disagree.  A
difference of two cases out of thirty is a different claim from two out of ten, and only a
paired test can tell them apart.

    .scratch/w10/.venv/bin/python experiments/tau2/compare_arms.py \\
        .scratch/pilots/airline30_off.jsonl .scratch/pilots/airline30_mem.jsonl

Both files may hold several rows per case -- that is what ``--replicates`` produces -- and the
comparison is then on *rates* rather than on whichever row happens to be last.  Reading one row
per case is how a replicated run gets reported as a single sample: the number would look
precise and mean something else.

Reports, in the order a reader needs them:

* **unmeasured episodes first**, per arm, excluded from everything else -- an apparatus
  failure is not a reading, and hiding one inside a mean is how a broken run becomes a result;
* **``pass^k``** per arm, tau2's own metric, alongside the mean, because a method that wins on
  average by being lucky once is not the same as one that wins reliably;
* **the paired table**, so a reader can see which cases moved rather than trusting a mean;
* **discordant pairs and an exact McNemar test** (binomial, no dependencies): under the null
  that the two arms are the same, each disagreement is a coin flip, so ``p`` is the chance of
  seeing this lopsided a split;
* **cases both arms fail**, which are constants, not measurements, and should be named before
  anyone aggregates them.

The test is deliberately conservative about its own reach: thirty cases can resolve a handful
of disagreements, not one.
"""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from rsimem.campaign.task_selection import (  # noqa: E402
    TaskOutcome,
    mean_pass_hat_k,
    pass_hat_k,
)

WIDTH = 28


def load(path: Path) -> dict[str, list[dict]]:
    """Every row of the arm, grouped by case.  Replicates are kept, not overwritten."""

    rows: dict[str, list[dict]] = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[str(row["case_id"])].append(row)
    return dict(rows)


def outcome(rows: list[dict]) -> TaskOutcome:
    measured = [row for row in rows if row.get("reward") is not None]
    return TaskOutcome(
        case_id=str(rows[0].get("case_id", "")),
        runs=len(measured),
        passes=sum(1 for row in measured if row["reward"] == 1.0),
    )


def binomial_two_sided(wins: int, losses: int) -> float:
    """Exact McNemar: the chance of a split this lopsided, given the disagreements."""

    total = wins + losses
    if total == 0:
        return 1.0
    extreme = min(wins, losses)
    tail = sum(math.comb(total, k) for k in range(extreme + 1)) / (2**total)
    return min(1.0, 2 * tail)


def _describe(name: str, rows: dict[str, list[dict]]) -> dict[str, TaskOutcome]:
    episodes = sum(len(group) for group in rows.values())
    outcomes = {case: outcome(group) for case, group in rows.items()}
    measured = sum(item.runs for item in outcomes.values())
    broken: dict[str, int] = defaultdict(int)
    for group in rows.values():
        for row in group:
            if row.get("reward") is None:
                broken["harness" if row.get("harness_error") else "score"] += 1

    print(
        f"{name:<{WIDTH}} episodes={episodes:>3} measured={measured:>3}"
        + (f"  unmeasured={sum(broken.values())} {dict(broken)}  <- excluded" if broken else "")
    )

    rates = [item.rate for item in outcomes.values() if item.runs]
    if rates:
        print(f"{'':<{WIDTH}} cases={len(rates):>3}  mean case rate={sum(rates)/len(rates):.3f}"
              f"  over {measured} measured episodes")
    for k in (1, 2, 3):
        covered = [item for item in outcomes.values() if item.runs >= k]
        value = mean_pass_hat_k(outcomes, k=k)
        if value is None:
            continue
        print(f"{'':<{WIDTH}} pass^{k} = {value:.3f}  over {len(covered)} case(s)"
              + ("  (not every case has this many runs)" if len(covered) < len(rates) else ""))
    return outcomes


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    left_path, right_path = (Path(a) for a in argv)
    left, right = load(left_path), load(right_path)
    left_name, right_name = left_path.stem, right_path.stem

    left_outcomes = _describe(left_name, left)
    right_outcomes = _describe(right_name, right)

    shared = sorted(set(left) & set(right))
    if not shared:
        print("\nthe two arms share no cases; there is nothing paired to compare")
        return 1

    wins = losses = ties = both_fail = 0
    moved: list[tuple[str, float, float]] = []
    for case in shared:
        a, b = left_outcomes[case], right_outcomes[case]
        if not a.runs or not b.runs:
            continue
        if a.rate == b.rate:
            ties += 1
            if a.rate == 0.0:
                both_fail += 1
            continue
        moved.append((case, a.rate, b.rate))
        if a.rate > b.rate:
            wins += 1
        else:
            losses += 1

    runs = {
        item.runs
        for outcomes in (left_outcomes, right_outcomes)
        for case in shared
        if (item := outcomes[case]).runs
    }
    paired_note = "" if runs == {1} else f"   (rates over {sorted(runs)} run(s) per case)"
    print(f"\npaired cases = {len(shared)}   ties = {ties}   disagreements = {len(moved)}{paired_note}")
    if moved:
        print(f"\n{'case':<10}{left_name:>{WIDTH}}{right_name:>{WIDTH}}")
        for case, a, b in sorted(moved, key=lambda item: item[0][-8:]):
            print(f"{case[-8:]:<10}{a:>{WIDTH}.2f}{b:>{WIDTH}.2f}")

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
                                 if left_outcomes[c].rate == right_outcomes[c].rate == 0.0)
        print(f"\ncases BOTH arms fail ({both_fail}) -- constants, not measurements: "
              f"{', '.join(shared_failures)}")

    # A regression sentinel is worth naming even when nothing else moved: a mean over the
    # tasks a candidate was supposed to fix hides a case it broke.
    broken = [
        case for case in shared
        if left_outcomes[case].rate == 1.0 and right_outcomes[case].rate < 1.0
    ]
    if broken:
        print(f"\nREGRESSIONS: {right_name} no longer always passes "
              f"{len(broken)} case(s) {left_name} did: {', '.join(c[-8:] for c in broken)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
