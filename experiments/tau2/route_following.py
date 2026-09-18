"""Did the agent act on the route it was given?

A pointer memory can fail in two ways that look identical in the score, and they call for
opposite conclusions:

* the hint was **never actioned** -- the agent searched exactly as it would have anyway, so the
  method's failure is one of influence, and the next thing to fix is where or how the hint is
  injected;
* the hint **was actioned** and the answer still did not improve -- the method's failure is one
  of content, and the next thing to fix is what it learned.

This reads the ledger the arm wrote (which classes were suggested, to which episode) and the
stored episode (which queries the agent then ran) and reports the overlap.  It measures nothing
about correctness -- `knowledge_report.py` has the recall and `compare_arms.py` the score.

    .scratch/w10/.venv/bin/python experiments/tau2/route_following.py \\
        --results .scratch/pilots/bank_frozen_route.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, "src")

WORD = re.compile(r"[a-z0-9]+")
#: Words every class name shares, so overlapping on them says nothing about whether the agent
#: followed the hint; the distinctive part of ``doc_credit_cards_gold_rewards_card`` is the last
#: few tokens.
GENERIC = frozenset({"doc", "general", "cards", "card", "accounts", "account", "credit"})


def _tokens(text: str) -> set[str]:
    return {word for word in WORD.findall((text or "").lower()) if len(word) > 2}


def _distinctive(classes: list[str]) -> set[str]:
    words: set[str] = set()
    for name in classes:
        words |= _tokens(name)
    return words - GENERIC


def _state_dir(results: Path) -> Path | None:
    provenance = results.with_suffix(results.suffix + ".provenance.json")
    if not provenance.is_file():
        return None
    try:
        recorded = (json.loads(provenance.read_text(encoding="utf-8"))
                    .get("configuration") or {}).get("state_dir")
    except (OSError, json.JSONDecodeError):
        return None
    return Path(recorded) if recorded else None


def _suggested(ledger: Path) -> list[str]:
    """The class names the ledger says were put in front of the agent for this episode.

    Read from the injection event, and from the retrieval event that preceded it for arms whose
    runs predate the injection recording what it carried -- the retrieval is the same set.
    """

    if not ledger.is_file():
        return []
    injected: list[str] = []
    retrieved: list[str] = []
    saw_injection = False
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        # The ledger writes one record per event with the fields under ``data``; reading the
        # top level silently found nothing, which is the failure mode this whole script exists
        # to avoid -- an empty answer that looks like a finding.
        body = event.get("data") if isinstance(event.get("data"), dict) else event
        kind = str(body.get("kind") or event.get("kind") or "")
        if kind not in {"injected", "retrieved"}:
            continue
        names: list[str] = []
        for group in (body.get("attributes") or {}).get("classes") or []:
            if isinstance(group, list):
                names.extend(str(name) for name in group)
        if kind == "injected":
            saw_injection = True
            injected.extend(names)
        else:
            retrieved.extend(names)
    if not saw_injection:
        return []
    return injected or retrieved


def _queries(payload: dict) -> list[str]:
    """Every knowledge-base query the agent ran, in order.

    Read from the tool *calls* rather than from the calls' results: what the agent chose to
    search for is the behaviour, and a search that returned nothing is still a search.
    """

    found: list[str] = []
    for message in payload.get("messages") or ():
        for call in message.get("tool_calls") or ():
            # Two shapes reach here: tau2's serialised form (``name`` with ``arguments`` as a
            # mapping) and hermes' OpenAI form (``function.name`` and JSON-string arguments).
            # Reading only the second found zero searches in every episode, which the report
            # printed as "the agent followed nothing" -- an empty answer that looks like a
            # finding, which is the failure this whole script exists to detect.
            function = call.get("function") or {}
            name = function.get("name") or call.get("name")
            if name not in {"KB_search", "search", "search_knowledge_base"}:
                continue
            raw = function.get("arguments", call.get("arguments"))
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw or "{}")
                except (TypeError, ValueError):
                    continue
            query = str((raw or {}).get("query") or "").strip()
            if query:
                found.append(query)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True)
    parser.add_argument("--limit", type=int, default=8, help="queries to show per episode")
    parser.add_argument(
        "--control",
        default=None,
        help="an arm that saw no routes (e.g. the bm25 baseline).  Without it the overlap "
             "number means little: 'gold' and 'rewards' appear in card queries anyway, so the "
             "question is whether the injected wording appears *more* than it does unaided",
    )
    args = parser.parse_args()

    results = Path(args.results)
    state_dir = _state_dir(results)
    if state_dir is None:
        print(f"{results.name}: no provenance beside it, so the arm's state directory is unknown")
        return 1
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines() if line.strip()]
    arm = str(rows[0].get("arm") or results.stem) if rows else results.stem
    print(f"{arm}: {len(rows)} episode(s), state {state_dir}")

    control_queries: dict[str, list[str]] = {}
    if args.control:
        control_state = _state_dir(Path(args.control))
        if control_state is not None:
            for row in (json.loads(line) for line in Path(args.control).read_text(
                    encoding="utf-8").splitlines() if line.strip()):
                case = str(row["case_id"])
                path = control_state / "trajectories" / f"{case}.json"
                if path.is_file():
                    control_queries[case] = _queries(json.loads(path.read_text(encoding="utf-8")))

    injected = followed = 0
    overlaps: list[float] = []
    control_overlaps: list[float] = []
    for row in rows:
        case_id = str(row["case_id"])
        suggested = _suggested(state_dir / "ledger" / f"{case_id}.jsonl")
        trajectory = state_dir / "trajectories" / f"{case_id}.json"
        if not suggested or not trajectory.is_file():
            continue
        injected += 1
        queries = _queries(json.loads(trajectory.read_text(encoding="utf-8")))
        distinctive = _distinctive(suggested)
        hit = {word for query in queries for word in _tokens(query) & distinctive}
        share = len(hit) / len(distinctive) if distinctive else 0.0
        overlaps.append(share)
        if hit:
            followed += 1
        if case_id in control_queries:
            control_hit = {
                word
                for query in control_queries[case_id]
                for word in _tokens(query) & distinctive
            }
            control_overlaps.append(
                len(control_hit) / len(distinctive) if distinctive else 0.0
            )
        if len(overlaps) <= args.limit:
            print(f"\n  {case_id[-8:]} reward={row.get('reward')} suggested "
                  f"{len(set(suggested))} class(es), {len(queries)} search(es), "
                  f"shared words {sorted(hit)[:6]}")
            for query in queries[:4]:
                print(f"      {query[:96]}")
    if injected:
        print(f"\nepisodes with an injection: {injected}")
        print(f"  of those, the agent's queries shared a distinctive class word: {followed} "
              f"({followed/injected:.0%})")
        print(f"  mean share of the suggested class words that appeared in some query: "
              f"{statistics.mean(overlaps):.2f}")
        if control_overlaps:
            print(f"  the same words in the *control* arm's queries for the same tasks: "
                  f"{statistics.mean(control_overlaps):.2f}  "
                  f"(n={len(control_overlaps)} paired)")
            print("  the difference is the part the injection can be credited with; the "
                  "absolute number mostly measures the domain's own vocabulary.")
        print("\nNothing here says whether following the hint helped; that is recall's and the "
              "score's question.  It says whether the hint reached the agent's behaviour at all.")
    else:
        print("no episode carried an injection, so there is nothing to follow")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
