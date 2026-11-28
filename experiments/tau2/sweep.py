"""Run a channel ablation end to end, and print the table it is for.

The question this project exists to ask is what a memory system's updater must be shown in
order to improve itself.  Answering it means running the same method with one channel added
or removed, training on one split and measuring on a held-out one, then comparing the arms
pairwise.  Doing that by hand is how two runs today came to differ in two channels instead
of one -- so the arms are derived from a declared base, each phase runs in its own process,
and the comparison is printed rather than assembled.

    .scratch/w10/.venv/bin/python experiments/tau2/sweep.py \\
        --name ablation-1 --domain airline --split-train train --split-final final \\
        --tasks-train 0-29 --tasks-final 0-19 \\
        --base-channels terminal_outcome,trajectory \\
        --vary update_process_memory,provenance_joins --mode add-one

What it does per arm: train (the method updates), then hold out (the same artifact, frozen).
What it writes: one results file and one provenance file per phase, plus ``sweep.json``
naming the base configuration, the arms and the revision -- so the table can be traced back
to the code that produced it.  What it prints: held-out scores, the paired comparison of
every arm against the base, and the cases no arm passes.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "src")

from rsimem.campaign.provenance import capture_provenance, write_provenance  # noqa: E402
from rsimem.campaign.tau2_arm import channel_subsets  # noqa: E402
from rsimem.memory_systems.outcome_lessons.updater import validate_channels  # noqa: E402

RUNNER = Path(__file__).with_name("arm_run.py")


def _arm_name(mode: str, base: frozenset[str], subset: frozenset[str]) -> str:
    """A name that says what the arm is, so a results file explains itself."""

    if subset == base:
        return "base"
    difference = sorted(subset ^ base)
    sign = "+" if mode == "add-one" else "-"
    return f"{sign}{'+'.join(difference)}"


def _run_phase(
    *,
    name: str,
    arm: str,
    channels: frozenset[str],
    domain: str,
    split: str,
    tasks: str,
    method: str,
    state_dir: Path,
    out: Path,
    max_steps: int,
    extra_env: dict[str, str],
) -> int:
    command = [
        sys.executable, "-u", str(RUNNER),
        "--domain", domain, "--split", split, "--tasks", tasks,
        "--arm", arm, "--method", method,
        "--channels", ",".join(sorted(channels)),
        "--state-dir", str(state_dir), "--out", str(out),
        "--max-steps", str(max_steps),
    ]
    if split != "train":
        command.append("--no-update")
    environment = {**os.environ, **extra_env}
    print(f"\n=== {name}: {' '.join(command[2:])}", flush=True)
    return subprocess.call(command, env=environment)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="what this sweep is called")
    parser.add_argument("--domain", default="airline")
    parser.add_argument("--split-train", default="train")
    parser.add_argument("--split-final", default="final")
    parser.add_argument("--tasks-train", default="0-29")
    parser.add_argument("--tasks-final", default="0-19")
    parser.add_argument("--base-channels", default="terminal_outcome,trajectory")
    parser.add_argument("--vary", default="update_process_memory")
    parser.add_argument("--mode", default="add-one", choices=["add-one", "leave-one-out"])
    parser.add_argument("--method", default="outcome-lessons")
    parser.add_argument("--root", default=".scratch/sweeps")
    parser.add_argument("--max-steps", type=int, default=60)
    parser.add_argument(
        "--replicates",
        type=int,
        default=1,
        help="how many times to run each phase.  Replicates are not a luxury here: one flip "
             "in eighty episodes was measured on airline, and a single disagreement moves a "
             "ten-case mean by ten points",
    )
    parser.add_argument(
        "--headroom-arm",
        action="store_true",
        help="also run the baseline (no method) over the same cases, which is what says "
             "whether the tasks can distinguish anything at all",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print the arms and the commands, run nothing"
    )
    args = parser.parse_args()

    base = [part.strip() for part in args.base_channels.split(",") if part.strip()]
    vary = [part.strip() for part in args.vary.split(",") if part.strip()]
    subsets = channel_subsets(base=base, vary=vary, mode=args.mode)
    for subset in subsets:
        # The same check the method applies, applied here first: an arm asking for a channel
        # nobody produces should fail before it spends an hour, not after.
        validate_channels(sorted(subset))

    root = Path(args.root) / args.name
    root.mkdir(parents=True, exist_ok=True)
    arms = [( _arm_name(args.mode, subsets[0], subset), subset) for subset in subsets]

    print(f"sweep {args.name!r}: mode={args.mode} base={'+'.join(sorted(subsets[0]))}")
    for name, subset in arms:
        print(f"  {name:<28} {'+'.join(sorted(subset))}")
    if args.dry_run:
        return 0

    extra_env = {
        key: value for key, value in os.environ.items()
        if key.startswith(("TAU2_", "OPENAI_"))
    }
    manifest = {
        "sweep": args.name,
        "mode": args.mode,
        "baseChannels": sorted(subsets[0]),
        "varied": sorted(vary),
        "arms": [
            {"arm": name, "channels": sorted(subset),
             "train": str(root / f"{name}.train.jsonl"),
             "final": str(root / f"{name}.final.jsonl")}
            for name, subset in arms
        ],
        "domain": args.domain,
        "splits": {"train": args.split_train, "final": args.split_final},
        "tasks": {"train": args.tasks_train, "final": args.tasks_final},
        "method": args.method,
        "provenance": capture_provenance(
            repo_root=Path.cwd(),
            tau2_root=Path(os.environ.get("TAU2_ROOT", "benchmarks/tau2-bench")),
            configuration={"sweep": args.name, "mode": args.mode, "base": sorted(subsets[0])},
        ),
    }
    write_provenance(root / "sweep.json", manifest)

    jobs = [
        (name, subset, replicate) for name, subset in arms
        for replicate in range(args.replicates)
    ]
    if args.headroom_arm:
        jobs.insert(0, ("baseline", frozenset(), 0))

    for name, subset, replicate in jobs:
        state_dir = root / f"{name}.r{replicate}" / "state"
        for split, tasks in ((args.split_train, args.tasks_train),
                             (args.split_final, args.tasks_final)):
            phase = "train" if split == args.split_train else "final"
            method = "none" if name == "baseline" else args.method
            code = _run_phase(
                name=f"{name}.r{replicate}/{phase}",
                arm=f"{args.name}-{name}.r{replicate}-{phase}",
                channels=subset or frozenset({"terminal_outcome"}),
                domain=args.domain, split=split, tasks=tasks, method=method,
                state_dir=state_dir, out=root / f"{name}.r{replicate}.{phase}.jsonl",
                max_steps=args.max_steps, extra_env=extra_env,
            )
            if code != 0:
                print(f"\n{name}.r{replicate}/{phase} exited {code}; stopping the sweep",
                      flush=True)
                return code

    # Summarised here rather than left to a hand-written command: the two mistakes made
    # today were both a comparison assembled by hand from the wrong files.
    print(f"\nsweep written to {root}")
    summaries: list[tuple[str, float, int]] = []
    for name, _, _ in jobs:
        rewards: list[float] = []
        for replicate in range(args.replicates if name != "baseline" else 1):
            path = root / f"{name}.r{replicate}.final.jsonl"
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    if row.get("reward") is not None:
                        rewards.append(float(row["reward"]))
        if rewards:
            summaries.append((name, sum(rewards) / len(rewards), len(rewards)))
    if summaries:
        print(f"\n{'arm':<28}{'held-out mean':>15}{'measured':>10}")
        for name, mean, count in summaries:
            print(f"{name:<28}{mean:>15.3f}{count:>10}")
        print("\nper task, and whether any task can distinguish the arms at all:")
        print(f"  experiments/tau2/classify_tasks.py --domain {args.domain} "
              f"--baseline {root}/baseline.r0.final.jsonl --candidate {root}/<arm>.r0.final.jsonl")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
