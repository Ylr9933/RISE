"""Unified statistical comparison CLI for baseline vs RSIMem v0 vs RSIMem v1.

Supports two input modes:
1. `--mode tau2`: paired accuracy, exact two-sided McNemar p-value, wins/losses,
   mean steps, tool calls, and token totals across two `.jsonl` arm files.
2. `--mode past`: compares PAST-Bench `v2_ability_report.json` files (by native
   `primary_ability`) alongside optional RSIMem v1 metrics JSONs.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


def mcnemar_exact_p(wins: int, losses: int) -> float:
    """Exact two-sided binomial sign / McNemar p-value on discordant pairs."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) * (0.5 ** n)
    return min(1.0, 2.0 * tail)


def _load_tau2_rows(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        case_id = str(item.get("case_id") or "")
        if case_id:
            rows[case_id] = item
    return rows


def compare_tau2_arms(
    *,
    baseline_path: Path,
    candidate_path: Path,
    baseline_label: str = "baseline",
    candidate_label: str = "rsimem_v1",
) -> dict[str, Any]:
    base = _load_tau2_rows(baseline_path)
    cand = _load_tau2_rows(candidate_path)
    shared = sorted(set(base) & set(cand))
    measured_shared = [
        cid
        for cid in shared
        if base[cid].get("reward") is not None and cand[cid].get("reward") is not None
    ]

    wins = 0
    losses = 0
    ties_pass = 0
    ties_fail = 0
    base_sum = 0.0
    cand_sum = 0.0
    base_tokens = 0
    cand_tokens = 0
    base_tools = 0
    cand_tools = 0

    for cid in measured_shared:
        br = float(base[cid]["reward"])
        cr = float(cand[cid]["reward"])
        base_sum += br
        cand_sum += cr
        bp = br >= 1.0
        cp = cr >= 1.0
        if cp and not bp:
            wins += 1
        elif bp and not cp:
            losses += 1
        elif cp and bp:
            ties_pass += 1
        else:
            ties_fail += 1
        base_tokens += int(base[cid].get("agent_tokens") or 0)
        cand_tokens += int(cand[cid].get("agent_tokens") or 0)
        base_tools += int(base[cid].get("tool_calls") or 0)
        cand_tools += int(cand[cid].get("tool_calls") or 0)

    n = len(measured_shared)
    base_acc = base_sum / n if n else 0.0
    cand_acc = cand_sum / n if n else 0.0
    return {
        "mode": "tau2",
        "baseline_label": baseline_label,
        "candidate_label": candidate_label,
        "shared_measured": n,
        "baseline_score": round(base_acc, 4),
        "candidate_score": round(cand_acc, 4),
        "delta": round(cand_acc - base_acc, 4),
        "wins": wins,
        "losses": losses,
        "ties_pass": ties_pass,
        "ties_fail": ties_fail,
        "mcnemar_p": round(mcnemar_exact_p(wins, losses), 4),
        "baseline_avg_tools": round(base_tools / n, 2) if n else 0.0,
        "candidate_avg_tools": round(cand_tools / n, 2) if n else 0.0,
        "baseline_total_tokens": base_tokens,
        "candidate_total_tokens": cand_tokens,
    }


def _extract_past_abilities(report: Mapping[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    abilities = report.get("abilities") or report.get("by_ability") or {}
    if isinstance(abilities, Mapping):
        for name, val in abilities.items():
            if isinstance(val, (int, float)):
                out[str(name)] = float(val)
            elif isinstance(val, Mapping):
                for key in ("mean_score", "score", "mean", "eval_score", "overall"):
                    if isinstance(val.get(key), (int, float)):
                        out[str(name)] = float(val[key])
                        break
    if isinstance(report.get("overall_score"), (int, float)):
        out["overall"] = float(report["overall_score"])
    return out


def compare_past_reports(
    *,
    baseline_report: Path,
    candidate_report: Path,
    baseline_label: str = "baseline",
    candidate_label: str = "rsimem_v1",
    v1_metrics_path: Path | None = None,
) -> dict[str, Any]:
    base_scores = _extract_past_abilities(json.loads(baseline_report.read_text(encoding="utf-8")))
    cand_scores = _extract_past_abilities(json.loads(candidate_report.read_text(encoding="utf-8")))
    all_keys = sorted(set(base_scores) | set(cand_scores))
    rows: dict[str, dict[str, float | None]] = {}
    for key in all_keys:
        b = base_scores.get(key)
        c = cand_scores.get(key)
        rows[key] = {
            baseline_label: round(b, 4) if b is not None else None,
            candidate_label: round(c, 4) if c is not None else None,
            "delta": round(c - b, 4) if (b is not None and c is not None) else None,
        }
    result: dict[str, Any] = {
        "mode": "past",
        "baseline_label": baseline_label,
        "candidate_label": candidate_label,
        "abilities": rows,
    }
    if v1_metrics_path and v1_metrics_path.is_file():
        result["v1_metrics"] = json.loads(v1_metrics_path.read_text(encoding="utf-8"))
    return result


def render_markdown(summary: Mapping[str, Any]) -> str:
    if summary.get("mode") == "tau2":
        b = summary["baseline_label"]
        c = summary["candidate_label"]
        return "\n".join([
            f"### tau2 Paired Comparison (`n = {summary['shared_measured']}`)",
            "",
            f"| Metric | {b} | {c} | Delta / Stat |",
            "| --- | ---: | ---: | ---: |",
            f"| Mean Reward | {summary['baseline_score']:.4f} | {summary['candidate_score']:.4f} | {summary['delta']:+.4f} |",
            f"| Discordant Pairs (W/L) | — | — | {summary['wins']}W / {summary['losses']}L (p={summary['mcnemar_p']:.4f}) |",
            f"| Avg Tool Calls | {summary['baseline_avg_tools']:.2f} | {summary['candidate_avg_tools']:.2f} | {summary['candidate_avg_tools'] - summary['baseline_avg_tools']:+.2f} |",
            f"| Agent Tokens | {summary['baseline_total_tokens']:,} | {summary['candidate_total_tokens']:,} | {summary['candidate_total_tokens'] - summary['baseline_total_tokens']:+,} |",
        ])

    b = summary["baseline_label"]
    c = summary["candidate_label"]
    lines = [
        "### PAST-Bench Ability Comparison",
        "",
        f"| Primary Ability | {b} | {c} | Delta |",
        "| --- | ---: | ---: | ---: |",
    ]
    for ability, vals in (summary.get("abilities") or {}).items():
        bv = "—" if vals[b] is None else f"{vals[b]:.4f}"
        cv = "—" if vals[c] is None else f"{vals[c]:.4f}"
        dv = "—" if vals["delta"] is None else f"{vals['delta']:+.4f}"
        lines.append(f"| {ability} | {bv} | {cv} | {dv} |")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("tau2", "past"))
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--baseline-label", default="v0_baseline")
    parser.add_argument("--candidate-label", default="rsimem_v1")
    parser.add_argument("--v1-metrics", type=Path, default=None)
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.mode == "tau2":
        summary = compare_tau2_arms(
            baseline_path=args.baseline,
            candidate_path=args.candidate,
            baseline_label=args.baseline_label,
            candidate_label=args.candidate_label,
        )
    else:
        summary = compare_past_reports(
            baseline_report=args.baseline,
            candidate_report=args.candidate,
            baseline_label=args.baseline_label,
            candidate_label=args.candidate_label,
            v1_metrics_path=args.v1_metrics,
        )

    print(render_markdown(summary))
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
