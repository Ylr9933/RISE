"""Command line for the measurements.

`python -m rise.report.cli <history.jsonl>` prints the `rule_locus` report as
JSON. Reads the file and prints; writes nothing, so pointing it at a live run's
trace cannot disturb that run.

The report separates two things that are easy to conflate, and the CLI prints
them as separate fields rather than folding them into one verdict:

* what the subject's editable surface **admits** (`admits_search_rules`) --
  a property of the pinned commit, computed from its component vocabulary and
  its search-rule parameter table, and therefore the same for every trace
* what the observed edits **landed on** (`counts`, `measured_counts`,
  `search_rule_share`) -- a property of one run

A trace with no measured edits reports `search_rule_share: null`, never `0.0`:
the first says the trace does not support a claim, the second says it does and
the claim is that none landed there.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rise.measure.rule_locus import measure_history


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rise.report.cli",
        description="Report where a harness-evolution run's edits landed.")
    parser.add_argument(
        "history", type=Path,
        help="a run's history.jsonl (one JSON record per edit)")
    parser.add_argument(
        "--indent", type=int, default=2,
        help="JSON indent; 0 emits one line (default: 2)")
    args = parser.parse_args(argv)

    if not args.history.is_file():
        print(f"no such history file: {args.history}", file=sys.stderr)
        return 2

    report = measure_history(args.history)
    payload = report.as_dict()
    payload["source"] = str(args.history)
    indent = args.indent or None
    print(json.dumps(payload, indent=indent, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
