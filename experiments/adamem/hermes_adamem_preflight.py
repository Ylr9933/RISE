"""Fail-closed preflight for a truthful HermesNative + AdaMem condition."""

from __future__ import annotations

import argparse
import inspect
import json
from pathlib import Path

from rsimem.hosts.hermes.hermes_past_bridge import HermesPastBenchBridge
from rsimem.memory.component_policy import (
    MemoryComponent,
    reference_component_capabilities,
)


SCHEMA = "rsimem-hermes-adamem-preflight-v1"


def build_preflight() -> dict[str, object]:
    """Return an auditable go/no-go result without sending provider requests."""
    registry = reference_component_capabilities()
    capability = registry.get(
        backend_id="hermes-native-semantic-v1",
        method_id="hermes-native",
        component=MemoryComponent.EXTRACTION,
        memory_kind="semantic",
    )
    if capability is None:
        raise ValueError("Hermes native extraction capability is not registered")
    repo_root = Path(__file__).resolve().parents[2]
    adapter_source = (repo_root / "benchmarks/past-bench/src/past_bench/runtime/adapters/hermes.py").read_text(encoding="utf-8")
    agent_source = (repo_root / "benchmarks/past-bench/agents/hermes-agent/run_agent.py").read_text(encoding="utf-8")
    runner_source = (repo_root / "benchmarks/past-bench/src/past_bench/runner/self_evolve.py").read_text(encoding="utf-8")
    bridge_source = inspect.getsource(HermesPastBenchBridge.__init__)
    native_adapter_hook_present = (
        "def _activate_native_semantic_extraction(" in adapter_source
        and "binding.render_review_prompt()" in adapter_source
        and "hermes_native_adamem_binding.json" in adapter_source
    )
    native_agent_hook_present = (
        "_rsimem_native_semantic_extraction_prompt" in agent_source
        and "native_memory_prompt" in agent_source
    )
    immutable_transport_present = (
        "rsimem_hermes_adamem_policy_source_path" in runner_source
        and '"native_semantic_extraction"' in runner_source
        and '"hermes_native_adamem_policy.json"' in runner_source
    )
    static_writeback_binding_present = "bind_to_static_writeback" in bridge_source
    accepted = (
        capability.available
        and native_adapter_hook_present
        and native_agent_hook_present
        and immutable_transport_present
    )
    reasons = []
    if not capability.available:
        reasons.append(capability.reason_code)
    if not native_adapter_hook_present:
        reasons.append("native_runtime_adapter_hook_unavailable")
    if not native_agent_hook_present:
        reasons.append("native_hermes_review_hook_unavailable")
    if not immutable_transport_present:
        reasons.append("native_immutable_policy_transport_unavailable")
    return {
        "schema": SCHEMA,
        "provider_free": True,
        "accepted": accepted,
        "condition_name_allowed": "HermesNative + AdaMem" if accepted else None,
        "required_target": {
            "component": "extraction",
            "memory_kind": "semantic",
            "patch_space": "versioned_hermes_semantic_extraction_policy_only",
        },
        "native_capability": {
            "backend_id": capability.backend_id,
            "method_id": capability.method_id,
            "policy_hook": capability.policy_hook,
            "evidence_hook": capability.evidence_hook,
            "reason_code": capability.reason_code,
        },
        "current_binding": {
            "runtime_adapter_hook_detected": native_adapter_hook_present,
            "agent_review_hook_detected": native_agent_hook_present,
            "immutable_policy_transport_detected": immutable_transport_present,
            "legacy_bridge_static_writeback_binding_detected": static_writeback_binding_present,
        },
        "block_reasons": reasons,
        "next_action": (
            "implement and audit a native Hermes semantic extraction-policy hook before provider smoke"
            if not accepted else "run the four-family provider smoke"
        ),
    }


def render_report(report: dict[str, object]) -> str:
    reasons = report["block_reasons"]
    return "\n".join((
        "# HermesNative + AdaMem Smoke Preflight",
        "",
        "Status: `blocked before provider execution`" if not report["accepted"] else "Status: `ready for provider smoke`",
        "",
        "本检查不调用 provider。它验证要使用 `HermesNative + AdaMem` 这一名称，是否真的存在可绑定、",
        "可审计的 Hermes 原生 semantic extraction policy hook。",
        "",
        "## Result",
        "",
        f"`accepted`: `{report['accepted']}`",
        f"`block_reasons`: `{', '.join(reasons) if reasons else 'none'}`",
        "",
        "## Evidence",
        "",
        "- capability registry 将 `hermes-native-semantic-v1 × extraction × semantic` 标为"
        f" `policy_hook={report['native_capability']['policy_hook']}`，并且该 capability 的"
        f" evidence hook 为 `{report['native_capability']['evidence_hook']}`。",
        "- runtime adapter、Hermes background review 和 immutable policy transport 的检查结果为"
        f" `{report['current_binding']['runtime_adapter_hook_detected']}`、"
        f" `{report['current_binding']['agent_review_hook_detected']}`、"
        f"`{report['current_binding']['immutable_policy_transport_detected']}`。",
        "- legacy bridge 是否仍包含 Mem0Flat AdaMem binding 仅作隔离检查："
        f"`{report['current_binding']['legacy_bridge_static_writeback_binding_detected']}`。"
        " 原生 condition 不经过该 bridge binding。",
        "",
        "## Required Before Smoke",
        "",
        "只有本 preflight 通过后，才能运行 Semantic、EP、PC、PG 四类 representative smoke。"
        " smoke 必须保存 binding receipt，并验证只改变 `semantic × extraction`。",
        "",
    ))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    report = build_preflight()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(render_report(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0 if report["accepted"] else 2


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["SCHEMA", "build_preflight", "render_report"]
