"""How two arms' memories differ, which is what makes a null result interpretable.

The last L-axis reading came out flat, and the question that decided what to do about it was
whether the two arms had built *different artifacts* or merely similar-sized ones.  Answering
that by eye meant reading two `describe_arm` outputs side by side and comparing counts -- which
can only ever say "ninety lessons each", never "these two lessons and no others".

    .scratch/w10/.venv/bin/python experiments/tau2/diff_arms.py <state-a> <state-b>

Lesson identity is a hash of the lesson's own text and origin, so the comparison is exact:
what both arms learned, what only one did, and -- for the operator the channel gates -- which
lessons one arm retired that the other kept.  Those are the differences a score can only
reflect, not explain.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _lessons(state: Path) -> dict[str, dict]:
    return {entry["lesson_id"]: entry for entry in _lines(state / "lessons" / "lessons.jsonl")}


def _retired(state: Path) -> set[str]:
    return {entry["lesson_id"] for entry in _lines(state / "lessons" / "retirements.jsonl")}


def _updates(state: Path) -> list[dict]:
    return _lines(state / "lessons" / "updates.jsonl")


def _sample(text: str, width: int = 96) -> str:
    collapsed = " ".join(text.split())
    return collapsed[:width] + ("…" if len(collapsed) > width else "")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    left, right = Path(argv[0]), Path(argv[1])
    a, b = _lessons(left), _lessons(right)

    print(f"A = {left}   ({len(a)} lessons)")
    print(f"B = {right}   ({len(b)} lessons)")

    shared = set(a) & set(b)
    only_a = set(a) - set(b)
    only_b = set(b) - set(a)
    print(f"\nshared = {len(shared)}   only A = {len(only_a)}   only B = {len(only_b)}")
    print(f"overlap = {len(shared) / max(len(a | b), 1):.0%} of the union")

    for label, ids, table in (("only A", only_a, a), ("only B", only_b, b)):
        if not ids:
            continue
        print(f"\n--- {label} ({len(ids)})")
        for lesson_id in sorted(ids, key=lambda i: table[i].get("created_at", ""))[:8]:
            entry = table[lesson_id]
            print(f"  [{entry['outcome']:<6} {entry.get('source_case', '?')[-8:]}] "
                  f"{_sample(entry['text'])}")
        if len(ids) > 8:
            print(f"  … and {len(ids) - 8} more")

    retired_a, retired_b = _retired(left), _retired(right)
    if retired_a or retired_b:
        print(f"\nretired: A={len(retired_a)} B={len(retired_b)}")
        print(f"  retired by A only: {len(retired_a - retired_b)}")
        print(f"  retired by B only: {len(retired_b - retired_a)}"
              "   <- the operator the extra channel gates")
    else:
        print("\nretired: neither arm retired anything")

    updates_a, updates_b = _updates(left), _updates(right)
    tokens_a = sum(u.get("tokens") or 0 for u in updates_a)
    tokens_b = sum(u.get("tokens") or 0 for u in updates_b)
    print(f"\nupdates: A={len(updates_a)} ({tokens_a} tokens)  "
          f"B={len(updates_b)} ({tokens_b} tokens)")

    if not only_a and not only_b:
        print("\nThe two arms learned exactly the same lessons.  A difference in score cannot "
              "then be attributed to what they knew -- only to how it was used, or to noise.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
