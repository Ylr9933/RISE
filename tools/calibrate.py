#!/usr/bin/env python3
"""Calibration pass: score the base harness on the task pool, then freeze the split.

    python3 tools/calibrate.py --pool tools/rrsi/tb21_registry.json \\
        --attempts 20 --held-out 30 --out runs/calibration.json

Three passes, in this order and for these reasons:

    score      the base harness on every task in the pool, unevolved, k attempts each
    select     keep the tasks whose baseline INTERVAL lies inside the band
    split      allocate the kept tasks, spreading baseline over both halves

The middle pass decides whether the rest is meaningful. Selecting on a point estimate
selects for having measured high -- along the study's own predictor -- so a task is kept only
when its interval fits inside the band, and the tasks whose interval straddles an edge are
reported as undecided. A pool that returns too few decidable tasks is a finding about the
pool, not a reason to relax the rule.

**Nothing here is scored on a candidate.** The pass runs the base harness, because a task
chosen for a candidate's benefit would be chosen for the treatment and the two arms would
then face different task sets.

The output is frozen: task names, baselines, intervals and the attempt count are written to a
file, so a run can be reproduced and so a task set that changed between runs is visible
rather than silent.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "src"))

from rise.measure.band import WORKABLE_BAND                         # noqa: E402
from rise.probe.selection import (                                  # noqa: E402
    Measured,
    allocate,
    render,
    select,
)


def pool_tasks(registry_path: pathlib.Path) -> list[str]:
    """Every task in a registry, tagged with the source it came from.

    Tagged because the recommended pool is two sources and a task name alone does not say
    which registry to run it from -- `harbor --task` needs the dataset and the registry path,
    and two sources can in principle share a task name. The tag is what keeps `--scores`
    files comparable between a single-source and a multi-source pass.
    """
    entry = json.loads(registry_path.read_text())[0]
    suite = f"{entry['name']}@{entry['version']}"
    return sorted(f"{suite}|{t['name']}" for t in entry["tasks"])


def parse_pool_entry(entry: str) -> tuple[str, str]:
    """(suite, task) from a pool entry, for the single-source form without a tag."""
    suite, _, task = entry.partition("|")
    if not task:
        return "", suite
    return suite, task


def _resolved_attempts(logs: pathlib.Path) -> int | None:
    """How many attempts passed, read from Harbor's own results.

    Read rather than recomputed: a script that decided success itself would be scoring the
    agent, and the design lists scoring as the platform's.

    The schema was read off a real run rather than guessed. The first draft looked for an
    `n_resolved` field that does not exist, which would have reported every task as zero
    successes -- indistinguishable from a harness that cannot do any of them, and the most
    expensive possible way to be wrong about a calibration pass.
    """
    for path in sorted(logs.rglob("result.json")):
        try:
            data = json.loads(path.read_text())
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        evals = (data.get("stats") or {}).get("evals") or {}
        for payload in evals.values():
            rewards = ((payload or {}).get("reward_stats") or {}).get("reward") or {}
            if not isinstance(rewards, dict):
                continue
            total = 0
            for value, trials in rewards.items():
                try:
                    solved = float(value) > 0.0
                except (TypeError, ValueError):
                    solved = False
                if solved:
                    total += len(trials) if isinstance(trials, list) else 1
            return total
    return None


def outcomes_by_task(logs: pathlib.Path) -> dict[str, dict]:
    """Per-task outcome from a job directory: reward, or the error that prevented one.

    Three outcomes, kept apart because they call for different responses and look identical
    in an aggregate:

        reward > 0     the harness solved it
        reward == 0    the harness ran and did not solve it
        error          the trial never produced a score

    **The third must not become the second.** An environment timeout or a killed agent
    recorded as a zero is a task the harness "cannot do", which is exactly the reading the
    calibration exists to avoid -- a pool would shrink because Docker was slow, and the
    shortfall would be reported as a property of the harness.

    The schema was read off a real run rather than guessed: rewards live under
    `stats.evals.<key>.reward_stats.reward`, and an errored trial has `reward: null` with an
    `exception_info`. The first draft looked for an `n_resolved` field that does not exist.
    """
    out: dict[str, dict] = {}
    for path in sorted(logs.rglob("result.json")):
        try:
            data = json.loads(path.read_text())
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue

        name = data.get("task_name")
        if isinstance(name, str) and name:
            exception = data.get("exception_info") or {}
            reward = data.get("reward")
            entry = out.setdefault(name, {"rewards": [], "errors": []})
            if reward is None and exception:
                entry["errors"].append(str(exception.get("exception_type") or "unknown"))
            elif reward is not None:
                entry["rewards"].append(float(reward))

        evals = (data.get("stats") or {}).get("evals") or {}
        for payload in evals.values():
            rewards = ((payload or {}).get("reward_stats") or {}).get("reward") or {}
            for value, trials in rewards.items():
                for trial in (trials if isinstance(trials, list) else []):
                    task = str(trial).split("__")[0]
                    entry = out.setdefault(task, {"rewards": [], "errors": []})
                    try:
                        entry["rewards"].append(float(value))
                    except (TypeError, ValueError):
                        entry["errors"].append("unparseable reward")

        exceptions = (data.get("stats") or {}).get("evals") or {}
        for payload in exceptions.values():
            for kind, trials in ((payload or {}).get("exception_stats") or {}).items():
                for trial in (trials if isinstance(trials, list) else []):
                    task = str(trial).split("__")[0]
                    entry = out.setdefault(task, {"rewards": [], "errors": []})
                    entry["errors"].append(str(kind))
    return out


def summary(outcomes: dict[str, dict]) -> dict:
    """The pilot's landing points, with errors reported as errors rather than as zeros."""
    solved = {t: max(v["rewards"]) for t, v in outcomes.items() if v["rewards"]}
    errored = {t: v["errors"] for t, v in outcomes.items() if v["errors"]}
    return {"n_tasks": len(outcomes),
            "n_scored": sum(1 for v in outcomes.values() if v["rewards"]),
            "n_errored": len(errored),
            "solved": solved,
            "errored": errored,
            "mean_reward_of_scored": (sum(solved.values()) / len(solved)) if solved else None}


def run_harbor(*, task: str, attempts: int, registry: pathlib.Path, dataset: str,
               agent_import_path: str, logs: pathlib.Path,
               concurrency: int = 4) -> tuple[int, str]:
    """One task, `attempts` trials. Returns (successes, note).

    Harbor's own tests decide success, which is what makes the score a held-fixed item rather
    than an intention.

    The flags were checked against `harbor run --help` rather than guessed, because the first
    draft guessed and got two wrong: the task filter is `--task-name` and the output directory
    is `--jobs-dir`. A wrong flag does not fail loudly here -- harbor would exit non-zero and
    the task would be recorded as zero successes, which reads as a task the harness cannot do.
    """
    command = [
        "harbor", "run", "-d", dataset,
        "--registry-path", str(registry),
        "--task-name", task,
        "--n-attempts", str(attempts),
        "--n-concurrent", str(min(concurrency, attempts)),
        "--agent-import-path", agent_import_path,
        "--jobs-dir", str(logs),
        "--quiet",
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=7200)
    except subprocess.TimeoutExpired:
        return 0, "timeout after 2 hours"
    except FileNotFoundError:
        return 0, "harbor is not on PATH"
    if proc.returncode != 0:
        return 0, f"harbor exited {proc.returncode}: {(proc.stderr or '')[-200:]}"
    resolved = _resolved_attempts(logs)
    if resolved is None:
        return 0, "no results file found under the logs directory"
    return resolved, ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool", action="append",
                        default=None,
                        help="a registry to take tasks from. Repeated for a multi-source pool, "
                             "which the recommended composition needs: Terminal-Bench alone "
                             "requires 56%% of its tasks to be placeable and the "
                             "effective-band finding says not to assume that")
    parser.add_argument("--dataset", default="terminal-bench@2.1")
    parser.add_argument("--agent-import-path", default="harness.agent:HarnessAgent")
    parser.add_argument("--attempts", type=int, default=20,
                        help="trials per task. A task needs about 35 attempts at zero "
                             "successes before it can be called too hard rather than "
                             "undecided, so a small count produces no exclusions and many "
                             "undecided tasks")
    parser.add_argument("--held-out", type=int, default=30)
    parser.add_argument("--minimum-held-in", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--out", default="runs/calibration.json")
    parser.add_argument("--scores", default=None,
                        help="read counts from a JSON file instead of running Harbor, so the "
                             "selection and split can be exercised without a platform")
    args = parser.parse_args()

    registries = [pathlib.Path(p) for p in (args.pool or ["tools/rrsi/tb21_registry.json"])]
    tasks: list[str] = []
    for registry in registries:
        found = pool_tasks(registry)
        print(f"pool source: {len(found)} tasks from {registry}", file=sys.stderr)
        tasks.extend(found)
    if len(registries) > 1:
        print(f"pool: {len(tasks)} tasks across {len(registries)} sources", file=sys.stderr)

    registries_by_suite = {}
    for registry in registries:
        entry = json.loads(registry.read_text())[0]
        registries_by_suite[f"{entry['name']}@{entry['version']}"] = registry

    if args.scores:
        raw = json.loads(pathlib.Path(args.scores).read_text())
        measured = [Measured(t, successes=int(raw[t]["successes"]),
                             trials=int(raw[t]["trials"]))
                    for t in tasks if t in raw]
        missing = [t for t in tasks if t not in raw]
        if missing:
            print(f"note: {len(missing)} pool tasks have no score and are unmeasured",
                  file=sys.stderr)
    else:
        logs = pathlib.Path("runs/calibration_logs")
        measured = []
        started = time.time()
        for index, task in enumerate(tasks, start=1):
            suite, task_name = parse_pool_entry(task)
            successes, note = run_harbor(task=task_name, attempts=args.attempts,
                                         registry=registries_by_suite.get(suite, registries[0]),
                                         dataset=suite or args.dataset,
                                         agent_import_path=args.agent_import_path,
                                         logs=logs / task_name,
                                         concurrency=args.concurrency)
            measured.append(Measured(task, successes=successes, trials=args.attempts,
                                     error=note))
            rate = (time.time() - started) / index
            print(f"  [{index}/{len(tasks)}] {task}: {successes}/{args.attempts}"
                  + (f"  ({note})" if note else "")
                  + f"   eta {(len(tasks) - index) * rate / 60:.0f} min", file=sys.stderr)

    selection = select(measured, band=WORKABLE_BAND)
    print(render(selection), file=sys.stderr)

    kept = [m for m in measured if m.task in set(selection.kept)]
    split = allocate(kept, held_out=args.held_out, minimum_held_in=args.minimum_held_in)
    print(render(split), file=sys.stderr)

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "pool": [str(r) for r in registries], "dataset": args.dataset,
        "attempts_per_task": args.attempts, "band": list(WORKABLE_BAND),
        "selection": selection.as_dict(),
        "measured": [{"task": m.task, "successes": m.successes, "trials": m.trials,
                      "baseline": m.baseline, "interval": list(m.interval),
                      "error": m.error} for m in measured],
        "split": split.as_dict(),
    }, indent=1))

    needed = args.held_out + args.minimum_held_in
    if selection.n_kept < needed:
        print(f"\nNOT RUNNABLE: {selection.n_kept} decidable tasks, {needed} needed. The "
              "response is a second task source, not a bigger attempt budget on this one.",
              file=sys.stderr)
        return 2
    print(f"\nfrozen: {len(split.held_in)} held-in / {len(split.held_out)} held-out "
          f"-> {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
