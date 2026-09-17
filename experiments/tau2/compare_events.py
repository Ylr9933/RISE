"""Compare two arms by what their agents *did*, using the canonical event stream.

`compare_arms.py` compares rewards, and on a saturated benchmark that comparison has no
resolution: airline's baseline is 0.84, so a method that changes how the agent works without
moving the score is invisible there.  The event channel measures the process instead -- how
many tool calls, how many of them failed, how often the agent repeated itself, which tools it
reached for -- and those counts vary episode to episode, so a difference can be seen with the
same twenty cases that a score difference cannot.

What this can and cannot say:

* It **can** say "the L1 arm's episodes call ``get_booking_details`` before
  ``update_booking`` more often than the L0 arm's", or "memory turned three-step episodes into
  five-step ones", with a paired test over the same cases.
* It **cannot** say which arm is better.  A process difference is a difference; whether it is
  an improvement is the reward's question, and on a saturated task set neither arm has the
  resolution to answer it.  Reported together, they are the honest pair.

    .scratch/w10/.venv/bin/python experiments/tau2/compare_events.py \\
        .scratch/pilots/ev_L0.jsonl .scratch/pilots/ev_L1.jsonl

Event lines are the grammar `rsimem.benchmarks.tau2.events` writes; an unrecognised line is
counted, not guessed at, so a change to the producer shows up as "unparsed" rather than as a
silent zero.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from compare_arms import binomial_two_sided  # noqa: E402

CALL = re.compile(r"^agent\.call tool=(?P<tool>\S+)")
RESULT = re.compile(r"^tool\.result tool=(?P<tool>\S+) by=(?P<by>\S+) ok=(?P<ok>true|false)")
SEEN = re.compile(r"\bseen=(?P<seen>\d+)")
END = re.compile(r"^end termination=(?P<termination>\S+) steps=(?P<steps>\S+) errors=(?P<errors>\S+)")

#: What one episode's stream is reduced to.  Counts rather than rates, because the number of
#: opportunities differs between episodes and a rate would hide that.
METRICS = ("calls", "repeats", "failed_results", "agent_turns", "user_turns", "events")


def measure(events: list[str]) -> dict[str, float]:
    """One episode's counts, plus the tool names and the termination it recorded."""

    counts: Counter[str] = Counter()
    tools: Counter[str] = Counter()
    unparsed = 0
    termination = "?"
    for line in events or ():
        if (match := CALL.match(line)):
            counts["calls"] += 1
            tools[match.group("tool")] += 1
            if (seen := SEEN.search(line)) and int(seen.group("seen")) > 1:
                counts["repeats"] += 1
        elif (match := RESULT.match(line)):
            if match.group("ok") == "false":
                counts["failed_results"] += 1
        elif line.startswith("agent.say"):
            counts["agent_turns"] += 1
        elif line.startswith("user.say"):
            counts["user_turns"] += 1
        elif (match := END.match(line)):
            termination = match.group("termination")
        elif line.startswith(("start ", "events.elided", "unreadable")):
            pass
        else:
            unparsed += 1
    counts["events"] = len(events or ())
    result: dict[str, float] = {name: float(counts[name]) for name in METRICS}
    result["unparsed"] = float(unparsed)
    result["termination"] = termination  # type: ignore[assignment]
    result["tools"] = dict(tools)  # type: ignore[assignment]
    return result


def load(path: Path) -> dict[str, list[dict]]:
    """Rows per case, in order, keeping the event stream each one recorded."""

    rows: dict[str, list[dict]] = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        rows[str(row["case_id"])].append(row)
    return dict(rows)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def describe(name: str, rows: dict[str, list[dict]]) -> dict[str, dict[str, float]]:
    per_case: dict[str, dict[str, float]] = {}
    for case, group in rows.items():
        measured = [row for row in group if row.get("reward") is not None]
        if not measured:
            continue
        stats = [measure(row.get("canonical_events") or []) for row in measured]
        merged = {
            metric: _mean([float(stat[metric]) for stat in stats]) for metric in METRICS
        }
        merged["unparsed"] = _mean([float(stat["unparsed"]) for stat in stats])
        merged["reward"] = _mean([float(row["reward"]) for row in measured])
        merged["runs"] = float(len(measured))
        per_case[case] = merged

    print(f"\n{name}: {len(per_case)} case(s)")
    print(f"  {'metric':<16}{'mean/episode':>14}{'per case sd':>14}")
    for metric in METRICS + ("unparsed",):
        values = [case[metric] for case in per_case.values()]
        spread = (
            (sum((value - _mean(values)) ** 2 for value in values) / len(values)) ** 0.5
            if len(values) > 1
            else 0.0
        )
        print(f"  {metric:<16}{_mean(values):>14.2f}{spread:>14.2f}")

    tools: Counter[str] = Counter()
    terminations: Counter[str] = Counter()
    for group in rows.values():
        for row in group:
            if row.get("reward") is None:
                continue
            stats = measure(row.get("canonical_events") or [])
            tools.update(stats["tools"])  # type: ignore[arg-type]
            terminations[str(stats["termination"])] += 1
    print(f"  terminations    {dict(terminations)}")
    print(f"  tool calls      {dict(tools.most_common(8))}")
    empty = sum(1 for group in rows.values() if not any(r.get("canonical_events") for r in group))
    if empty:
        print(f"  !! {empty} case(s) recorded no events at all -- the channel did not reach them")
    return per_case


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    left_path, right_path = (Path(a) for a in argv)
    left_name, right_name = left_path.stem, right_path.stem
    left, right = load(left_path), load(right_path)
    left_case = describe(left_name, left)
    right_case = describe(right_name, right)

    shared = sorted(set(left_case) & set(right_case))
    if not shared:
        print("\nthe two arms share no measured cases; nothing is paired")
        return 1

    print(f"\npaired cases = {len(shared)}   (per-case means over however many runs each had)")
    print(f"\n{'metric':<16}{left_name:>14}{right_name:>14}{'+':>6}{'-':>6}{'p':>9}")
    for metric in METRICS + ("unparsed", "reward"):
        plus = minus = 0
        for case in shared:
            a, b = left_case[case][metric], right_case[case][metric]
            if a > b:
                plus += 1
            elif b > a:
                minus += 1
        if plus == minus == 0:
            print(f"{metric:<16}{_mean([left_case[c][metric] for c in shared]):>14.2f}"
                  f"{_mean([right_case[c][metric] for c in shared]):>14.2f}"
                  f"{'--':>6}{'--':>6}{'--':>9}")
            continue
        p = binomial_two_sided(plus, minus)
        print(f"{metric:<16}{_mean([left_case[c][metric] for c in shared]):>14.2f}"
              f"{_mean([right_case[c][metric] for c in shared]):>14.2f}"
              f"{plus:>6}{minus:>6}{p:>9.3f}")

    print("\n'+'/'-' count the cases where the left/right arm's per-case mean was higher.")
    print("A difference here is a difference in process, not evidence that either arm is better;")
    print("whether it is an improvement is compare_arms.py's question, and on a saturated task")
    print("set neither arm has the resolution to answer it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
