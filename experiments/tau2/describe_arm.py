"""What one arm actually did: the artifact it built, and how it used it.

A score compares two arms; this says *why* they might differ, which is what a null result
needs in order to mean anything.  "L1 scored the same as L0" has two very different
readings -- the updater's history changed nothing it wrote, or it changed what it wrote and
that changed nothing the agent did -- and only the artifact and the ledger can tell them
apart.

    .scratch/w10/.venv/bin/python experiments/tau2/describe_arm.py .scratch/arms/l1

Reads the arm's own state directory:

* ``lessons/lessons.jsonl``  -- the artifact, with the outcome each lesson came from;
* ``lessons/updates.jsonl``  -- every update, what it wrote and what it cost;
* ``lessons/credits.jsonl``  -- what an update turned out to be worth;
* ``ledger/*.jsonl``         -- the memory lifecycle, in the shared vocabulary.

Nothing here reads a score: the numbers are in the results file and this is the other half
of the story.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path


def _lines(path: Path):
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _route_cards(state_dir: Path) -> tuple[dict, ...]:
    """Cards from the pointer method, which keeps no prose and so has no lesson store.

    Reported here rather than in its own tool because the question `describe_arm` answers --
    what did this arm actually build, and was it ever put in front of the model -- is the same
    question for both shapes, and an arm that printed "0 lessons" while holding nineteen route
    cards would read as an arm that learned nothing.
    """

    for candidate in (state_dir / "routes" / "routes.jsonl", state_dir / "routes.jsonl"):
        if candidate.is_file():
            return tuple(_lines(candidate))
    return ()


def describe(state_dir: Path) -> int:
    lessons_dir = state_dir / "lessons"
    lessons = _lines(lessons_dir / "lessons.jsonl")
    updates = _lines(lessons_dir / "updates.jsonl")
    credits = _lines(lessons_dir / "credits.jsonl")
    cards = _route_cards(state_dir)
    ledger_files = sorted((state_dir / "ledger").glob("*.jsonl")) if (state_dir / "ledger").is_dir() else []

    print(f"arm state: {state_dir}")
    if not lessons and not updates and not cards and not ledger_files:
        print("  nothing recorded here: the method never ran, or ran with a state dir of its own")
        return 1

    # -- the artifact ------------------------------------------------------------------
    if cards:
        passed = sum(1 for card in cards if card.get("outcome") == "passed")
        classes = [len(card.get("classes") or ()) for card in cards]
        queries = [len(card.get("queries") or ()) for card in cards]
        print(f"\nartifact: {len(cards)} route cards ({passed} from passing episodes)")
        print(f"  classes per card = median {int(statistics.median(classes))} "
              f"(min {min(classes)}, max {max(classes)})")
        print(f"  searches recorded per card = median {int(statistics.median(queries))}")
        print(f"  distinct source cases = {len({card.get('source_case') for card in cards})}")
    else:
        print(f"\nartifact: {len(lessons)} lessons from {len(updates)} updates")
    if lessons:
        by_outcome = Counter(lesson["outcome"] for lesson in lessons)
        lengths = [len(lesson["text"]) for lesson in lessons]
        print(f"  source outcomes = {dict(by_outcome)}")
        print(f"  lesson length   = median {int(statistics.median(lengths))} chars "
              f"(min {min(lengths)}, max {max(lengths)})")
        distinct_sources = len({lesson["source_case"] for lesson in lessons})
        print(f"  distinct source cases = {distinct_sources}")
        with_tools = sum(1 for lesson in lessons if lesson.get("tools"))
        print(f"  lessons naming the tools involved = {with_tools}/{len(lessons)}")

    # -- the update process ------------------------------------------------------------
    if updates:
        written = [len(update.get("written") or ()) for update in updates]
        empty = sum(1 for count in written if count == 0)
        tokens = [update["tokens"] for update in updates if update.get("tokens")]
        print(f"\nupdate process: {len(updates)} updates, "
              f"{sum(written)} lessons written")
        print(f"  updates that wrote nothing = {empty}/{len(updates)}"
              + ("   <- an updater that never writes is not the condition it claims"
                 if empty == len(updates) else ""))
        if tokens:
            print(f"  updater tokens = {sum(tokens)} total, median {int(statistics.median(tokens))}/update")
    if credits:
        rewards = [credit["reward"] for credit in credits]
        helped = sum(1 for reward in rewards if reward == 1.0)
        print(f"\ncredit: {len(credits)} updates were followed by a measured episode "
              f"({helped} passed, {len(credits) - helped} failed)")

    # -- how the artifact was used -----------------------------------------------------
    if ledger_files:
        kinds: Counter[str] = Counter()
        injected_chars = 0
        injected_lessons: list[int] = []
        candidates: list[int] = []
        retrieved: list[int] = []
        per_case: dict[str, set[str]] = defaultdict(set)
        for path in ledger_files:
            for event in _lines(path):
                kinds[event["kind"]] += 1
                data = event.get("data") or {}
                if event["kind"] == "injected":
                    injected_chars += data.get("contentChars") or 0
                    injected_lessons.append((data.get("attributes") or {}).get("count") or 0)
                    per_case["injected"].add(event["episodeId"])
                elif event["kind"] == "retrieved":
                    candidates.append((data.get("attributes") or {}).get("candidate_count") or 0)
                    retrieved.append(data.get("contentChars") or 0)
                elif event["kind"] == "mutation_committed":
                    per_case["wrote"].add(event["episodeId"])
        print(f"\nlifecycle over {len(ledger_files)} episodes: {dict(kinds)}")
        if injected_lessons:
            print(f"  turns that injected memory = {len(injected_lessons)}, "
                  f"median {int(statistics.median(injected_lessons))} lessons, "
                  f"{injected_chars} chars total")
            print(f"  episodes with at least one injection = {len(per_case['injected'])}/{len(ledger_files)}")
            if candidates:
                print(f"  retrieval: median {int(statistics.median(candidates))} candidates -> "
                      f"median {int(statistics.median(retrieved))} chars selected")
        else:
            print("  no injection ever happened: the artifact was never put in front of the model")

    print("\nWhat this does not say: whether any of it helped.  That is the results file's job,")
    print("and the two together are what makes a null result interpretable.")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    for target in argv:
        describe(Path(target))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
