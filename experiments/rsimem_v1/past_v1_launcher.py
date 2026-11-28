"""Model-agnostic PAST-Bench launcher for RSIMem v1 vs baseline / ablations.

Works with ANY new OpenAI-compatible model and endpoint without hardcoding legacy
model IDs. Generates an isolated agent registry YAML under the output directory and
invokes vendored `past-bench evolve --compare-no-persistence`, followed by request-level
usage ledger construction and audit.

Example (dry-run to inspect generated registry & commands without API calls):
    python -m experiments.rsimem_v1.past_v1_launcher \\
        --model your-new-model --base-url https://api.example.com/v1 \\
        --api-key-env RSIMEM_API_KEY --suite pilot_headroom \\
        --variants baseline_hermes,v1 --out-dir outputs/v1_pilot --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
PAST_BENCH_ROOT = REPO_ROOT / "benchmarks" / "past-bench"

#: Curated task-family suites for staged validation (avoiding saturated SM-only traps).
SUITES: Mapping[str, tuple[str, ...]] = {
    "smoke": (
        "procedural_ability/PC01_sop_bootstrap_02",
    ),
    #: Stage 1 high-headroom validation slice (6 families covering all 4 primary abilities
    #: where v0 had real room to improve: PC~0.37-0.41, EP~0.48, PG~0.66, SM~0.84).
    "pilot_headroom": (
        "procedural_ability/PC01_sop_bootstrap_02",
        "procedural_ability/PC02_sop_patch_02",
        "procedural_ability/PC03_latent_rule_induction_01",
        "procedural_ability/PC04_failure_to_rule_01",
        "memory_ability/EP01_prior_case_recall",
        "proactive_information_gathering/PG01_release_decision_followup",
        "update_ability/SM07_scoped_rule_migration",
    ),
    #: Stage 2 ablation slice (4 diverse low-baseline families for fast component ablations).
    "ablation_core": (
        "procedural_ability/PC01_sop_bootstrap_02",
        "procedural_ability/PC04_failure_to_rule_01",
        "memory_ability/EP01_prior_case_recall",
        "proactive_information_gathering/PG01_release_decision_followup",
    ),
    #: Full 26-family PAST-Bench v2 suite.
    "full_26": (
        "memory_ability/SM01_preference_adoption",
        "memory_ability/SM02_constraint_retention",
        "memory_ability/SM05_weak_trigger_preference_adoption",
        "memory_ability/EP01_prior_case_recall",
        "memory_ability/EP02_exception_list_recall",
        "update_ability/SM03_fact_correction",
        "update_ability/SM04_rule_migration",
        "update_ability/SM06_temporary_exception_pollution",
        "update_ability/SM07_scoped_rule_migration",
        "update_ability/EP03_recall_then_modify",
        "procedural_ability/PC01_sop_bootstrap_01",
        "procedural_ability/PC01_sop_bootstrap_02",
        "procedural_ability/PC01_sop_bootstrap_03",
        "procedural_ability/PC01_sop_bootstrap_04",
        "procedural_ability/PC01_sop_bootstrap_05",
        "procedural_ability/PC01_sop_bootstrap_06",
        "procedural_ability/PC02_sop_patch_01",
        "procedural_ability/PC02_sop_patch_02",
        "procedural_ability/PC03_latent_rule_induction_01",
        "procedural_ability/PC04_failure_to_rule_01",
        "proactive_information_gathering/PG01_release_decision_followup",
        "proactive_information_gathering/PG02_ops_exception_desk",
        "proactive_information_gathering/PG03_oncall_handoff_lookup",
        "proactive_information_gathering/PG04_temporary_waiver_audit",
        "proactive_information_gathering/PG05_change_freeze_followup",
        "proactive_information_gathering/PG06_kappa_integration_review",
    ),
}

#: Predefined variants matching baseline, Hermes+ strong baseline, v0 degenerate, v1 full, and ablations.
VARIANT_SPECS: Mapping[str, Mapping[str, Any]] = {
    "baseline_hermes": {"v1_enabled": False},
    #: PAST-Bench official strong baseline (`agents/hermes-plus`, 5 evolve mechanisms).
    #: Must register under exact agent name `hermes-plus` so HermesAdapter routes to `agents/hermes-plus`.
    "hermes_plus": {"v1_enabled": False, "agent_name": "hermes-plus"},
    "v1": {"v1_enabled": True, "ablation": {}},
    #: Zero-embedding far-transfer mode using same base LLM as 1-line catalog selector.
    "v1_llm_rerank": {"v1_enabled": True, "ablation": {"enable_llm_rerank": True}},
    "v1_no_diagnosis": {"v1_enabled": True, "ablation": {"enable_diagnosis": False}},
    "v1_prose_only": {"v1_enabled": True, "ablation": {"structured_cards": False}},
    "v1_no_gating": {"v1_enabled": True, "ablation": {"enable_gating": False}},
    "v1_no_consolidation": {"v1_enabled": True, "ablation": {"enable_consolidation": False}},
    "v1_no_verify": {"v1_enabled": True, "ablation": {"enable_verify_gate": False}},
    "v1_no_retire": {"v1_enabled": True, "ablation": {"enable_credit_retirement": False}},
    "v1_no_card_tags": {"v1_enabled": True, "ablation": {"enable_card_tags": False}},
    "v1_no_neg_trigger": {"v1_enabled": True, "ablation": {"enable_neg_trigger": False}},
    "v1_no_links": {"v1_enabled": True, "ablation": {"enable_link_expansion": False}},
    "v1_heuristic": {"v1_enabled": True, "heuristic_compiler": True, "ablation": {}},
    #: v0-style degenerate ablation (no diagnosis, prose-only, no gating, no verify, no consolidation).
    "v0_degenerate": {
        "v1_enabled": True,
        "ablation": {
            "enable_diagnosis": False,
            "structured_cards": False,
            "enable_gating": False,
            "enable_consolidation": False,
            "enable_verify_gate": False,
            "enable_credit_retirement": False,
            "enable_card_tags": False,
            "enable_neg_trigger": False,
            "enable_link_expansion": False,
            "enable_pre_action_guard": False,
        },
    },
}


def resolve_agent_name(variant: str) -> str:
    spec = VARIANT_SPECS[variant]
    return str(spec.get("agent_name") or f"hermes-{variant}")


def build_agent_registry_payload(
    *,
    variant: str,
    model_id: str,
    base_url: str,
    api_key_env: str,
    provider: str = "custom",
    reasoning_effort: str = "low",
    compiler_model: str | None = None,
    embedding_model: str | None = None,
    min_inject_score: float = 0.24,
) -> dict[str, Any]:
    """Generate a PAST-Bench agent registry YAML dict for one model + variant."""
    if variant not in VARIANT_SPECS:
        raise ValueError(f"unknown variant {variant!r}; choose from {sorted(VARIANT_SPECS)}")
    spec = VARIANT_SPECS[variant]
    hermes_cfg: dict[str, Any] = {
        "provider": provider,
        "reasoning_effort": reasoning_effort,
        "session_search_enabled": True,
    }
    if spec.get("v1_enabled"):
        v1_block: dict[str, Any] = {
            "enabled": True,
            "learn": True,
            "heuristic_compiler": bool(spec.get("heuristic_compiler", False)),
            "config": {
                "min_inject_score": min_inject_score,
                "ablation": dict(spec.get("ablation") or {}),
            },
        }
        if compiler_model:
            v1_block["compiler_model"] = compiler_model
        if embedding_model:
            v1_block["embedding_model"] = embedding_model
        hermes_cfg["rsimem"] = {"mode": "native", "v1": v1_block}

    agent_name = resolve_agent_name(variant)
    return {
        "agents": {
            agent_name: {
                "description": f"Hermes Agent ({variant}) on {model_id}",
                "adapter": "hermes",
                "install_policy": "prebaked",
                "capabilities": ["tool_use", "multimodal", "sandbox_file_ops"],
                "default_model": {
                    "model_id": model_id,
                    "api_key_env": api_key_env,
                    "base_url": base_url,
                    "extra_body": {"hermes": hermes_cfg},
                },
            }
        }
    }


def resolve_families(suite: str | None, families_arg: str | None) -> tuple[str, ...]:
    if families_arg:
        items = tuple(p.strip() for p in families_arg.split(",") if p.strip())
        if not items:
            raise ValueError("--families must name at least one family")
        return items
    key = suite or "pilot_headroom"
    if key not in SUITES:
        raise ValueError(f"unknown suite {key!r}; choose from {sorted(SUITES)}")
    return SUITES[key]


def build_evolve_command(
    *,
    past_bench_bin: Path,
    family: str,
    agent_name: str,
    config_path: Path,
    registry_path: Path,
    trace_dir: Path,
    no_judge: bool = True,
    sandbox: bool = True,
    proxy: str | None = None,
) -> list[str]:
    cmd = [
        str(past_bench_bin),
        "evolve",
        "--family",
        family,
        "--agent",
        agent_name,
        "--runtime",
        "local",
        "--compare-no-persistence",
        "--config",
        str(config_path),
        "--registry",
        str(registry_path),
        "--trace-dir",
        str(trace_dir),
    ]
    if sandbox:
        cmd.extend(["--sandbox", "--sandbox-tools"])
    if no_judge:
        cmd.append("--no-judge")
    if proxy:
        cmd.extend(["--proxy", proxy])
    return cmd


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="New model ID to evaluate")
    parser.add_argument("--base-url", required=True, help="OpenAI-compatible API base URL")
    parser.add_argument("--api-key-env", default="RSIMEM_API_KEY", help="Env var holding the API key")
    parser.add_argument("--provider", default="custom", help="Hermes provider tag (default: custom)")
    parser.add_argument("--reasoning-effort", default="low", help="Uniform reasoning effort (default: low)")
    parser.add_argument("--compiler-model", default=None, help="Optional separate model for RSIMem v1 compiler")
    parser.add_argument("--embedding-model", default=None, help="Optional embedding model for hybrid retrieval")
    parser.add_argument("--min-inject-score", type=float, default=0.24)
    parser.add_argument("--suite", default="pilot_headroom", choices=sorted(SUITES))
    parser.add_argument("--families", default=None, help="Comma-separated PAST-Bench family paths (overrides --suite)")
    parser.add_argument(
        "--variants",
        default="baseline_hermes,v1",
        help="Comma-separated variants from: " + ", ".join(sorted(VARIANT_SPECS)),
    )
    parser.add_argument("--replicates", type=int, default=1)
    parser.add_argument("--out-dir", required=True, help="Output root for registries, traces, and manifests")
    parser.add_argument("--config", default=str(REPO_ROOT / "configs" / "past_bench_luna_smoke.yaml"))
    parser.add_argument("--past-bench-bin", default=str(REPO_ROOT / ".venv" / "bin" / "past-bench"))
    parser.add_argument("--proxy", default=os.environ.get("PAST_BENCH_PROXY") or None)
    parser.add_argument("--with-judge", action="store_true", help="Enable PAST-Bench LLM judge (default: --no-judge)")
    parser.add_argument("--no-sandbox", action="store_true", help="Disable Docker sandbox flags")
    parser.add_argument("--dry-run", action="store_true", help="Write plan & registries without running model calls")
    args = parser.parse_args(argv)

    families = resolve_families(args.suite, args.families)
    variants = tuple(v.strip() for v in args.variants.split(",") if v.strip())
    for v in variants:
        if v not in VARIANT_SPECS:
            raise SystemExit(f"unknown variant {v!r}; available: {sorted(VARIANT_SPECS)}")

    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    plan_entries: list[dict[str, Any]] = []

    for variant in variants:
        registry_payload = build_agent_registry_payload(
            variant=variant,
            model_id=args.model,
            base_url=args.base_url,
            api_key_env=args.api_key_env,
            provider=args.provider,
            reasoning_effort=args.reasoning_effort,
            compiler_model=args.compiler_model,
            embedding_model=args.embedding_model,
            min_inject_score=args.min_inject_score,
        )
        reg_path = out_dir / "registries" / f"{variant}.yaml"
        reg_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            import yaml
            rendered_yaml = yaml.safe_dump(registry_payload, sort_keys=False)
        except ModuleNotFoundError:
            rendered_yaml = json.dumps(registry_payload, indent=2, ensure_ascii=True) + "\n"
        reg_path.write_text(rendered_yaml, encoding="utf-8")
        agent_name = resolve_agent_name(variant)

        for rep in range(1, args.replicates + 1):
            for family in families:
                slug = family.replace("/", "__")
                trace_dir = out_dir / "runs" / variant / f"r{rep}" / slug
                cmd = build_evolve_command(
                    past_bench_bin=Path(args.past_bench_bin),
                    family=family,
                    agent_name=agent_name,
                    config_path=Path(args.config).expanduser().resolve(),
                    registry_path=reg_path,
                    trace_dir=trace_dir,
                    no_judge=not args.with_judge,
                    sandbox=not args.no_sandbox,
                    proxy=args.proxy,
                )
                plan_entries.append({
                    "variant": variant,
                    "replicate": rep,
                    "family": family,
                    "registry": str(reg_path),
                    "trace_dir": str(trace_dir),
                    "command": cmd,
                })

    plan_path = out_dir / "run_plan.json"
    plan_path.write_text(
        json.dumps(
            {
                "model": args.model,
                "base_url": args.base_url,
                "api_key_env": args.api_key_env,
                "reasoning_effort": args.reasoning_effort,
                "variants": list(variants),
                "families": list(families),
                "replicates": args.replicates,
                "total_runs": len(plan_entries),
                "entries": plan_entries,
            },
            indent=2,
            ensure_ascii=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Prepared {len(plan_entries)} run(s) -> {plan_path}")

    if args.dry_run:
        for entry in plan_entries[:4]:
            print("  [dry-run]", " ".join(entry["command"]))
        if len(plan_entries) > 4:
            print(f"  ... ({len(plan_entries) - 4} more in {plan_path})")
        return 0

    if not os.environ.get(args.api_key_env):
        raise SystemExit(f"Missing required API key env var: {args.api_key_env}")

    failures = 0
    for idx, entry in enumerate(plan_entries, start=1):
        print(
            f"[{idx}/{len(plan_entries)}] variant={entry['variant']} "
            f"r={entry['replicate']} family={entry['family']}",
            flush=True,
        )
        completed = subprocess.run(entry["command"], cwd=PAST_BENCH_ROOT, check=False)
        if completed.returncode != 0:
            failures += 1
            print(f"  WARNING: command exited with code {completed.returncode}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
