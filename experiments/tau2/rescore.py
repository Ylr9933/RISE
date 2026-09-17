"""Score a stored episode again -- after a judge outage, or with a different judge.

Scoring is the step that fails for reasons the episode had nothing to do with, and the step
whose *judge* may need changing afterwards: retail's reward includes an NL assertion judged
by a model tau2 pins to one our endpoints do not serve.  Both need the trajectory to outlive
the process that produced it, which is why `--save-trajectories` writes each episode before
it is scored.

    # recover episodes whose scoring failed
    .scratch/w10/.venv/bin/python experiments/tau2/rescore.py <trajectory-dir> --out <jsonl>

    # measure how often the judge disagrees with itself on one trajectory
    ... --repeats 5 --agreement

`--agreement` is the measurement that decides how much retail's numbers can be trusted: the
judge is a language model, so the same trajectory scored twice is not guaranteed to get the
same reward, and a judge that flips often sets a noise floor above the effect being measured.
Airline's floor was measured at about one flip in eighty episodes; retail's cannot be assumed
to be the same, because it is scored by a model.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, "src")

from rsimem.benchmarks.tau2.adapter import Tau2BenchmarkAdapter  # noqa: E402
from rsimem.run_contract import BenchmarkSplit, BenchmarkTaskRequest  # noqa: E402


def _request_for(case_id: str, *, domain: str, tool_budget: int = 64, max_turns: int = 100):
    """A request carrying only what scoring needs: the case identity."""

    return BenchmarkTaskRequest(
        case_id=case_id,
        split=BenchmarkSplit.FINAL,
        task_template_id="tau2-template.rescore",
        seed="tau2-seed.rescore",
        tool_budget=tool_budget,
        max_turns=max_turns,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trajectories", help="a directory written by --save-trajectories")
    parser.add_argument("--domain", default="airline")
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument(
        "--agreement", action="store_true", help="report how often repeats disagreed"
    )
    args = parser.parse_args()

    root = Path("benchmarks/tau2-bench")
    adapter = Tau2BenchmarkAdapter(root, args.domain)
    directory = Path(args.trajectories)
    files = sorted(directory.glob("*.json"))
    if not files:
        print(f"no stored episodes under {directory}")
        return 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    with out.open("w", encoding="utf-8") as handle:
        for path in files:
            case_id = path.stem
            request = _request_for(case_id, domain=args.domain)
            try:
                result = adapter.load_episode(path)
            except Exception as error:
                print(f"  {case_id[-8:]}: cannot be read ({error})")
                continue
            rewards: list[float | None] = []
            for _ in range(max(args.repeats, 1)):
                try:
                    rewards.append(float(adapter.score(result, request).reward))
                except Exception as error:
                    rewards.append(None)
                    print(f"  {case_id[-8:]}: scoring failed ({type(error).__name__})")
            scored = [reward for reward in rewards if reward is not None]
            row = {
                "case_id": case_id,
                "domain": args.domain,
                "termination": getattr(
                    result.termination_reason, "value", str(result.termination_reason)
                ),
                "harness_error": result.harness_error,
                "reward": scored[0] if scored else None,
                "rewards": rewards,
                "repeats": len(rewards),
            }
            rows.append(row)
            handle.write(json.dumps(row, ensure_ascii=True) + "\n")
            handle.flush()

    scored_rows = [row for row in rows if row["reward"] is not None]
    print(f"\n{len(scored_rows)} of {len(rows)} episodes scored, written to {out}")
    if scored_rows:
        mean = sum(row["reward"] for row in scored_rows) / len(scored_rows)
        print(f"mean reward over the stored episodes = {mean:.3f}")

    if args.agreement and args.repeats > 1:
        flips = [row for row in rows if len(set(row["rewards"])) > 1]
        print(f"\nrepeats = {args.repeats}")
        print(f"trajectories the judge disagreed with itself on = {len(flips)}/{len(rows)}"
              f"  ({len(flips) / max(len(rows), 1):.0%})")
        for row in flips[:8]:
            print(f"  {row['case_id'][-8:]}: {row['rewards']}")
        if not flips:
            print("  the judge was stable on every stored trajectory")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
