"""Offline unit audit of the published harness-evolution score pairs."""

from __future__ import annotations

import argparse
from pathlib import Path

from rise.measure import units
from rise.measure.corpus import CORPUS, load_corpus


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit the units of published primary seed-to-evolved score pairs.",
    )
    parser.add_argument(
        "corpus", nargs="?", type=Path, default=CORPUS,
        help="path to a published-pair corpus JSON file (default: bundled corpus)",
    )
    args = parser.parse_args(argv)

    try:
        rows = load_corpus(args.corpus)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"cannot read corpus {args.corpus}: {error}")

    print(units.render(units.audit(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
