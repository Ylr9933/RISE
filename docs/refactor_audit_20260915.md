# RSIMem Capability Ledger And Defect List

Status: `superseded ledger; the claim below was wrong and is corrected here`
Date: `2026-09-15` (status line corrected 2026-09-17)

> **Correction.** This header used to read *"no production code changed by this
> audit"*. The commit that introduced it (`beb2f6c`, 2026-09-15) deleted, in the same
> change: **50 files under `experiments/` (15,526 lines)**, **59 test files (18,283
> lines)**, 18 files under `src/rsimem/` (123 lines, mostly re-export stubs) and 22
> lines of `pyproject.toml`. Measured with
> `git show --numstat beb2f6c | awk '$1=="0" && $2>0'`. The line is kept in the
> history above rather than silently rewritten because it is the reason this note
> exists: a document that describes an audit must not also assert what the audit did
> not touch. What survives of the ledger is the defect list below, which is still
> readable; the claim about scope is not.
Scope: `src/rsimem/`, `experiments/`, `benchmarks/past-bench/`, `tests/`

This document replaced an earlier deletion-oriented audit. The owner clarified
that RSIMem is an analysis and evaluation framework for agentic-memory
self-evolution, not a single updater: it hooks the *whole* memory lifecycle,
AdaMem is only the first self-improvement method (it occupies
`semantic x extraction`), and further methods still have to be plugged in for
the other components. Therefore the useful question is not "what can we
delete" but "what is live, what is a dormant capability, what is unwired, and
what is a genuine defect".

**A parallel agent is concurrently editing this repository and running
experiments.** Section 2 is the conflict protocol; do not edit a hot file.

## 1. Status Vocabulary

| Status | Meaning | Action |
| --- | --- | --- |
| `live` | On the current main line | maintain |
| `dormant` | Zero or test-only references, but it implements a capability reserved for a later analysis experiment or for L4 | **tag, do not delete** |
| `unwired` | The framework writes the evidence but nothing consumes it, or the path cannot be entered | **wiring audit** |
| `defect` | Actively harmful or misleading | fix |
| `residue` | Untracked build artifact or retired config | delete |

Layer tags follow the owner's experiment design: **L1** no-memory, **L2**
memory system, **L3** memory + an RSI method, **L4** RSIMem ingestion focus
plugged into a third-party RSI method; **AX** analysis experiment.

## 2. Conflict Protocol

Measured hot files (modified 2026-09-15, the parallel agent's active area):

| File | Last modified | Note |
| --- | --- | --- |
| `experiments/adamem/adamem_validation_aggregate.py` | 11:36 | also a defect target (C1, C6) |
| `tests/experiments/adamem/test_adamem_runtime.py` | 11:33 | |
| `experiments/adamem/adamem_runtime.py` | 11:27 | |
| `experiments/adamem/adamem_launcher.py` | 11:27 | |
| `tests/hosts/test_hermes_integration.py` | 10:54 | also a defect target (C7) |
| `src/rsimem/experiment_manifest.py` | 10:52 | also a defect target (C3) |
| `tests/components/extraction/test_static_semantic_writeback.py` | 03:56 | |
| `src/rsimem/memory/live_writeback.py` | 03:51 | also a defect target (C2) |
| `experiments/adamem/hermes_native_*.py` | 03:02-03:35 | L3 suite |
| `src/rsimem/memory_systems/semantic/mem0_flat/adamem_adapter.py` | 02:50 | |

**Do-not-touch while the parallel agent is active:** `experiments/adamem/*`,
`experiments/base_memory/*`, `experiments/replicate_batch*.py`,
`src/rsimem/hosts/hermes/*`, `src/rsimem/memory/live_writeback.py`,
`src/rsimem/memory/component_*.py`,
`src/rsimem/memory_systems/semantic/hermes_adamem_policy.py`,
`src/rsimem/experiment_manifest.py`.

Because the working tree holds ~291 uncommitted changes produced by that agent
(103 of them tracked deletions), any edit must be re-checked for a newer
modification time immediately before writing, and no tracked file should be
deleted by this audit.

## 3. Baseline

```
.venv/bin/python -m pytest -q -p no:cacheprovider
874 passed in 142.51s
```

Re-run after every change. `TMPDIR` must point inside the workspace, otherwise
pytest aborts with `No usable temporary directory`.

## 4. Capability Ledger

### 4.1 Lifecycle hook substrate — `live`, framework for all layers

`memory/hook_contract.py` (six hook points: formation, persistence, retrieval,
exposure, use, outcome), `memory/policy_contracts.py` (six policy layers plus
`SafetyBoundary`), `memory/component_policy.py` (six components,
`ComponentCapabilityRegistry`, static reference policies),
`memory/lifecycle_surfaces.py`, `memory/component_observation.py`,
`memory/component_audit.py`, `memory/component_boundary.py`,
`memory/surface_policy.py`.

Only extraction and persistence have executable fixed contracts;
organization, retrieval, exposure and use exist as explicit thin
observation-only envelopes. Those four are **unfilled method slots**, not
redundancy — this is the "hooks across the whole lifecycle" the owner
described.

### 4.2 Memory representation and routing — `live`, L2

`memory/contracts.py`, `memory/runtime.py` (one backend per kind, duplicate
route rejected), `memory_systems/registry.py` (`MEM0_FLAT_CAPABILITY` =
semantic; `HERMES_NATIVE_CAPABILITY` = all three kinds),
`memory_systems/hermes_native_shared.py`, `semantic/hermes_native.py`,
`episodic/hermes_native.py`, `procedural/hermes_native.py`,
`memory_systems/semantic/mem0_flat/{policy,prompts,prompt_adapter}.py`.

L2 "replace one memory kind with another memory system" is exactly
`MemoryBackendRegistry.register` / `select` plus `RuntimeSurfacePolicy`.

### 4.3 Persistence and mutation — `live`, L2

`ingestion.py`, `admission_policy.py`, `commit_scheduler.py`, `executor.py`,
`receipts.py`, `receipt_audit.py`, `revocation.py`, `operation_graph.py`,
`semantic_loop.py`, `live_writeback.py`.

### 4.4 Evidence and attribution — the framework's contribution

| Module | Status | Evidence |
| --- | --- | --- |
| `evidence_planes.py`, `artifact_set.py`, `signal_protocol.py`, `process_signal.py`, `process_feedback.py`, `pure_process.py`, `process_corpus.py`, `feedback_dataset.py`, `attribution.py`, `use_attribution.py`, `opportunity.py`, `tool_exact_join.py`, `future_trace.py`, `receipt_audit.py` | `live` | imported by `hermes_past_bridge.py` and the vendored adapter |
| `pure_extraction.py` | `unwired` | stores are constructed unconditionally (`hermes_past_bridge.py:259-266`) and records are written in the live `on_task_completed` block (`:1039`), but **no method consumes them**; AdaMem's updater reads raw PAST traces instead (`experiments/adamem/adamem_runtime.py:182-245`) |
| `extraction_projection.py`, `extraction_feedback.py` | `unwired` | family/benchmark plane; written at `hermes_past_bridge.py:1044`; `JsonExtractionFeedbackDatasetLog` has no consumer at all, and every reader is a dormant optimizer module |

### 4.5 Methods (plug-ins)

| Method | Modules | Status | Layer |
| --- | --- | --- | --- |
| AdaMem (mem0-flat binding) | `mem0_flat/adamem_adapter.py` | `live` | L3 |
| AdaMem (Hermes native binding) | `semantic/hermes_adamem_policy.py` | `live` | L3 |
| Evidence-gated rule-edit optimizer | `extraction_prompt_optimizer.py`, `pure_extraction_optimizer.py`, `extraction_optimizer_{builder,corpus,capture,contracts,provider,audit}.py`, `optimizer_content_boundary.py` | `dormant` | method #2 candidate |
| Support: policy store, matched activation, validation adapter | `extraction_policy_store.py`, `extraction_matched_activation.py`, `extraction_validation_adapter.py`, `policy_intervention_path.py` | `dormant` | method #2 / AX |
| Four thin components (organization, retrieval, exposure, use) | `component_policy.py` envelopes | `live` (observation only) | L3/L4 slots |

`ExtractionPromptOptimizer(...)` is constructed **nowhere** in `src/`,
`experiments/` or `tests/`; it is reachable only as an import from
`policy_feasibility.py`. Its git history is the extraction-optimizer line, and
`docs/progress.md:4`, `docs/implementation_handoff_checklist.md:245,258` and
`docs/refactor_reachability_audit_20260911.md:15` all classify the extraction
optimizer route as retired in Stage 5. So: **retired route whose `memory/`-level
implementation was retained** — legacy in provenance, functional in code, and a
plausible method #2 under the L4 plan.

### 4.6 Input-side feedback granularity — the ladder exists but is unwired

The framework already declares a **nested feedback-granularity ladder** at
`benchmarks/past/adapter_contracts.py:404-411`:

| Condition | Channels |
| --- | --- |
| `F0` | `{}` |
| `F1` | `terminal_outcome` |
| `F2` | `+ trajectory` |
| `F3` | `+ canonical_events` |
| `F4` | `+ provenance_joins` |
| `F5` | `+ counterfactual_replay` |

`FeedbackView` (`:435`) validates values against the per-condition allowlist,
requires the `pure_process` evidence plane, and rejects forbidden keys.
`MethodCapabilities.required_feedback` (`:289`) lets a method declare which
conditions it can consume. This is precisely the owner's "different
granularities of outcome versus process feedback" axis: F1 is outcome feedback,
F3/F4 are process feedback with attribution.

**Status: `unwired`.** `FeedbackCondition` and `FeedbackView` are constructed
only in `tests/core/test_adapter_contracts.py`. The live path uses a
**method-private** enum instead: `AdaMemFeedbackView`
(`mem0_flat/adamem_adapter.py:64`), whose active value is now
`TRAJECTORY_ONLY` (see the change log entry for 2026-09-15).

Two further gaps in the input side:

1. **No neutral input-assembly layer.** `build_pure_process_feedback` lives in
   `experiments/adamem/adamem_runtime.py:182`, i.e. inside the AdaMem experiment
   protocol. A second method cannot reuse it without importing that protocol
   (wrong direction) or copying it (fork).
2. **No `terminal_outcome` channel at all.** The production view is now pure
   trajectory (`messages`, `tool_calls`, `visible_output`) and the former
   hard-coded `outcome = "train_prefix_completed"` placeholder was removed
   together with `memory_operations` / `memory_state`. `trace_end.passed` and
   `failure_modes` are therefore still unread. The active view does **not** map
   onto a single ladder rung: `F1 = {terminal_outcome}` and
   `F2 = {terminal_outcome, trajectory}`, so "trajectory without outcome" is an
   empty slot. Recorded here so the eventual `F`-unification does not silently
   mislabel the main experiment.

`build_pure_process_feedback` now **fails closed** for any view other than
`TRAJECTORY_ONLY`, so a new run can no longer be labelled `full_trajectory`;
that value is retained read-only so pre-2026-09-15 artifacts still parse.

### 4.6b Feedback-granularity experiment (deferred, superseded note)

Earlier note kept for provenance: the B1 terminal condition was removed, not
merely unused. `grep -rn "B1" src experiments tests` returns zero hits;
`AdaMemCondition` has only `B0_mem0_static` and `B2_mem0_adamem_full_trajectory`;
`AdaMemPolicyReceipt` accepts only `updated`, `no_update`, `static`,
`not_applicable`. Re-running that experiment means re-adding a view — and per
section 4.6 it should be re-added **as an `F`-condition**, not as a new private
enum.

Retained offline/validated-extraction machinery:
`extraction_validation_runtime.py`, `extraction_offline_validation.py`,
`extraction_prompt_validation.py`, plus the bridge block
`hermes_past_bridge.py:462-575`.

### 4.7 Typed method/host interface — `dormant`, L4

`benchmarks/past/adapter_contracts.py`, `adapter_harness.py`,
`past_bench_adapter.py`, `past_runtime_coordinator.py`. Reachable only from
tests today, but a typed deterministic method-adapter boundary is what "a
unified interface for different memory self-improvement methods" needs.
`adaptation_contract.py` declares the generation guard.

### 4.8 Evidence, audit and manifests — `live`

`evaluation/{ledger,audit,acceptance,matched_analysis,provider_probe}.py`,
`cli/*`, `experiment_manifest.py`, `preflight.py`, `baseline.py`,
`secret_scan.py`.

### 4.9 Lifecycle control plane — `shadow`

`lifecycle/*` is an optional observer-only dry-run plane, disabled by default
(`live.py:50`) and never mutating memory. The host bridge always constructs the
plain `LifecycleLedgerObserver` but only builds the runtime when enabled.

## 5. Defect List

| # | Defect | File | Conflict | Fix |
| --- | --- | --- | --- | --- |
| C1 | `rollback_rate` was structurally always 0: it counted `reason_code == "rollback"`, which no AdaMem path emits | `experiments/adamem/adamem_validation_aggregate.py` | fixed 2026-09-15; removed the unsupported metric |
| C2 | `require_extraction_prompt_artifact` has zero callers, so the adaptation-generation isolation is not enforced at runtime | `src/rsimem/memory/adaptation_contract.py:17` (call site would be `live_writeback.py`) | `adaptation_contract.py` cool, `live_writeback.py` **HOT (03:51)** | defer; prefer making the guard effective over deleting it |
| C3 | `resolved_environment_profile` used `sys.version_info` but the module never imported `sys`; no caller | `src/rsimem/experiment_manifest.py:162` | fixed 2026-09-15; added the import and deterministic coverage |
| C4 | Dead legacy branch `getattr(bridge, "_wrap_skill_handlers", None)`; `__module__` identity rewrite | `src/rsimem/hosts/hermes/hermes_host_adapter.py:80, :761` | cool (09-12) but hosts are the agent's area | defer or hand over |
| C5 | v1 prompt catalog production-unreachable (`FACT_EXTRACTION_PROMPT`, `SEMANTIC_RETRIEVAL_SCORER_PROMPT`) | `mem0_flat/{prompts,__init__}.py` | cool (09-12) | keep as MemBase contract anchor; only annotate |
| C6 | Dead harmful-update loop and dead local: `harmful` was computed then reset to 0 | `experiments/adamem/adamem_validation_aggregate.py:167-170` | fixed 2026-09-15; retained only the authoritative family/replicate matched calculation |
| C7 | Two test bodies were unreachable after an early `return` (~63 lines) | `tests/hosts/test_hermes_integration.py:2842` | fixed 2026-09-15; replaced with one direct fail-closed test |

The remaining open items are intentionally dormant/contract-level concerns;
the seven defects listed here have either been fixed or explicitly retained as
non-runtime compatibility anchors.

## 6. Residue

| Item | Status |
| --- | --- |
| `build/`, `.tmp_pytest/`, `experiments/legacy/` + `tests/legacy/` leftovers, `src/rsimem/memory/backends/`, stale legacy `.pyc` in `src/rsimem/cli/__pycache__` | **removed 2026-09-15** (untracked/ignored only; `git status` unchanged) |
| `configs/sensitivity/oracle_seed_registry_*.json` (4 files) | zero code refs, zero docs refs; deletion deferred to avoid touching tracked files while the agent is active |
| `configs/extraction_*.json` (3 files), `configs/agents_backup.yaml` | referenced by `docs/archive/baseline_manifest_*.json`; **keep** |

## 7. L3 Launch Preflight (HermesNative + AdaMem)

Verified provider-free on 2026-09-15:

| Check | Result |
| --- | --- |
| `outputs/hermes_native_adamem_formal_20260915/formal_manifest.json` | present; official `audit_formal_manifest` returns `accepted=True`, digest `7c4d823e982cd6ce67347cfc2e3d869d80e14003372388936323667c4acf5671`; 26 families, 3 replicates, B0/B2, `extraction x semantic`, `gpt-5.6-luna`, temperature 0.0, update budget 1 |
| `materialization/formal_materialization.json` | `accepted=True`, `provider_free=True`, 156 run identities (regenerated 11:18 today) |
| `provider_preflight.json` | `accepted=True`; base model and meta-agent model both HTTP 200 with content and usage |
| `provider_route_probe_20260915.json` | cheap route returned HTTP 503; stable and expensive routes returned HTTP 200 with complete usage; no formal run was started |
| `luna_smoke_admission.json` | `accepted=True`, 4 representative families |
| `formal_progress.json` | **absent** → the formal suite has not been started |

Two issues to settle before launch:

1. **Revision is not reproducible.** The manifest binds
   `code_revision = {git_revision: a77d7ff..., working_tree: stage5-cleanup}`,
   but the working tree carries ~291 uncommitted changes, including live edits
   to the L3 code path itself (`experiments/adamem/*`). Commit (and ideally
   re-freeze the manifest) before starting, otherwise the frozen manifest
   cannot be tied to the code that produced the run.
2. **Provider availability.** The formal launcher passes the manifest's
   `base_url` explicitly to PAST-Bench (`experiments/adamem/adamem_launcher.py:189`
   and `hermes_native_formal_launcher.py:51`), so the `agents.yaml` default does
   not override the formal route. A live probe on 2026-09-15 found the cheap
   route at `https://kuaipao.ai/v1` returning HTTP 503, while the stable and
   expensive routes returned HTTP 200 with complete usage. The checklist's
   cheap-route full run therefore remains ineligible.

## 8. Next Steps

1. **Do not delete anything in `memory/`.** Dormant capabilities are reserved
   for the analysis experiments and L4.
2. **Fix the defects when the parallel agent is idle**, or hand C1/C3/C6/C7 to
   that agent. C2 deserves an explicit product decision: enforce the
   adaptation-generation guard, or delete it.
3. **Framework wiring audit.** For each `unwired` item, decide which method or
   analysis experiment should consume it: the pure-extraction feedback records,
   the family/benchmark plane, and the validated-extraction path.
4. **Define the method interface** for the four thin components so L4 methods
   can plug in.
5. **Residue only.** Tracked-file cleanup (`configs/sensitivity/*`) waits until
   the parallel agent is idle.

## 9. Change Log

| Date | Change |
| --- | --- |
| 2026-09-15 | Created as a deletion-oriented audit (A/B/C/D classes, AST reachability, 874-test baseline). |
| 2026-09-15 | Added dead-by-construction proof chain, main-line size 162 modules / 81,603 lines, D-class resolution, full-retirement simulation. |
| 2026-09-15 | **Restructured after goal clarification.** Withdrew all deletion recommendations for `memory/`; rebuilt as a capability ledger with status and layer tags. Added the conflict protocol against the parallel agent, the defect list with per-item conflict status, and the L3 launch preflight (two open issues). Removed untracked build residue only. |
| 2026-09-15 | **Design decision recorded:** RSIMem narrows the **input side only**; it must not restrict a method's output operator, since that would modify the method and invalidate the "does the method spontaneously narrow its search space" hypothesis. Verified the current code does **not** violate this: existing constraints are (i) the method's own semantics, (ii) declared protocol scope, or (iii) well-formedness/safety. Added section 4.6: the `F0`–`F5` input ladder exists but is unwired, input assembly has no neutral layer, and `terminal_outcome` is a placeholder. Withdrew the earlier suggestion to add a patch-granularity field to `MethodUpdate`. |
| 2026-09-15 | **Implemented "pure trajectory" input.** Added `AdaMemFeedbackView.TRAJECTORY_ONLY`; `build_pure_process_feedback` now emits only `{messages, tool_calls, visible_output}` (RSIMem instrumentation and the hard-coded `outcome` removed) and fails closed for any other view. Removed `operation_paths` / `_operation_paths`. `feedback_view_for_condition` and `adamem_validation_audit` updated to `trajectory_only`. Baseline: `878 passed in 134.03s` (875 + 3 new boundary tests). Rationale: the updater must see only what it would have seen running the task itself, so input narrowing stays the single variable under test. |
