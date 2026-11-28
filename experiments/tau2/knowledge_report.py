"""Did the agent read the documents the task needed?  The banking domain's own diagnostic.

``banking_knowledge`` is the one tau2 domain that states which documents each task requires
(``required_documents``, median nine of 698).  That field turns "is this domain retrieval-bound
or application-bound?" from an opinion into a measurement:

* a task the agent **failed with low recall** is retrieval-bound -- it never saw the rules, so a
  method that learns *where to look* has something to do;
* a task the agent **failed with high recall** is application-bound -- it read everything and
  still got it wrong, which is the same capability wall airline's hard set showed.

The distinction decides whether the method's contribution can exist here at all, and it costs
nothing: the retrieved documents are already in the trajectory, because the search tool prints
their ids.

Two of tau2's retrieval variants make recall true by construction rather than by measurement,
and the report says so instead of printing a number it did not measure:

* ``golden_retrieval`` inlines the required documents in the agent's prompt -- recall is 1.0,
  and it is the ceiling;
* ``no_knowledge`` exposes no corpus at all -- recall is 0.0, and it is the floor.

    .scratch/w10/.venv/bin/python experiments/tau2/knowledge_report.py \\
        --results .scratch/pilots/bank_bm25.jsonl \\
        --results .scratch/pilots/bank_golden_retrieval.jsonl \\
        --results .scratch/pilots/bank_no_knowledge.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, "src")

DOC_ID = re.compile(r"doc_[a-z0-9_()]+")
ORDINAL = re.compile(r"_\d{3}$")


def document_class(document_id: str) -> str:
    """The class half of an id: the part that can transfer between tasks."""

    return ORDINAL.sub("", str(document_id))

#: Recalls that are not measurements.  Printed as such, because a table that silently showed
#: 0.00 for the leg whose whole point is that it never sees a document would read as a finding.
BY_CONSTRUCTION = {"golden_retrieval": 1.0, "full_kb": 1.0, "no_knowledge": 0.0}


def _required_documents(tasks_path: Path) -> dict[str, tuple[str, ...]]:
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    return {str(task["id"]): tuple(task.get("required_documents") or ()) for task in tasks}


#: Where the port marks the documents it retrieved on the method's behalf.  Kept in step with
#: ``hermes_tau2_toolset.PREFETCH_HEADER`` by a test rather than by memory.
PREFETCH_HEADER = "<additionally retrieved>"


def _retrieved(payload: dict) -> set[str]:
    """Every document id the episode shows the agent, from tool results and inlined prompts."""

    return _split_retrieved(payload)[0] | _split_retrieved(payload)[1]


def _split_retrieved(payload: dict) -> tuple[set[str], set[str]]:
    """``(the agent found these itself, the method handed it these)``.

    The distinction is the whole question for an arm that acts on retrieval: a method whose
    prefetch contains none of the documents the task needed has not been ignored by the agent,
    it has been wrong -- and those two failures call for opposite next steps.
    """

    own: set[str] = set()
    handed: set[str] = set()
    for message in payload.get("messages") or ():
        content = message.get("content")
        if not isinstance(content, str):
            continue
        if PREFETCH_HEADER in content:
            before, _, after = content.partition(PREFETCH_HEADER)
            own.update(DOC_ID.findall(before))
            handed.update(DOC_ID.findall(after))
        else:
            own.update(DOC_ID.findall(content))
    return own, handed


def _variant(results: Path) -> str | None:
    provenance = results.with_suffix(results.suffix + ".provenance.json")
    if not provenance.is_file():
        return None
    try:
        payload = json.loads(provenance.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    configuration = payload.get("configuration") or {}
    return configuration.get("retrieval_config")


def _trajectories_for(results: Path, arm: str, override: Path | None) -> Path:
    """Where an arm's stored episodes are.

    Three sources, in order of authority, because guessing here fails *silently*: a table that
    found no stored episode reports every failure as unclassified rather than saying it looked
    in the wrong place.  The provenance file records the state directory the run actually used
    (a frozen arm is named ``bank-frozen-L1`` and writes to ``bank_mem_L1``, so the name alone
    is not enough); then an explicit override; then the name, normalised.
    """

    if override is not None:
        return override
    provenance = results.with_suffix(results.suffix + ".provenance.json")
    if provenance.is_file():
        try:
            recorded = (json.loads(provenance.read_text(encoding="utf-8"))
                        .get("configuration") or {}).get("state_dir")
        except (OSError, json.JSONDecodeError):
            recorded = None
        if recorded and (Path(recorded) / "trajectories").is_dir():
            return Path(recorded) / "trajectories"
    root = Path(".scratch/arms")
    candidates = [root / arm, root / arm.replace("-", "_"), root / arm.replace("_", "-")]
    for candidate in candidates:
        if (candidate / "trajectories").is_dir():
            return candidate / "trajectories"
    normalised = arm.replace("-", "_")
    for parent in sorted(root.glob("*/trajectories")):
        if parent.parent.name.replace("-", "_") == normalised:
            return parent
    return root / arm / "trajectories"


def report(results: Path, required: dict[str, tuple[str, ...]], override: Path | None) -> None:
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        print(f"\n{results.name}: no rows yet")
        return
    arm = str(rows[0].get("arm") or "")
    variant = _variant(results)
    trajectories = _trajectories_for(results, arm, override)

    print(f"\n=== {results.name}   arm={arm}   retrieval_config={variant or 'unknown'}")
    fixed = BY_CONSTRUCTION.get(variant or "")
    if fixed is not None:
        print(f"    recall is {fixed:.2f} by construction for this variant, not measured")

    recalls: list[float] = []
    handed_recalls: list[float] = []
    class_hits: list[float] = []
    own_only: list[float] = []
    measured_rewards: list[float] = []
    retrieval_bound: list[str] = []
    application_bound: list[str] = []
    for row in rows:
        if row.get("reward") is None:
            continue
        measured_rewards.append(float(row["reward"]))
        path = trajectories / f"{row['case_id']}.json"
        if not path.is_file():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        wanted = required.get(str(payload.get("task_id")), ())
        if not wanted:
            continue
        own, handed = _split_retrieved(payload)
        wanted_set = set(wanted)
        if fixed is not None:
            recall = fixed
        else:
            recall = len(wanted_set & (own | handed)) / len(wanted)
        recalls.append(recall)
        if handed:
            handed_recalls.append(len(wanted_set & handed) / len(wanted))
            own_only.append(len(wanted_set & own) / len(wanted))
            # Right class, wrong document, or the wrong part of the corpus entirely?  A
            # prefetch that reaches the right class and misses the ordinal is a ranking
            # problem; one that reaches no required class at all never aimed at the answer.
            wanted_classes = {document_class(doc) for doc in wanted_set}
            handed_classes = {document_class(doc) for doc in handed}
            class_hits.append(
                len(wanted_classes & handed_classes) / len(wanted_classes) if wanted_classes else 0.0
            )
        if row["reward"] != 1.0:
            (retrieval_bound if recall < 0.5 else application_bound).append(
                f"{payload.get('task_id')}({recall:.2f})"
            )

    if recalls:
        print(f"    required-document recall: mean {statistics.mean(recalls):.2f} "
              f"over {len(recalls)} episode(s), min {min(recalls):.2f}")
    if handed_recalls:
        print(f"    of that, the method handed it: mean {statistics.mean(handed_recalls):.2f} "
              f"over {len(handed_recalls)} episode(s) with a prefetch")
        if class_hits:
            print(f"    required document *classes* the prefetch reached: "
                  f"mean {statistics.mean(class_hits):.2f}"
                  + ("   <- it never aimed at the right part of the corpus"
                     if statistics.mean(class_hits) == 0 else ""))
        print(f"    the agent's own searches alone: mean {statistics.mean(own_only):.2f} "
              f"on those same episodes  "
              f"({len([v for v in own_only if v == 0.0])} of them would have found *none* "
              f"of the required documents)")
    if measured_rewards:
        print(f"    reward: {sum(1 for r in measured_rewards if r == 1.0)}/{len(measured_rewards)}")
    print(f"    failures with low recall  (retrieval-bound):   {len(retrieval_bound)}"
          + (f"  {', '.join(retrieval_bound[:6])}" if retrieval_bound else ""))
    print(f"    failures with high recall (application-bound): {len(application_bound)}"
          + (f"  {', '.join(application_bound[:6])}" if application_bound else ""))
    if retrieval_bound and not application_bound:
        print("    -> the corpus is the bottleneck here: a method that learns where to look")
        print("       has room, which is what this domain was chosen for.")
    elif application_bound and not retrieval_bound:
        print("    -> the agent read what it needed and still failed: the same capability wall")
        print("       the airline hard set showed, and no memory of documents will move it.")
    elif not recalls:
        print("    -> nothing to measure yet (no stored episode, or no required documents).")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", nargs="+", required=True)
    parser.add_argument(
        "--tasks",
        default="benchmarks/tau2-bench/data/tau2/domains/banking_knowledge/tasks.json",
    )
    parser.add_argument(
        "--trajectories",
        default=None,
        help="where the stored episodes are, when every --results file shares one directory",
    )
    args = parser.parse_args()
    required = _required_documents(Path(args.tasks))
    print(f"{len(required)} task(s) with a required-document list")
    for name in args.results:
        report(Path(name), required, Path(args.trajectories) if args.trajectories else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
