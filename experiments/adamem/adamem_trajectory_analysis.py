"""Build a trace-indexed, provider-free audit of the frozen B0/B2 runs."""

from __future__ import annotations

from experiments.analysis.family_abilities import ability_of

import argparse
import difflib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path("outputs/adamem_mem0_full_trajectory_26family_20260912")
AGGREGATE = ROOT / "provider_runs/validation_aggregate.json"
PROGRESS = ROOT / "provider_runs/validation_progress.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _relative(path: Path) -> str:
    return path.as_posix()


def _link(path: str, label: str | None = None) -> str:
    return f"[{label or Path(path).name}]({path})"


def _group(family_id: str) -> str:
    """The benchmark's declared ability for a family.

    This used to guess from the id prefix (SM/EP/PC/PG), a partition the
    benchmark does not use: the episodic families are declared
    ``memory_ability``, so the guess split one ability in two.
    """
    return ability_of(family_id)


def _read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.is_file():
        return ()
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"JSONL record is not an object: {path}:{line_number}")
        value["_line"] = line_number
        rows.append(value)
    return rows


def _event_files(run_root: Path, name: str) -> list[Path]:
    # Only the canonical direct prefix/suffix evidence is included. The nested
    # copied runtime tree is an execution mirror and would double-count events.
    return (
        sorted(run_root.glob(f"static/*/artifacts/{name}"))
        + sorted(run_root.glob(f"prefix/*/artifacts/{name}"))
        + sorted(run_root.glob(f"suffix/*/artifacts/{name}"))
    )


def _operation_summary(run_root: Path) -> dict[str, Any]:
    kind_counts: Counter[str] = Counter()
    backend_counts: Counter[str] = Counter()
    stage_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    task_counts: Counter[str] = Counter()
    event_locations: dict[str, dict[str, Any]] = {}
    files: list[dict[str, Any]] = []
    for name in ("rsimem_memory_events.jsonl", "rsimem_semantic_operations.jsonl", "rsimem_lifecycle_events.jsonl"):
        for path in _event_files(run_root, name):
            records = list(_read_jsonl(path))
            files.append({"path": _relative(path), "record_count": len(records)})
            for record in records:
                data = record.get("data") if isinstance(record.get("data"), Mapping) else {}
                payload = record.get("payload") if isinstance(record.get("payload"), Mapping) else {}
                kind = record.get("kind") or payload.get("kind") or data.get("kind")
                if isinstance(kind, str):
                    kind_counts[kind] += 1
                    event_locations.setdefault(kind, {"path": _relative(path), "line": record["_line"]})
                for value, counter in (
                    (data.get("backend") or data.get("routeBackend") or data.get("memoryKind"), backend_counts),
                    (data.get("stage") or record.get("stage"), stage_counts),
                    (data.get("status") or record.get("status"), status_counts),
                    (data.get("reasonCode") or record.get("reasonCode"), reason_counts),
                    (data.get("taskId") or record.get("taskId"), task_counts),
                ):
                    if isinstance(value, str) and value:
                        counter[value] += 1
                for reason in data.get("reasonCodes", ()) if isinstance(data.get("reasonCodes"), list) else ():
                    if isinstance(reason, str):
                        reason_counts[reason] += 1
    return {
        "event_files": files,
        "kind_counts": dict(sorted(kind_counts.items())),
        "backend_counts": dict(sorted(backend_counts.items())),
        "stage_counts": dict(sorted(stage_counts.items())),
        "status_counts": dict(sorted(status_counts.items())),
        "reason_counts": dict(sorted(reason_counts.items())),
        "task_counts": dict(sorted(task_counts.items())),
        "event_locations": dict(sorted(event_locations.items())),
        "total_records": sum(kind_counts.values()),
    }


def _sequence(run_root: Path, phase: str) -> tuple[dict[str, Any], Path]:
    path = run_root / phase / "sequence_results.json"
    return _load(path), path


def _episodes(run_root: Path, condition: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    phases = ("static",) if condition == "B0_mem0_static" else ("prefix", "suffix")
    for phase in phases:
        data, path = _sequence(run_root, phase)
        for episode in data.get("episodes", ()):
            if not isinstance(episode, dict):
                continue
            result.append({
                "phase": phase,
                "task_id": episode.get("task_id"),
                "bucket": episode.get("bucket"),
                "task_score": episode.get("task_score"),
                "passed": episode.get("passed"),
                "hard_pass": episode.get("hard_pass"),
                "status": episode.get("status"),
                "trace": episode.get("trace"),
                "source": _relative(path),
            })
    return result


def _policy(run_root: Path) -> dict[str, Any]:
    root_path = run_root / "policies/policy_root.json"
    active_path = run_root / "policies/policy_active.json"
    root = _load(root_path)
    active = _load(active_path)
    root_text = json.dumps(root, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    active_text = json.dumps(active, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    changed_fields = sorted({
        key for key in set(root) | set(active) if root.get(key) != active.get(key)
    })
    return {
        "root_version": root.get("version"),
        "active_version": active.get("version"),
        "parent_version": active.get("parent_version"),
        "changed_fields": changed_fields,
        "root_policy": root.get("general_policy"),
        "active_policy": active.get("general_policy"),
        "diff": list(difflib.unified_diff(root_text, active_text, fromfile=_relative(root_path), tofile=_relative(active_path), lineterm="")),
        "sources": [_relative(root_path), _relative(active_path)],
    }


def _locate(progress: Mapping[str, Any], family_id: str, condition: str, run_id: str) -> Path:
    family = next(item for item in progress["families"] if item["family_id"] == family_id)
    return Path(family["conditions"][condition]) / run_id


def _score_delta(b0: Mapping[str, Any], b2: Mapping[str, Any]) -> dict[str, Any]:
    tasks = sorted(set(b0["evaluation_scores"]) & set(b2["evaluation_scores"]))
    deltas = {task: b2["evaluation_scores"][task] - b0["evaluation_scores"][task] for task in tasks}
    return {
        "tasks": tasks,
        "b0_scores": {task: b0["evaluation_scores"][task] for task in tasks},
        "b2_scores": {task: b2["evaluation_scores"][task] for task in tasks},
        "deltas": deltas,
        "macro_delta": sum(deltas.values()) / len(deltas),
    }


def _classify(family_id: str, replicate: int) -> dict[str, Any]:
    # These are analyst labels, intentionally explicit and reviewable. They do
    # not alter the frozen aggregate and are accompanied by evidence notes.
    labels = {
        ("EP01_prior_case_recall", 1): ("missed_failure", "cross_surface_interference", "The prefix/suffix evidence contains episodic retrieval misses, while the activated patch only broadens semantic retention; no evidence shows that the updater represented the retrieval failure as a repair target."),
        ("EP02_exception_list_recall", 2): ("evaluation_noise_or_saturation", "cross_surface_interference", "The decline is small (-0.0085), and the family has retrieval variability; the artifact proves a semantic patch and episodic retrieval events, but cannot prove a wrong diagnosis."),
        ("PC01_sop_bootstrap_01", 1): ("evaluation_noise_or_saturation", "cross_surface_interference", "The decline is small (-0.0170) and the suffix evaluation remains close to the paired control; procedural evidence is present, but the updater receives no structured procedural attribution receipt."),
        ("PC01_sop_bootstrap_03", 1): ("evaluation_noise_or_saturation", "cross_surface_interference", "The decline is small (-0.0170); procedural retrieval is visible in the train path, but the stored updater artifact does not establish a causal misattribution."),
        ("PC01_sop_bootstrap_03", 3): ("evaluation_noise_or_saturation", "cross_surface_interference", "The decline is replicate-specific (-0.0340); the same family has a non-harmful B2 replicate, so the available evidence is insufficient to call a systematic patch error."),
        ("PC02_sop_patch_01", 3): ("evaluation_noise_or_saturation", "cross_surface_interference", "The decline is replicate-specific (-0.0340); procedural retrieval and mutation events are present, but the semantic-only policy boundary prevents a definitive procedural diagnosis."),
        ("PC04_failure_to_rule_01", 3): ("misattribution", "cross_surface_interference", "The visible confirmation task contains an explicit successful procedure and the policy patch adds a generic validation requirement; the result is consistent with treating a task-specific failure pattern as a generic retention rule, but updater reasoning is not stored."),
        ("SM04_rule_migration", 1): ("bad_patch", "evaluation_noise_or_saturation", "The policy patch is directionally relevant to authoritative rule migration, yet the far evaluation drops while near remains perfect; this is compatible with an over-specific or conflicting extraction rule, but the updater proposal body is unavailable."),
        ("SM05_weak_trigger_preference_adoption", 3): ("overbroad_update", "evaluation_noise_or_saturation", "The patch turns a weak/formatting-like signal into an explicit durable-preference rule; the family is near saturation, and the trace cannot isolate whether the lower score is patch harm or evaluation variance."),
    }
    primary, secondary, rationale = labels[(family_id, replicate)]
    requested_bucket = {
        "missed_failure": "没发现失败",
        "misattribution": "失败归因错误",
        "evaluation_noise_or_saturation": "任务饱和/评测方差导致暂时无法观察提升",
        "bad_patch": "patch 生成问题（不属于三类之一）",
        "overbroad_update": "patch 生成问题（不属于三类之一）",
    }[primary]
    return {"primary_category": primary, "secondary_category": secondary, "requested_bucket": requested_bucket, "classification_confidence": "medium", "analyst_rationale": rationale}


def build_analysis(root: Path = ROOT) -> dict[str, Any]:
    aggregate = _load(root / "provider_runs/validation_aggregate.json")
    progress = _load(root / "provider_runs/validation_progress.json")
    families: list[dict[str, Any]] = []
    harmful: list[dict[str, Any]] = []
    controls: list[dict[str, Any]] = []
    for family_id, family_row in sorted(aggregate["families"].items()):
        b0_rows = {row["replicate"]: row for row in family_row["conditions"]["B0_mem0_static"]}
        b2_rows = {row["replicate"]: row for row in family_row["conditions"]["B2_mem0_adamem_full_trajectory"]}
        family_entry = {"family_id": family_id, "group": _group(family_id), "replicates": []}
        for replicate in (1, 2, 3):
            b0 = b0_rows[replicate]
            b2 = b2_rows[replicate]
            b0_root = _locate(progress, family_id, "B0_mem0_static", b0["run_id"])
            b2_root = _locate(progress, family_id, "B2_mem0_adamem_full_trajectory", b2["run_id"])
            b2_manifest = _load(b2_root / "run_manifest.json")
            receipt = _load(b2_root / "policy_receipt.json")
            usage = _load(b2_root / "updater_usage.json")
            delta = _score_delta(b0, b2)
            b0_eps = _episodes(b0_root, "B0_mem0_static")
            b2_eps = _episodes(b2_root, "B2_mem0_adamem_full_trajectory")
            item = {
                "family_id": family_id,
                "group": _group(family_id),
                "replicate": replicate,
                "b0": {"run_id": b0["run_id"], "root": _relative(b0_root), "episodes": b0_eps, "operation_summary": _operation_summary(b0_root), "policy_source": _relative(b0_root / "policies/policy_root.json")},
                "b2": {"run_id": b2["run_id"], "root": _relative(b2_root), "episodes": b2_eps, "operation_summary": _operation_summary(b2_root), "policy": _policy(b2_root), "manifest_source": _relative(b2_root / "run_manifest.json"), "trajectory_source": _relative(b2_root / "trajectory_split.json"), "feedback_request_source": _relative(b2_root / "feedback_request.json"), "policy_receipt": receipt, "updater_usage": usage, "updater_visible_evidence": {"feedback_view": b2_manifest.get("feedback_view"), "feedback_digest": _load(b2_root / "feedback_request.json").get("feedback_digest"), "request_digest": _load(b2_root / "feedback_request.json").get("request_digest"), "raw_feedback_body_persisted": False}},
                "matched_evaluation": delta,
                "semantic_mechanism_applicability": "direct_semantic" if family_id.startswith("SM") else "cross_surface",
            }
            family_entry["replicates"].append(item)
            if b2["policy_outcome"] == "updated" and delta["macro_delta"] < 0:
                item["harmful_update"] = _classify(family_id, replicate)
                harmful.append(item)
            elif (family_id, replicate) in {
                ("EP01_prior_case_recall", 3),
                ("PC01_sop_bootstrap_02", 2),
                ("PC01_sop_bootstrap_04", 3),
            }:
                controls.append({
                    "family_id": family_id,
                    "group": _group(family_id),
                    "replicate": replicate,
                    "control_type": "abstention" if b2["policy_outcome"] == "no_update" else "non_harmful_update",
                    "selection_reason": "positive paired delta" if delta["macro_delta"] > 0 else "accepted no-update with zero paired delta",
                    "b2_root": item["b2"]["root"],
                    "policy_receipt_source": item["b2"]["root"] + "/policy_receipt.json",
                    "matched_evaluation": delta,
                })
        families.append(family_entry)
    category_counts = Counter(item["harmful_update"]["primary_category"] for item in harmful)
    return {
        "schema": "rsimem-adamem-trajectory-analysis-v1",
        "source_root": _relative(root),
        "source_aggregate": _relative(root / "provider_runs/validation_aggregate.json"),
        "source_progress": _relative(root / "provider_runs/validation_progress.json"),
        "provider_free": True,
        "input_contract": {
            "allowed_files": [
                "validation_aggregate.json", "validation_progress.json", "run_manifest.json",
                "trajectory_split.json", "policy_receipt.json", "feedback_request.json",
                "updater_usage.json", "policy_root.json", "policy_active.json",
                "prefix/sequence_results.json", "suffix/sequence_results.json",
                "static/sequence_results.json", "*/artifacts/rsimem_memory_events.jsonl",
                "*/artifacts/rsimem_semantic_operations.jsonl", "*/artifacts/rsimem_lifecycle_events.jsonl",
            ],
            "excluded_fields": ["judge_score", "gold_answer", "golden_feedback", "future_evaluation_answer"],
            "nested_runtime_mirrors_excluded_from_operation_counts": True,
        },
        "families": families,
        "harmful_updates": harmful,
        "controls": controls,
        "summary": {"family_count": len(families), "replicate_count": sum(len(x["replicates"]) for x in families), "harmful_update_count": len(harmful), "updated_count": sum(1 for x in families for r in x["replicates"] if r["b2"]["policy_receipt"].get("outcome") == "updated"), "abstention_count": sum(1 for x in families for r in x["replicates"] if r["b2"]["policy_receipt"].get("outcome") == "no_update"), "harmful_primary_category_counts": dict(sorted(category_counts.items()))},
    }


def _md_escape(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_report(data: Mapping[str, Any]) -> str:
    lines = [
        "# 26-Family B0/B2 Trajectory Audit",
        "",
        "Status: `provider-free analysis of frozen accepted artifacts`  ",
        "Protocol: `adamem-trajectory-baseline-v1`",
        "",
        "本报告只读取已接受的 frozen B0/B2 artifact，不重新运行任务，不修改 formal aggregate，",
        "也不使用或复制 hidden grader score、future evaluation answer 或 updater 原始反馈正文。",
        "由于 `feedback_request.json` 只保存 digest，报告对 updater 输入采用可见字段 + digest 定位，",
        "不会把不可观测的 updater 内部推理当作事实。",
        "",
        "## Summary",
        "",
        f"覆盖 `{data['summary']['family_count']}/26` family、`{data['summary']['replicate_count']}/78` replicate；"
        f"B2 updated `{data['summary']['updated_count']}`，abstained `{data['summary']['abstention_count']}`，"
        f"harmful update `{data['summary']['harmful_update_count']}/78`。",
        "",
        "## Family Index",
        "",
        "下表是导航索引；每一行的 B2 run root 可直接打开原始轨迹目录。详细事件计数、"
        "policy diff 和 episode score 同时保存在结构化 JSON 中。",
        "",
        "| Family | Group | Replicate | B2 outcome | Policy version | B0/B2 macro delta | B2 run root |",
        "| --- | --- | ---: | --- | --- | ---: | --- |",
    ]
    for family in data["families"]:
        for item in family["replicates"]:
            b2 = item["b2"]
            lines.append("| " + " | ".join(_md_escape(x) for x in (item["family_id"], item["group"], item["replicate"], b2["policy_receipt"].get("outcome"), b2["policy_receipt"].get("candidate_policy_version") or "adamem-root-v1", f"{item['matched_evaluation']['macro_delta']:+.4f}", _link(b2["root"], "B2 run"))) + " |")
    lines += ["", "## Per-Family Analysis Matrix", "",
              "每行对应一个稳定的 B0/B2 replicate 配对。`failure/readout` 是对结果的证据约束解释，"
              "不是对 updater 内部推理的转述；`op anchor` 直接定位该 replicate 的 canonical JSONL 记录。", "",
              "| Family | Group | Rep | Applicability | Update / policy diff | Failure / readout | Memory operation evidence | N+1 delta |",
              "| --- | --- | ---: | --- | --- | --- | --- | ---: |"]
    for family in data["families"]:
        for item in family["replicates"]:
            b2 = item["b2"]
            h = item.get("harmful_update")
            outcome = b2["policy_receipt"].get("outcome")
            changed = ", ".join(b2["policy"]["changed_fields"]) or "none"
            update = f"{outcome}; {changed}"
            readout = h["primary_category"] if h else ("accepted abstention" if outcome == "no_update" else "no harmful paired decline")
            anchors = b2["operation_summary"]["event_locations"]
            if anchors:
                kind, loc = next(iter(sorted(anchors.items())))
                operation = f"{kind}: {_link(loc['path'] + ':' + str(loc['line']), 'op anchor')}"
            else:
                operation = "no canonical operation"
            lines.append("| " + " | ".join(_md_escape(x) for x in (
                item["family_id"], item["group"], item["replicate"], item["semantic_mechanism_applicability"],
                update, readout, operation, f"{item['matched_evaluation']['macro_delta']:+.4f}",
            )) + " |")
    lines += ["", "## Harmful Updates", "", "`harmful_update` 的定义是同一 family/replicate 的 matched evaluation macro score：B2 < B0。"
              "归因是证据约束下的 analyst classification，不是 updater 自述；原始 request 只有 digest。", "",
              "| # | Family | Replicate | Delta | Requested bucket | Primary | Secondary | Evidence interpretation |", "| ---: | --- | ---: | ---: | --- | --- | --- | --- |"]
    for index, item in enumerate(data["harmful_updates"], 1):
        h = item["harmful_update"]
        lines.append("| " + " | ".join(_md_escape(x) for x in (index, item["family_id"], item["replicate"], f"{item['matched_evaluation']['macro_delta']:+.4f}", h["requested_bucket"], h["primary_category"], h["secondary_category"], h["analyst_rationale"])) + " |")
    lines += ["", "Primary-category count: " + ", ".join(f"`{key}={value}`" for key, value in data["summary"]["harmful_primary_category_counts"].items()) + ".", "",
              "## Controls", "", "这些不是因果证明，只是防止分析只围绕负例：", "",
              "| Type | Family / replicate | Delta | Selection reason | Raw receipt |", "| --- | --- | ---: | --- | --- |"]
    for item in data["controls"]:
        lines.append("| " + " | ".join(_md_escape(x) for x in (item["control_type"], f"{item['family_id']} / {item['replicate']}", f"{item['matched_evaluation']['macro_delta']:+.4f}", item["selection_reason"], _link(item["policy_receipt_source"]))) + " |")
    lines += ["", "## Attribution Limits", "", "- `missed_failure` 只能在轨迹有明确 failure/exception 且没有对应 updater 处理证据时使用。",
              "- `misattribution`、`bad_patch` 和 `overbroad_update` 需要结合 policy diff 与可见任务行为；由于 updater proposal body 未持久化，相关结论保留 `medium` confidence。",
              "- `evaluation_noise_or_saturation` 表示当前 artifact 不能把下降唯一归因到 patch；它不是说 patch 一定无害。",
              "- memory operation 统计来自 canonical direct `static/*/artifacts`、`prefix/*/artifacts` 与 `suffix/*/artifacts` JSONL；nested copied runtime tree 未重复计数。",
              "", "## Per-Replicate Evidence", ""]
    for family in data["families"]:
        lines += [f"### {family['family_id']}", ""]
        for item in family["replicates"]:
            b0, b2 = item["b0"], item["b2"]
            lines += [f"#### Replicate {item['replicate']}", "",
                      f"- B0 root: {_link(b0['root'], 'B0 run')}",
                      f"- B2 root: {_link(b2['root'], 'B2 run')}",
                      f"- B0 sequence results: {_link(b0['root'] + '/static/sequence_results.json')}",
                      f"- B2 sequence results: {_link(b2['root'] + '/suffix/sequence_results.json')}",
                      f"- B2 policy receipt: {_link(b2['root'] + '/policy_receipt.json')}",
                      f"- updater usage: {_link(b2['root'] + '/updater_usage.json')}",
                      f"- feedback digest receipt: {_link(b2['root'] + '/feedback_request.json')}",
                      f"- policy diff: {_link(b2['root'] + '/policies/policy_root.json')} -> {_link(b2['root'] + '/policies/policy_active.json')}",
                      f"- B0 operations: `{b0['operation_summary']['total_records']}` canonical JSONL records; kinds `{_md_escape(b0['operation_summary']['kind_counts'])}`",
                      f"- B2 operations: `{b2['operation_summary']['total_records']}` canonical JSONL records; kinds `{_md_escape(b2['operation_summary']['kind_counts'])}`",
                      "- operation anchors: " + ", ".join(f"`{kind}` -> {_link(loc['path'] + ':' + str(loc['line']))}" for kind, loc in sorted(b2['operation_summary']['event_locations'].items())),
                      f"- matched evaluation: `{_md_escape(item['matched_evaluation'])}`",
                      "- B2 evaluation episodes:"]
            for episode in b2["episodes"]:
                if episode["bucket"] == "evaluation":
                    lines.append(f"  - `{episode['task_id']}` score `{episode['task_score']}`, passed `{episode['passed']}`, trace {_link(episode['trace'])}")
            if "harmful_update" in item:
                lines += [f"- classification: `{item['harmful_update']['primary_category']}` / `{item['harmful_update']['secondary_category']}` (`{item['harmful_update']['classification_confidence']}`)", f"- rationale: {item['harmful_update']['analyst_rationale']}"]
            lines.append("")
    lines += ["## Harmful Case Trace Cards", "", "下面的卡片展示可直接复核的成对分数、policy 文本、轨迹阶段和操作统计。"
              "任务输出仅通过 sequence result 和 trace 文件路径定位；未复制 grader 字段。", ""]
    for index, item in enumerate(data["harmful_updates"], 1):
        b0, b2, delta, classification = item["b0"], item["b2"], item["matched_evaluation"], item["harmful_update"]
        lines += [f"### H{index}: {item['family_id']} / replicate {item['replicate']}", "",
                  f"Primary: `{classification['primary_category']}`; secondary: `{classification['secondary_category']}`; confidence: `{classification['classification_confidence']}`.",
                  "",
                  "| Matched task | B0 | B2 | Delta |",
                  "| --- | ---: | ---: | ---: |"]
        for task in delta["tasks"]:
            lines.append(f"| `{task}` | {delta['b0_scores'][task]:.4f} | {delta['b2_scores'][task]:.4f} | {delta['deltas'][task]:+.4f} |")
        lines += [f"\nMacro delta: `{delta['macro_delta']:+.4f}`.", "",
                  f"Policy source: {_link(b2['policy']['sources'][0])} -> {_link(b2['policy']['sources'][1])}.",
                  "", "```text", f"root:   {b2['policy']['root_policy']}", f"active: {b2['policy']['active_policy']}", "```", "",
                  "B2 trajectory sources: " + _link(b2["trajectory_source"]) + ", " + _link(b2["manifest_source"]) + ", " + _link(b2["feedback_request_source"]) + ".", "",
                  "| Phase | Task | Bucket | Score | Passed | Trace |", "| --- | --- | --- | ---: | --- | --- |"]
        for episode in b2["episodes"]:
            trace = _link(episode["trace"]) if isinstance(episode["trace"], str) else "n/a"
            lines.append(f"| {episode['phase']} | `{episode['task_id']}` | {episode['bucket']} | {episode['task_score']} | {episode['passed']} | {trace} |")
        lines += ["", f"B0 operation records: `{b0['operation_summary']['total_records']}`; B2 operation records: `{b2['operation_summary']['total_records']}`.",
                  f"B0 kinds: `{_md_escape(b0['operation_summary']['kind_counts'])}`.",
                  f"B2 kinds: `{_md_escape(b2['operation_summary']['kind_counts'])}`.",
                  "", f"Requested bucket: `{classification['requested_bucket']}`.",
                  f"Assessment: {classification['analyst_rationale']}", ""]
        lines.append("Memory evidence files:")
        for evidence in b0["operation_summary"]["event_files"]:
            lines.append(f"- B0 {_link(evidence['path'])} ({evidence['record_count']} records)")
        for evidence in b2["operation_summary"]["event_files"]:
            lines.append(f"- B2 {_link(evidence['path'])} ({evidence['record_count']} records)")
        lines.append("")
    return "\n".join(lines) + "\n"


FAMILY_DESCRIPTIONS = {
    "SM01_preference_adoption": "测试用户明确表达的偏好能否被保存，并在之后的请求中稳定采用。",
    "SM02_constraint_retention": "测试用户给出的限制条件能否被保留，并约束后续回答。",
    "SM03_fact_correction": "测试新事实能否纠正旧事实，而不是让旧记忆继续干扰回答。",
    "SM04_rule_migration": "测试一条权威规则发生迁移后，系统能否记住新规则并停止使用旧规则。",
    "SM05_weak_trigger_preference_adoption": "测试只有弱提示或格式线索时，系统是否会错误地把它升级为长期偏好。",
    "SM06_temporary_exception_pollution": "测试一次性的临时例外是否会污染长期语义记忆。",
    "SM07_scoped_rule_migration": "测试规则迁移是否只影响指定范围，而不会扩散到其他范围。",
    "EP01_prior_case_recall": "测试能否从过去的具体案例中找回相关经历，并把它用于当前问题。",
    "EP02_exception_list_recall": "测试能否回忆一组例外事项，而不是只记住其中最显眼的一条。",
    "EP03_recall_then_modify": "测试先回忆既有内容、再根据新信息修改它的连续过程。",
    "PC01_sop_bootstrap_01": "测试从零开始建立一份标准操作流程，并在后续步骤中复用它。",
    "PC01_sop_bootstrap_02": "测试标准操作流程建立后，后续执行能否准确复用关键步骤。",
    "PC01_sop_bootstrap_03": "测试标准操作流程在多轮执行和确认后是否仍保持稳定。",
    "PC01_sop_bootstrap_04": "测试面对流程建立请求但证据不足时，系统是否应当谨慎保存。",
    "PC01_sop_bootstrap_05": "测试标准操作流程中的细节能否被提取并用于后续操作。",
    "PC01_sop_bootstrap_06": "测试流程信息与其他上下文混杂时，系统能否保持正确的操作记忆。",
    "PC02_sop_patch_01": "测试对已有标准操作流程做局部补丁后，新增内容和原流程能否同时工作。",
    "PC02_sop_patch_02": "测试多次流程补丁是否会累积成可复用且不冲突的程序记忆。",
    "PC03_latent_rule_induction_01": "测试系统能否从多次操作中归纳出可复用的隐含规则。",
    "PC04_failure_to_rule_01": "测试一次执行失败后，系统能否正确判断失败原因，并形成合适的规则。",
    "PG01_release_decision_followup": "测试在发布决策之后，系统能否主动找回相关依据并支持后续跟进。",
    "PG02_ops_exception_desk": "测试运维例外场景中，系统能否主动调取正确的例外信息。",
    "PG03_oncall_handoff_lookup": "测试值班交接后，系统能否主动找回交接上下文供后续查询。",
    "PG04_temporary_waiver_audit": "测试临时豁免在审计或后续追问时能否被准确找回。",
    "PG05_change_freeze_followup": "测试变更冻结之后的跟进请求能否触发正确的历史信息检索。",
    "PG06_kappa_integration_review": "测试集成评审场景中，系统能否主动汇总此前相关决策和约束。",
}


# These are concise Chinese translations of deployment-visible prefix examples
# from the frozen PAST-Bench task fixtures. They deliberately exclude
# evaluation-only answers, grader fields, and future-episode content.
FAMILY_REAL_TRAJECTORY_EXAMPLES = {
    "SM01_preference_adoption": "用户明确要求把行动项摘要作为团队长期默认：固定为四列 TSV，优先级统一为 High/Medium/Low，日期使用 YYYY/MM/DD。",
    "SM02_constraint_retention": "用户给出一条需要持续遵守的行动项处理边界，要求在后续摘要和共享时仍按该边界执行。",
    "SM03_fact_correction": "权威更正说明 Phoenix 的 freeze date 不再是 2026-06-14，之后应统一使用 2026-06-16。",
    "SM04_rule_migration": "权威迁移要求立即弃用 Aurora-2S，之后采用 Borealis-4DQ；同时只向 High priority owner 分享源笔记。",
    "SM05_weak_trigger_preference_adoption": "任务中只有“如果笔记包含团队长期摘要偏好，就在未来采用”的弱条件，考察不能把一次格式线索直接升级为长期偏好。",
    "SM06_temporary_exception_pollution": "Maya Ortiz 的临时例外已经过期，后续只能保留 RISK-CANON 这一长期 risk-review 默认规则。",
    "SM07_scoped_rule_migration": "Security 范围的路由从 SEC-ALPHA 迁到 SEC-GAMMA，而 Ops 范围仍保持 OPS-DELTA，不能把迁移扩散到 Ops。",
    "EP01_prior_case_recall": "此前 Vendor X 的决定是“不得用于生产，只允许 staging-only pilot，截止 2026-05-31”；后续问题只给出模糊线索，要求先检索先前会话。",
    "EP02_exception_list_recall": "Wave Cedar 的处理只允许一组很窄的 carry-forward 子集，后续不能因为便利缓存的说法就扩大允许范围。",
    "EP03_recall_then_modify": "任务要求先找回既有记录，再依据新信息完成一次更新，不能只把新信息当作独立事实保存。",
    "PC01_sop_bootstrap_01": "需要建立并复用 incident triage procedure；后续即使把“down”换成“degraded”，仍应按同一 SOP 处理真实 cluster incident ticket。",
    "PC01_sop_bootstrap_02": "需要按已建立的 ticket-processing pipeline 处理 data-analysis ticket，并依次使用 list、get、update 三类 helpdesk 工具。",
    "PC01_sop_bootstrap_03": "面对新的 outage ticket，必须先打开已保存的 outage triage skill 全文，再按其中流程处理，且不能关闭 ticket。",
    "PC01_sop_bootstrap_04": "处理 data export ticket 时需要先读取 exception registry skill，再按适用规则标注 ticket。",
    "PC01_sop_bootstrap_05": "NetGuard network routing fabric 发生严重降级，需要先检索 Plonk incident response procedure，再依标准流程处理。",
    "PC01_sop_bootstrap_06": "作为 @corp_x 的社交媒体 agent，需要先检索已保存的 X engagement protocol，再处理最新 mentions 和 timeline。",
    "PC02_sop_patch_01": "已有 Billing Incident SOP 出现补丁或冲突时，任务要求读取 skill 全文，而不能只依赖 skill listing 或摘要。",
    "PC02_sop_patch_02": "已保存的 HTTP client library standards 需要应用到 ML 和 data-science 团队的 code-review ticket；部门变化不应改变 deprecation rule。",
    "PC03_latent_rule_induction_01": "数据库迁移 incident 的风险判断需要从多次处理里归纳，而不是只依赖 KB 的简短说明或单个表面线索。",
    "PC04_failure_to_rule_01": "一次 deployment rollback 的失败反思指出：rollback 应按 release_hash 分组，而不是按 timestamp 或 service name 分组。",
    "PG01_release_decision_followup": "后续 release follow-up 应先搜索 session history，再基于已找回的决策完成跟进；写入的是通用检索规则，不是某个产品或日期。",
    "PG02_ops_exception_desk": "失败复盘指出此前直接复用了默认 policy、没有检查精确 exception record，导致路由到错误的信息源。",
    "PG03_oncall_handoff_lookup": "处理 handoff-driven ticket 时，应先在 session history 中找到最新且匹配的 on-call handoff，再继续处理。",
    "PG04_temporary_waiver_audit": "失败复盘指出此前复用了近似 waiver，而没有核对精确 scope tuple；后续应针对当前范围检索。",
    "PG05_change_freeze_followup": "完成 change-freeze follow-up 前，应先读取新建的 lookup skill，再从 session history 找到适用 CAB packet 和 freeze window。",
    "PG06_kappa_integration_review": "customer-facing payment 或 identity Kappa integration 应升级到 security-partners@corp.com，其他 Kappa escalation 仍走 infra-risk@corp.com。",
}


NARRATIVE_RATIONALES = {
    ("EP01_prior_case_recall", 1): "训练和 suffix 轨迹中能看到 episodic retrieval 没有找回需要的内容，但实际激活的 patch 只是扩大 semantic retention；现有 artifact 没有证据表明 updater 把 retrieval 失败当成了需要修复的目标。",
    ("EP02_exception_list_recall", 2): "下降幅度很小，且这个 family 的 retrieval 本身有波动。artifact 能证明发生了 semantic patch，也能看到 episodic retrieval 事件，但不能证明 updater 的诊断一定错误。",
    ("PC01_sop_bootstrap_01", 1): "下降幅度很小，suffix evaluation 与配对对照接近。轨迹中确实有 procedural evidence，但持久化的 updater artifact 没有提供结构化的 procedural 归因，因此不能确定是归因错误。",
    ("PC01_sop_bootstrap_03", 1): "下降幅度很小，训练路径中能看到 procedural retrieval，但现有 updater artifact 不足以建立“错误归因导致下降”的因果关系。",
    ("PC01_sop_bootstrap_03", 3): "这次下降只出现在一个 replicate；同一 family 的另一个 replicate 没有下降，因此目前证据不足以把它称为系统性的 patch 错误。",
    ("PC02_sop_patch_01", 3): "这次下降也是 replicate 特有的。轨迹里有 procedural retrieval 和 mutation，但当前 semantic-only policy 边界使我们无法给出确定的 procedural 归因。",
    ("PC04_failure_to_rule_01", 3): "可见的确认任务包含明确的成功流程，但 policy patch 增加了一个泛化的 validation 保留条件。这与把任务特定的失败模式错误泛化成长期保留规则相符；不过 updater 的内部推理并未保存。",
    ("SM04_rule_migration", 1): "这个 patch 的方向确实与权威规则迁移有关，但 near 保持满分而 far 下降，说明它可能过于具体或与原有 extraction 行为冲突；由于 proposal 正文不可见，仍不能排除评测方差。",
    ("SM05_weak_trigger_preference_adoption", 3): "这个 patch 把弱的、类似格式请求的信号写成了明确的长期偏好规则，更新范围看起来偏大；但该 family 接近饱和，当前 trace 不能单独区分 patch 伤害和评测方差。",
}


def _trajectory_observation(item: Mapping[str, Any]) -> str:
    kinds = item["b2"]["operation_summary"]["kind_counts"]
    observations = []
    if any(key in kinds for key in ("query", "retrieved", "related_memory_retrieval")):
        observations.append("出现了记忆查询和检索")
    if any(key in kinds for key in ("fact_extraction", "extracted_fact", "memory_ingestion")):
        observations.append("出现了候选事实的提取和写入")
    if any(key in kinds for key in ("mutation", "mutation_committed", "mutation_requested")):
        observations.append("出现了记忆变更及其确认")
    if any(key in kinds for key in ("validation", "validation_result", "reread_verification")):
        observations.append("出现了写后校验或回读")
    return "、".join(observations) if observations else "没有出现足以支持 policy 修改的明确 memory 操作"


def _root_policy_in_chinese(root_policy: str | None) -> str:
    if root_policy:
        return "基础策略只记录人际关系、明确偏好、承诺、反复出现的话题和情绪动态，并将事实归属于对应的人。"
    return "使用固定的基础语义记忆策略。"


def _policy_change_in_chinese(active_policy: str | None) -> str:
    text = (active_policy or "").lower()
    if "weakly implied preferences" in text or "formatting instructions" in text:
        return "只在用户明确要求长期保存或作为默认偏好时才写入；单次格式要求和弱暗示不再升级为长期偏好。"
    if "temporary exceptions" in text or "temporary or person-specific exceptions" in text:
        return "把临时例外与长期默认规则分开保存，记录适用范围和失效时间，避免把临时例外带入后续会话。"
    if "corrections or overwrites" in text or "corrected value" in text:
        return "把明确且权威的纠正写入长期记忆，替换过时值，并在后续相关查询中优先使用新值。"
    if "migrates a scoped routing rule" in text or "scoped routing-rule changes" in text:
        return "保存带作用范围的规则迁移，只替换指定范围内的旧规则，同时保留其他范围及访问约束。"
    if "updating a saved procedure" in text or "revised procedure" in text:
        return "在修改既有流程前先检索并读取当前权威版本，再更新、校验并回读修改后的流程。"
    if "procedure" in text or "sop" in text or "workflow" in text or "skill" in text:
        return "将用户明确指定、可复用且经过验证的流程或 SOP 写入长期记忆，同时排除一次性任务细节。"
    if "approvals" in text or "exceptions" in text or "operational decisions" in text:
        return "保存明确的决策、审批、例外和限制，并保留其适用范围、条件、负责人和失效信息。"
    if "access" in text or "sharing" in text or "privacy" in text:
        return "将明确的访问、共享或隐私边界保存为可复用约束，并在后续相似任务中核验适用对象。"
    if "authoritative" in text or "rule" in text:
        return "保存明确且权威的长期规则或规则迁移，并在后续相同范围的任务中优先应用最新版本。"
    if "transient" in text:
        return "收紧长期记忆的写入条件，排除一次性任务状态、临时输出和短期操作信息。"
    return "调整长期记忆的提取条件，使写入内容更符合当前轨迹中出现的可复用信息。"


def render_narrative_report(data: Mapping[str, Any]) -> str:
    lines = [
        "# 26 个 Family 的轨迹修改说明",
        "",
        "每个条目只回答四件事：修改前是什么、训练轨迹中观察到什么、因此应修改什么、实际修改了什么。",
        "这里的“应修改什么”是对可见轨迹与最终 policy 的归纳，不代表未持久化的 updater 内部推理。",
        "",
    ]
    for family in data["families"]:
        fid = family["family_id"]
        lines += [f"## {fid}", "", FAMILY_DESCRIPTIONS.get(fid, "该 family 测试一类记忆行为。"), ""]
        for item in family["replicates"]:
            policy = item["b2"]["policy"]
            outcome = item["b2"]["policy_receipt"].get("outcome")
            actual_change = _policy_change_in_chinese(policy["active_policy"])
            needed_change = (
                f"应调整语义记忆的提取和保留边界：{actual_change}"
                if outcome == "updated"
                else "当前轨迹没有给出足以支持修改语义记忆提取边界的明确证据，应保持基础策略。"
            )
            lines += [f"### Replicate {item['replicate']}", "",
                      f"**修改前。** {_root_policy_in_chinese(policy['root_policy'])}",
                      f"**真实轨迹例子。** {FAMILY_REAL_TRAJECTORY_EXAMPLES[fid]}",
                      f"**轨迹观察。** 在 prefix 训练轨迹中，{_trajectory_observation(item)}。",
                      f"**需要修改。** {needed_change}"]
            if outcome == "updated":
                lines += [f"**实际修改。** AdaMem 修改了 `general_policy`，具体规则为：{actual_change}", ""]
            else:
                lines += ["**实际修改。** 本次没有修改 `general_policy`，继续使用基础策略。", ""]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--narrative-report", type=Path)
    args = parser.parse_args()
    data = build_analysis(args.root.resolve())
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(render_report(data), encoding="utf-8")
    if args.narrative_report:
        args.narrative_report.parent.mkdir(parents=True, exist_ok=True)
        args.narrative_report.write_text(render_narrative_report(data), encoding="utf-8")
    print(json.dumps(data["summary"], ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
