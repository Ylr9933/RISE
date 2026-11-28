"""Ask the updater what it learns from stored episodes, without running any.

The method's *operator* -- the step that turns one finished episode into lessons -- is the part
of a memory system that RSIMem exists to make visible, and it is also the easiest part to study:
it needs an episode, not a benchmark.  Every episode this campaign has run with
``--save-trajectories`` is on disk, so the same episode can be put in front of the updater under
different channel sets, with different updater models, as many times as anyone likes, and at a
cost of a few seconds per call instead of a few hundred.

That is what this does.  It is a *diagnostic*, not an arm: nothing here enters a results file,
no benchmark state moves, and the lessons it collects are written to its own directory so they
can be read rather than scored.

    # what does the updater see in an episode where the database was right and the score zero?
    .scratch/w10/.venv/bin/python experiments/tau2/updater_probe.py \\
        --episodes .scratch/pilots/oracle_a.jsonl --trajectories .scratch/arms/oracle_a/trajectories \\
        --channels terminal_outcome,trajectory --out .scratch/probe/trajectory.jsonl

    # the same episodes with the event channel added
    ... --channels terminal_outcome,trajectory,canonical_events --out .scratch/probe/events.jsonl

The two outputs are compared by reading them; ``--compare`` prints them side by side so the
comparison is not a memory exercise.  What it answers is narrow and worth stating narrowly:
*whether the operator writes a different lesson when it is given a typed view of the episode*
-- not whether that lesson would have helped.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "src")

from rsimem.benchmarks.tau2.events import canonical_events  # noqa: E402
from rsimem.memory_systems.outcome_lessons import OutcomeLessonMemory  # noqa: E402
from rsimem.memory_systems.outcome_lessons.updater import HttpLessonWriter  # noqa: E402

AGENT_BASE_URL = os.environ.get("TAU2_AGENT_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or ""
AGENT_API_KEY = os.environ.get("TAU2_AGENT_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
UPDATER_MODEL = os.environ.get("TAU2_UPDATER_LLM", "deepseek-flash")


def _transcript(payload: dict) -> list[dict]:
    """The stored episode as the transcript channel would have captured it live.

    Rebuilt in the same shape ``OutcomeLessonMemory._record_turn`` writes, so the probe asks
    the updater exactly what an episode would have: the user's words, the agent's words and
    calls, and the tool results.
    """

    transcript: list[dict] = []
    for message in payload.get("messages") or ():
        role = message.get("role")
        if role == "user":
            content = message.get("content") or ""
            if content:
                transcript.append({"role": "user", "content": content})
        elif role == "assistant":
            calls = [
                {
                    "name": (call.get("function") or {}).get("name"),
                    "arguments": str((call.get("function") or {}).get("arguments")),
                }
                for call in (message.get("tool_calls") or [])
            ]
            if message.get("content") or calls:
                transcript.append(
                    {"role": "assistant", "content": message.get("content") or "",
                     "tool_calls": calls}
                )
        elif role == "tool":
            transcript.append({"role": "tool", "content": message.get("content") or ""})
    return transcript


def probe(
    *,
    rows: list[dict],
    trajectories: Path | None,
    channels: list[str],
    out: Path,
    limit: int,
    state_dir: Path,
) -> int:
    writer = HttpLessonWriter(
        base_url=AGENT_BASE_URL, api_key=AGENT_API_KEY, model=UPDATER_MODEL, limit=limit
    )
    memory = OutcomeLessonMemory(state_dir=state_dir, writer=writer, channels=channels,
                                 inject_limit=0, lesson_limit=limit)
    written = 0
    with out.open("w", encoding="utf-8") as handle:
        for row in rows:
            case_id = str(row["case_id"])
            payload = None
            if trajectories is not None:
                path = trajectories / f"{case_id}.json"
                if path.is_file():
                    payload = json.loads(path.read_text(encoding="utf-8"))
            events = list(row.get("canonical_events") or ())
            if not events and payload is not None:
                events = list(canonical_events(payload))
            if payload is not None:
                memory.transcripts[case_id] = _transcript(payload)
            memory.current_case = case_id
            record = {
                "case_id": case_id,
                "reward": row.get("reward"),
                "db_match": row.get("db_match"),
                "criteria": row.get("criteria") or {},
                "channels": channels,
            }
            try:
                lessons = memory.observe(
                    case_id=case_id,
                    outcome={
                        "result": "passed" if row.get("reward") == 1.0 else "failed",
                        "reward": row.get("reward"),
                        "database_match": row.get("db_match"),
                        "termination": row.get("termination"),
                    },
                    trajectory={
                        "tools": list(row.get("tools") or ()),
                        "steps": row.get("step_count"),
                        "errors": row.get("num_errors"),
                    },
                    canonical_events=events,
                    resource_telemetry={
                        "wall_seconds": row.get("wall_seconds"),
                        "tool_calls": row.get("tool_calls"),
                        "messages": row.get("messages"),
                    },
                )
            except Exception as error:
                record["error"] = f"{type(error).__name__}: {error}"
                print(f"  {case_id[-8:]}: {record['error'][:120]}")
                handle.write(json.dumps(record, ensure_ascii=True) + "\n")
                continue
            record["lessons"] = [lesson.text for lesson in lessons]
            written += len(lessons)
            handle.write(json.dumps(record, ensure_ascii=True) + "\n")
            handle.flush()
            print(f"  {case_id[-8:]} reward={row.get('reward')} -> {len(lessons)} lesson(s)")
    return written


def show(path: Path) -> None:
    print(f"\n=== {path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        print(f"\n[{record['case_id'][-8:]}] reward={record['reward']} db={record.get('db_match')}"
              f" criteria={record.get('criteria')}")
        for lesson in record.get("lessons") or ():
            print(f"   - {lesson}")
        if record.get("error"):
            print(f"   !! {record['error'][:160]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", nargs="+", required=True,
                        help="results files whose rows name the episodes to replay")
    parser.add_argument("--trajectories", default=None,
                        help="directory written by --save-trajectories, for the transcript channel")
    parser.add_argument("--channels", default="terminal_outcome,trajectory")
    parser.add_argument("--out", required=True)
    parser.add_argument("--state-dir", default=None,
                        help="where the probe's own lesson store lives; one per channel set")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--compare", default=None, help="another probe output to print beside this one")
    args = parser.parse_args()

    rows: list[dict] = []
    for name in args.episodes:
        for line in Path(name).read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    channels = [part.strip() for part in args.channels.split(",") if part.strip()]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    state_dir = Path(args.state_dir or out.with_suffix(""))
    print(f"replaying {len(rows)} episode(s) through channels={channels} model={UPDATER_MODEL}")
    total = probe(
        rows=rows,
        trajectories=Path(args.trajectories) if args.trajectories else None,
        channels=channels,
        out=out,
        limit=args.limit,
        state_dir=state_dir,
    )
    print(f"\n{total} lesson(s) written to {out}")
    show(out)
    if args.compare:
        show(Path(args.compare))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
