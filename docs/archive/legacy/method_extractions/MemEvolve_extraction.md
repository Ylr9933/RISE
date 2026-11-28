# MemEvolve repo verification — claim test

**Paper availability.** No MemEvolve PDF exists under `/mnt/20t/xubuqiang/MemEvolve` or
`/mnt/20t/xubuqiang/Study/technical_reports&good_paper/`. I found one outside those paths at
`/mnt/20t/xubuqiang/LLM_paper/MemEvolve.pdf` — verified as the paper (`pdfinfo`: "MemEvolve:
Meta-Evolution of Agent Memory Systems", Guibin Zhang et al., 22 pp; `arXiv:2512.18746v1 [cs.CL] 21 Dec
2025`). All paper citations below are from it. Extracted text: `memevolve_paper.txt` in this workspace.

---

## A. Identity

- Title, `README.md:3`: `# MemEvolve: Meta-Evolution of Agent Memory Systems`
- First descriptive paragraph, `README.md:15`: *"This repo is the official implementation of
  **MemEvolve: Meta-Evolution of Agent Memory Systems**."*
- arXiv ID: **yes** — badge `README.md:7` (`arXiv-2512.18746`), BibTeX `README.md:238` `eprint={2512.18746}`.
- **Runnable, not a stub.** Repo root contains **0 Python files**; `README.md:30` says
  `cd Flash-Searcher-main; pip install -r requirements.txt`. The code lives entirely in
  `Flash-Searcher-main/`. Entry points: `evolve_cli.py`, `run_flash_searcher_mm_gaia.py`,
  `run_flash_searcher_mm_xbench.py`, `run_flash_searcher_webwalkerqa.py`; plus `requirements.txt`,
  `.env.example`, `EvolveLab/`, `MemEvolve/`, `FlashOAgents/`.
- **`Flash-Searcher-main/README.md` is Flash-Searcher's own README, not MemEvolve's** (`:3`
  `Flash-Searcher: Fast and Effective Web Agents via DAG-Based Parallel Execution`). MemEvolve adapts it
  (`README.md:251`).
- Counts: Python files outside `Flash-Searcher-main/` = **0**; under it (excl. `mini-swe-agent/`) = **71**;
  whole tree ≈ **36,390** lines. Core: `EvolveLab/` = 9,774 lines, `MemEvolve/` = 3,619 lines.

## B. The Pareto / multi-objective claim

- Flag definition, `evolve_cli.py:674-678`: `--use-pareto-selection`, `default=False`, help *"Use Pareto
  optimality-based selection … (default: False, uses traditional accuracy+token sorting)"*.
- **Actual implementation: `MemEvolve/core/auto_evolver.py:623-761` `_pareto_select_top`.**
- Objectives are extracted at `auto_evolver.py:646-656`:

```python
accuracy = summary.get("accuracy", 0.0)  # Higher is better
total_tokens = summary.get("tokens", {}).get("total_tokens", 999999)
avg_execution_time = self._compute_avg_execution_time(res)
```

- Dominance test, `auto_evolver.py:675`: `not_worse = (acc1 >= acc2 and tok1 <= tok2 and time1 <= time2)`
  → non-dominated sorting at `:686-703`; tie-break scalarization at `:742`:
  `score = 0.6 * accuracy + 0.25 * token_score + 0.15 * time_score`.
- **The three objectives are (accuracy, total_tokens↓, avg elapsed_time↓)** — i.e. exactly
  (Performance, −Cost, −Delay). Paper §4.2, p.7: *"F_j ≜ (Perf_j, −Cost_j, −Delay_j), where higher values
  are preferred in all dimensions. Candidates are first ranked by non-dominated sorting over F_j."*
- **Is cost an explicit objective? YES.** Cost = token consumption (`total_tokens`), minimization.
  Delay = mean `metrics.elapsed_time` in seconds, computed at `auto_evolver.py:573-621`.
- Two caveats: (i) the flag **defaults to OFF** (`evolve_cli.py:676`, `auto_evolver.py:67`); the default
  path `_select_top` (`auto_evolver.py:763-782`) uses only two objectives: `scored.sort(key=lambda x:
  (-x[1], x[2]))` — accuracy then tokens, **no delay**. (ii) The paper says same-Pareto-rank ties break on
  `Perf` alone; the code breaks them on the 0.6/0.25/0.15 scalarization.
- **Token budget: NO.** `grep -rni budget` over `EvolveLab/`, `MemEvolve/`, `evolve_cli.py`,
  `base_agent.py`, `run_flash_searcher_mm_gaia.py` → **zero hits**. Tokens are measured and minimized,
  never capped. The only "budget" in the paper is the survivor budget K (p.8: *"the survivor budget is set
  as K = 1"*), a count of retained architectures, coded as `EVOLVE_TOP_T` (`MemEvolve/config.py:53`).

## C. The update operator

- MemEvolve updates **the memory architecture's programmatic Python source code + config**, and
  separately **the memory store contents** at runtime. It updates **no model weights**.
- `MemEvolve/phases/memory_creator.py:86-120`: `create_memory_system` requires `["provider_code",
  "config_updates", "memory_type_info"]` and writes `base_path / f"EvolveLab/providers/{module_name}.py"`
  (`:111`, `:118-119`); `:137` inserts the enum into `EvolveLab/memory_types.py`; `:163` inserts the
  `PROVIDER_MAPPING` entry; `:245` patches config.
- Paper p.3: *"MemEvolve evolves the programmatic implementations of these modules in a model-driven
  fashion, using feedback from the agent's performance in the inner loop."*
- **Weights: NO.** `grep -rni "optimizer|\.backward\(\)|gradient|fine-tune|finetune|backprop|loss\.step|torch"`
  over `EvolveLab/`, `MemEvolve/`, `evolve_cli.py` → **zero hits**.
- Update representation: `{"provider_code": {class_name, module_name, code}, "config_updates": {...},
  "memory_type_info": {enum_name, enum_value}}`. Inner-loop store update is the abstract
  `take_in_memory(self, trajectory_data) -> tuple[bool, str]` (`EvolveLab/base_memory.py:31`).

## D. Feedback channel — what the updater sees

`AnalysisAgent` tools (`base_agent.py:150-154`):

| Input | Locator |
|---|---|
| `TrajectoryViewerTool(task_logs_dir)` | `trajectory_tools.py:238`; returns `question, is_correct, agent_answer, correct_answer, trajectory_summary, total_steps, elapsed_time, feedback` (`:242-255`, `:377-379`) |
| `StepViewerTool(task_logs_dir)` | `trajectory_tools.py:437`; raw per-step dicts (`:461-500`) |
| `MemoryDatabaseViewerTool()` | `trajectory_tools.py:511`; dumps lines of the provider's memory DB file |
| multi-dim feedback | `TrajectoryFeedbackAggregator.compute_feedback` `:116-173` → `accuracy, status, score_raw, steps{…memory_guidance…}, tools{total_calls, unique_tools, error_like_calls}, text{…}, tokens{…}` |
| prompt context | task stats `phase_analyzer.py:127-132`; the base provider's own source as template `:289-310`; memory DB file paths `:316-322` |

**Rung: F3.** F1 = `accuracy`/`judgement`; F2 = the full `agent_trajectory`; F3 = canonical process events:
per-step `memory_guidance` (set by the harness at `FlashOAgents/agents.py:795`,
`memory_step.memory_guidance = memory_guidance_content`) plus the memory database contents.
**Not F4** — no provenance joins are surfaced to the updater (`MemoryDatabaseViewerTool` just prints file
lines). **Not F5** — no counterfactual replay (`grep -rni "replay|counterfactual"` in code → 0 hits; the
paper only mentions *"A replay interface grants access to the corresponding trajectories"*, §4.2 p.7).

**Consumes information not in the task trajectory and not a grader output? YES** — (i) per-step
`memory_guidance` (the memory system's own injected text), (ii) the memory database contents, (iii)
`metrics.elapsed_time`/`total_tokens`. **Requires harness instrumentation.**
(Caveat: some *providers* keep internal retrieval→memory links, e.g. `memp_memory_provider.py:487`
`self._last_provided_cache.get(query)`, `cerebra_fusion_memory_provider.py:499` `edges_used` — but that is
inner-loop provider logic, not the outer-loop updater.)

## E. Acceptance / verification gate

Two distinct gates.

1. **Validity gate — FIXED criteria** (`MemEvolve/phases/phase_validator.py`). Static check `:224-285`:
   AST syntax, presence of `def provide_memory`/`def take_in_memory`/`def initialize`, required imports.
   Runtime smoke test `:373-...` in an isolated copy of `EvolveLab` + `storage`
   (`_setup_isolated_environment` `:332-371`): import, instantiate, call `initialize()`, `provide_memory()`,
   `take_in_memory()` with **canned** data (`:612-621` `query="test query for memory retrieval simulation"`;
   `:660-674` `result="test result - successful task completion"`) and diff storage file sizes. No held-out
   set, no paired comparison, no performance scalar. `run_validation:86` splits `passed`/`failed`.
   On rejection the caller **raises `RuntimeError`** and halts the round, printing manual-fix instructions
   (`auto_evolver.py:445-477`). The already-written provider file is **not rolled back** by the validator.
2. **Selection gate — paired comparison, no threshold** (`MemEvolve/core/auto_evolver.py`). The base
   provider always competes: `:895` `providers_to_eval = [current_provider] + validated_systems`; winner
   `:944` `self._select_top(finalist_results, k=1)[0]`; `:979` `current_provider = winner`. A candidate
   replaces base only if it wins on the same batch plus new tasks (`:921-923`). Not calibrated from history —
   nothing computes a historical threshold. `self.state["best_provider"]` (`:793`, `:983`) gives implicit
   best-so-far retention, but there is no explicit store rollback; instead the base provider's storage is
   **renamed away** each round so it starts empty (`:822-833`). The only "calibrated" threshold is
   MemFactory's internal `edm_plateau_threshold` (`EvolveLab/config.py:31`), whose success rate is a
   hardcoded placeholder `success_rate = 0.7` (`memfactory_provider.py:848`, `:856`).

## F. Cost accounting in practice

- **Yes, the code logs token and wall-clock cost.** `eval_utils.py:56` `class TokenCounter` — *"Counter for
  tracking token usage and API calls"*; `:60` `self.total_tokens = 0`; `:69`
  `self.total_tokens += (prompt_tokens + completion_tokens)`; `class TaskTimer` `:32-48`. Printed per task by
  the runner, `run_flash_searcher_mm_gaia.py:674-677`:
  `f"| Time: {metrics.get('elapsed_time', 0):.1f}s | Tokens: {metrics.get('total_tokens', 0)}"`.
  Aggregate summary `eval_utils.py:208-213` (`total_tokens`, `avg_tokens_per_task`). These same numbers feed
  selection (`auto_evolver.py:647`, `:650`).
- **The paper reports only task-time inference cost, not the cost of the evolution process itself.**
  Table 3, p.9: *"cost denotes the average API cost incurred per task query, delay measures the average
  execution latency (seconds) per task, and #steps reports the number of agent interaction steps required to
  complete each task."* §5.3, p.11: *"MemEvolve maintains API costs comparable to the No-Memory baseline
  across all benchmarks (e.g., GAIA: $0.085 vs. $0.086; xBench: $0.136 vs. $0.141)"*.
  **NOT FOUND** for the evolution/search overhead: `grep -ni "overhead|total cost|search cost|evolution
  cost|wall"` over the paper → 0 hits.

---

## G. Verdict on our claim

| Sub-claim | Verdict | One-line evidence |
|---|---|---|
| Pareto `(Performance, −Cost, −Delay)` | **CONFIRMED** | Paper §4.2 p.7 defines `F_j ≜ (Perf_j, −Cost_j, −Delay_j)` verbatim; code implements non-dominated sorting over `accuracy`/`total_tokens`/`execution_time` (`auto_evolver.py:646-656`, `:675`, `:742`). Caveats: flag defaults OFF, and the default 2-objective path drops delay. |
| Distils experience into reusable TOOLS | **PARTIALLY CONFIRMED** | True for some systems, not the framework: `SkillWeaverProvider` synthesizes reusable Python functions (`skillweaver_provider.py:281`, `:344`, `:374`; paper A.3 p.19) and evolved Cerebra has tool memory (`cerebra_fusion_memory_provider.py:180-190` `ToolRecord.code`, `:1232`, `:1356`); but evolved Lightweight distils guidance *text* (`:465`, `:1495`) and the outer-loop update operator emits provider code, not tools. |
| Tracks a token budget | **REFUTED** | `grep -rni budget` over all MemEvolve code → 0 hits. Tokens are a minimized Pareto objective and a logged metric, never a cap; the paper's only "budget" is the survivor budget K (p.8) = `EVOLVE_TOP_T` (`MemEvolve/config.py:53`). |
| (added) Unified interface reimplementing ~10 memory methods | **CONFIRMED** | All 15 provider classes subclass `BaseMemoryProvider`; 14 real implementations + 1 template, 0 stubs. Precision: the code ships **12** non-evolved providers, but the paper's twelve include **G-Memory**, which has **no provider file** (`grep -rniE "g-?memory"` over all code → 0 hits), while `memfactory_provider.py` appears **nowhere in the paper**. |

## H. `EvolveLab/providers/` — real reimplementation vs stub

| file | method (class / `MemoryType`) | LOC | REAL / STUB / TEMPLATE | evidence |
|---|---|---|---|---|
| `agent_kb_provider.py` | AgentKB / `AGENT_KB` | 804 | REAL | `:382` `akb_manager.hybrid_search` (TF-IDF+embedding, built `:116`,`:132`); `:640-650` `json.dump` to `agent_kb_database.json` |
| `skillweaver_provider.py` | SkillWeaver / `SKILLWEAVER` | 389 | REAL | `:153-159` keyword scoring over `skills_metadata`; `:374` `_append_skill_to_file` writes generated `.py` (`:274`) |
| `mobilee_provider.py` | Mobile-E / `MOBILEE` | 409 | REAL | `:69-88` jieba token scoring; `:201-214` LLM tips/shortcuts → `_append_tips`/`_append_shortcuts` |
| `expel_provider.py` | ExpeL / `EXPEL` | 447 | REAL | `:109-110` `_text_search` + `_hybrid_success_search`; `:229-240` LLM insights + success trajectories |
| `voyager_memory_provider.py` | Voyager / `VOYAGER` | 349 | REAL | `:260-266` `cosine_similarity` top-1; `:227-234` `encode` + `_save_memories_to_json` |
| `dilu_memory_provider.py` | DILU / `DILU` | 296 | REAL | `:209-214` embedding cosine top-1; `:156-173` summarize + save |
| `generative_memory_provider.py` | Generative Agents / `GENERATIVE` | 321 | REAL | `:194-195` embedding cosine + `:230-235` LLM importance 1-10; `:150-164` encode + save |
| `memp_memory_provider.py` | Memp / `MEMP` | 507 | REAL | `:297-302` `_embed_texts`+`_search`; `:478-508` `_add_new_memory` / `_adjust_memory` LLM rewrite (`:392`) |
| `dynamic_cheatsheet_provider.py` | Dynamic Cheatsheet / `DYNAMIC_CHEATSHEET` | 364 | REAL | `:255-256` embed search + `:320-324` LLM curator writes `global_cheatsheet.txt`; `:344-363` |
| `agent_workflow_memory_provider.py` | Agent Workflow Memory / `AGENT_WORKFLOW_MEMORY` | 318 | REAL | `:254-259` embedding cosine top-k; `:289-317` `_induce_workflow` LLM + `_save_store` |
| `evolver_memory_provider.py` | EvolveR / `EVOLVER` | 687 | REAL | `:458-462` `_search` + `:474` `_calculate_principle_score`; `:653-683` LLM principle + merge + prune |
| `memfactory_provider.py` | MemFactory (**not in the paper**) | 976 | REAL (partial stub sub-path) | `:368-372` `_calculate_std_scores`; `:505-516` episode store + `_evolutionary_distillation`; but `_attempt_anchor_evolution` `:595`,`:599` are `# TODO` and `_calculate_edm:856` hardcodes `success_rate = 0.7` |
| `lightweight_memory_provider.py` | **EVOLVED** (Lightweight) | 1806 | REAL | `:242-268` tiered long/short-term retrieval; `:330-350` LLM `_extract_memories` + `_add_strategic`/`_add_operational`. Docstring `:76-83`; imports `memfactory_provider` (`:1447`,`:1593`) and `memfactory_anchors.yaml` (`:148-151`) |
| `cerebra_fusion_memory_provider.py` | **EVOLVED** (Cerebra) | 1601 | REAL | `:904-981` text path (`_reason_about_task`, `_hybrid_search`, `_graph_expand`) + tool path; `:1028-1048` LLM summary → nodes/edges/tools + `_persist_db`. Docstring `:197-203` |
| `base_provider_template.py` | **TEMPLATE** (`AGENT_KB` placeholder, `:44`) | 174 | TEMPLATE | `:100-106` `memories = []` → empty `MemoryResponse`; `:139` `return (True, "Memory ingested successfully")`; helpers `:153` `return None`, `:163` `return []`, `:168`/`:173` `pass` |

**Counts:** REAL = 14, THIN STUB = 0, TEMPLATE = 1. All 15 subclass `BaseMemoryProvider`
(e.g. `agent_kb_provider.py:273`, `cerebra_fusion_memory_provider.py:196`). Every real provider holds an
explicit memory structure (JSON store, embedding matrix, graph, skill registry, anchor/principle list).
No provider is a pure LLM wrapper.

### Uncertainties (H)
1. `memfactory_provider.py` — main paths real, but its Phase-III anchor-evolution helpers are TODO
   dead-ends and its EDM success rate is a hardcoded placeholder. A stricter reading could downgrade its
   update side.
2. Paper↔code name mapping for baselines is **inferred** from class names and the `MemoryType` enum
   (`EvolveLab/memory_types.py:26-65`); no file quotes an arXiv ID for its baseline.
3. `BaseProviderTemplate.__init__` declares `MemoryType.AGENT_KB` with `# Placeholder` (`:44`).
4. Latent type bug, not a stub: `dilu_memory_provider.py:253` returns a `TrajectoryData` where a `str` is
   expected.
5. Security note: `memfactory_provider.py:46` hardcodes an OpenAI-style `api_key` (`sk-…`) and
   `api_base https://www.dmxapi.cn/v1`.

## Confidence

**Certain** (direct code or PDF text with locators): A (all); B objectives/flag/default-off/no-budget;
C no-weight-updates + source-code representation; D tool list and F3 rung; E validity-gate criteria and
canned smoke data, selection-gate code path; F `TokenCounter`/`TaskTimer` logging and the paper's per-task
cost framing; H inheritance, LOC, and stub detection.

**Shaky / judgement calls**
- B "CONFIRMED": certain that the three-objective Pareto exists and is exactly (Perf, −Cost, −Delay) in the
  paper and in `_pareto_select_top`; the *shaky* part is how much weight it carries, since the default is
  OFF and the default path is 2-objective.
- D "F3 vs F4": certain that no provenance joins are surfaced *to the updater*; a reader who counts
  provider-internal retrieval links (`memp`, `cerebra`) as provenance could argue F4. I judge those to be
  inner-loop, not updater, inputs.
- F "evolution cost not reported": based on a negative grep over the extracted text; the paper has no
  appendix cost table, but a table I did not parse by eye could contain it.
- H: LOC and stub detection are mechanical and certain; the REAL-vs-TEMPLATE border for
  `memfactory_provider.py` and the paper↔method name mapping are judgement calls (see Uncertainties).
- One PDF, v1 only (Dec 2025); a later revision could differ.
