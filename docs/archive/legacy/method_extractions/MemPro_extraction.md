# MemPro — precise technical extraction

Sources: `.../technical_reports&good_paper/MemPro.pdf` (20 pp., `arXiv:2606.00619v1`) and repo `/mnt/20t/xubuqiang/Study/MemPro`. Page numbers = PDF pages.

## A. Identity verification

| Item | Value | Locator |
|---|---|---|
| Title | *MemPro: Agentic Memory Systems as Evolvable Programs* | p.1 header |
| Authors | Qingshan Liu¹, Guoqing Wang¹ (equal contribution), Wen Wu¹ (corresponding), Jingqi Huang¹, Xinqi Tao², Dejia Song², Jie Zhou¹, Liang He¹ | p.1 |
| Affiliations | ¹East China Normal University, ²Xiaohongshu Inc. | p.1 |
| ID printed on PDF | `arXiv:2606.00619v1 [cs.CL] 30 May 2026` | p.1 margin |

No venue is printed on the PDF. The README claims "accepted to the **Main Conference of EMNLP 2026**" (`README.md:18`) — README claim only.

**Official implementation: yes.** `README.md:9-11` links arXiv 2606.00619 and `github.com/wanghai673/MemPro`; `README.md:112-117` cites the identical title/authors. Self-description (`README.md:23`): "We introduce MemPro, a framework for automatically evolving agentic memory systems."

**Completeness: partial release.** The runnable MCR package is complete (`initial_framework/` 27 files, `best_versions/` 116 files), but the evolution machinery is not shipped:

- `MemPro/README.md:15-17`: "The workspaces are intentionally lightweight. Historical private runs, backups, and raw analysis logs are not included."
- All four `registry/versions.json` hold exactly two versions (`v0000`=`initial_framework`, `v_best`=`evolved_best`) with `train_score`/`test_score` = **null**; `runs/` and `analysis_notes/` hold only `.gitkeep`.
- The agent's tools (`LogReader, TraceInspector, BaseSelector, VersionCreator, CodeEditor, DebugRunner, MemoryManager, BenchmarkRunner, ResultReader, RegistryWriter`) exist **only inside paper prompts** (Figs. 12–14, pp.18–20); a repo-wide grep returns **zero** implementations. They come from an external `codex` CLI (`scripts/run_evolution.py:41-52`, `shutil.which("codex")` at `:50`).
- `scripts/run_evolution.py:12`: `BENCHMARKS = ("locomo",)` — launcher supports LoCoMo only.
- `scripts/download_data.sh:4-8` downloads **LoCoMo only**; the LongMemEval/NarrativeQA downloaders are never invoked; there is no HotpotQA downloader.
- `best_versions/` = "Best evolved runnable MemPro frameworks" (`README.md:80`) — promoted inference runtime, not a per-iteration checkpoint store. `initial_framework/` = pre-evolution MCR package installed as `mempro_memory` (`pyproject.toml`).

**Repo vs paper disagreements (explicit):**
1. Paper evolves LoCoMo on "154 questions, corresponding to 10% of the full set" (A.3 p.11), but `evolution_workspace.py:262-268` passes `--start-idx 0 --end-idx 154` to a driver where those are **conversation/sample** indices over `locomo10.json` (10 samples), clamped at `eval/locomo_test.py:1153-1155`. The public train split does not implement the paper's question-level split.
2. `versions/v0000/research_agent.py` ≠ `initial_framework/agents/research_agent.py` (18 changed lines); `versions/v_best/research_agent.py` ≠ `best_versions/locomo/mempro_memory/agents/research_agent.py` (15 lines — the cost instrumentation, see E). All other files match exactly.

## B. The update operator

**What is evolved: a runnable MCR *pipeline version* — prompt text *and* executable agent source code.** p.1: "treats the entire MCR pipeline as an evolvable program"; §4.1 p.3: "each node v ∈ V represents a runnable implementation of an MCR pipeline Fv together with its evaluation log Lv."

**Editable surface is hard-limited to 4–6 files** (`evolution_workspace.py:16-26`): `memory_agent.py`, `research_agent.py`, `memory_prompts.py`, `research_prompts.py` (+ optional `final_summarize_prompts.py`, `working_prompts.py`). Retrievers, generators, schemas and eval drivers are never in `versions/`, so code edits are confined to two agent modules (751→769 lines).

**Weights: NO.** No gradient/RL/fine-tuning anywhere — grep for `loss.backward|optimizer|\.step()|state_dict|fine-tune|gradient` returns nothing; `torch` appears only for CUDA device choice (`initial_framework/retriever/dense_retriever.py:79-80`). The learning signal is LLM reflection only (§2.2 p.3, §4.2 pp.4-5).

**Representation/application: whole-file snapshots, not diffs.** `copy_version_files` (`:98-111`) snapshots the core files into `versions/<new>/`; `materialize_runtime` (`:203-237`) copies `best_versions/<bench>/mempro_memory` to `runs/<v>/runtime_parent/mempro_memory`, then overwrites `agents/*.py` and `prompts/*.py` from `versions/<id>/`; `run_eval` sets `PYTHONPATH` to that parent (`:307-316`). The evolved artifact is **executable Python** — e.g. locomo `v0000→v_best` changes `research_agent.py` by 474 diff lines (new `build_retrievers` param, `import re`) and `research_prompts.py` by 215.

## C. Feedback channel — what the updater sees

| # | Input | Locator |
|---|---|---|
| 1 | All node logs, `(vℓ*, Rℓ) = Aevo(Isel, {Lv}v∈V)` | Eq. 1, p.4 |
| 2 | Log tuple `Lv = (Sv, Cv, pa(v), Av)`: training overall score, **category-level scores**, parent, overall failure-mode assessment | §4.1, p.4 |
| 3 | Candidate training-set traces `Γuℓ = {Fuℓ(x) | x ∈ Dtrain}` summarized as `Luℓ = Aevo(Ieval, Fuℓ, Γuℓ)` | Eq. 6–7, p.5 |
| 4 | **Targeted debug replay**: agent picks `x_diag_j = Aevo(Iexp, Rℓ, Dtrain)`; harness runs `τj = Fuℓ(x_diag_j)` | Eq. 4–5, p.5 |
| 5 | The pipeline source itself (readable/editable) | Fig. 13 p.19: "CodeEditor: modify prompts or executable framework logic" |
| 6 | Trace contents: "retrieved evidence, memory outputs, predictions, and traces"; "memory states"; "token usage"; memory reuse/re-index decision | Figs. 12–14 pp.18–20; §4.1 p.4 |

Code side confirms the artifacts: `eval/locomo_test.py:884-901` writes per-iteration `step/plan/temp_memory/decision` + `integrated_memory`; `:932-934` `research_trace_q*.json`; `:643-713` `memory_state.json`/`pages.json`; `:1258-1272` `batch_statistics_*.json` with category averages and an `evidence` field. `Lv` itself carries no traces.

**Rung: F3 (canonical process events), reaching into F4 (provenance joins — per-item `evidence`, integration `sources` page-ids, version-tree parent joins).** Not F5: Eq. 4–5 re-run only the *current* version; no counterfactual comparison.

**Consumes information beyond task trajectory + grader output: YES.** It needs (i) the runnable pipeline source, (ii) a version registry with ancestry/roles, (iii) persisted memory artifacts plus a memory-reuse decision, and (iv) an on-demand "run this version on this example, return the full trace" hook — all harness instrumentation. The boundary is explicit (§8 p.9): "evolution is restricted to the MCR pipeline, while evaluation data, gold answers, judge prompts, and held-out examples are not editable or exposed to the Evolving Agent."

## D. Acceptance / verification gate

**No coded gate; a qualitative agent-decided gate exists only as prompt text.** Fig. 14 p.20: "Accept the version as a new strong base if it improves performance with acceptable regression risk. Keep it as a side branch if it shows a useful direction but is not clearly better overall. … Discard it if it weakens performance, increases instability, or improves only diagnostic traces without improving the primary metric."

- **Evidence:** training-split primary metric vs parent under the same setting, plus success rate, failure count, regression severity, token usage — "Consider token usage only when performance is tied or nearly tied" (Fig. 14 p.20; `MemPro/locomo/AGENTS.md:13`).
- **Threshold: neither fixed nor calibrated — no number is stated.** The only executable selector, `select_base` (`evolution_workspace.py:162-181`), takes `max(train_score)` and otherwise falls back to role order (`evolved_best` > `initial_framework` > candidate); with the shipped null metrics it is purely role-based.
- **On rejection:** recorded as "Discard"/side branch; the child is never promoted. **No automatic rollback**, and `best_versions/` is not a checkpoint store — `AGENTS.md:45-46` forbids editing it during experiments and no code writes to it (reads only at `evolution_workspace.py:32,206`).

## E. Cost / resource accounting

- Paper reports **total tokens only**, task-time inference (§5.5 p.8, Fig. 4 p.8). A.5 p.13: "Token cost is computed over task-time inference only and excludes offline evolution calls." **No wall-clock, money, latency, or per-version cost is reported.**
- Cost is a **tie-breaker, not an objective**: "Consider token usage only when performance is tied or nearly tied" (Fig. 14 p.20); `AGENTS.md:13` "When accuracy is tied or nearly tied, prefer lower token usage."
- **Repo telemetry is effectively absent.** `eval/locomo_test.py:449-459` defines `make_usage_stats`/`approx_tokens_from_bytes` but never calls them; `:534-535` reads `usage`/`research_agent_usage` from result dicts that never set them (`qa_result` at `:937-953` has no `usage`). `versions/v_best/research_agent.py:111-145` *does* aggregate per-iteration `usage`+`llm_calls`, but the shipped `best_versions/locomo/.../research_agent.py` has that block removed (orphaned `_sum_usage_dicts` at `:157`). The other three drivers have no token accounting at all.

## F. Integration surface

**Minimum host contract (code-cited):**
1. Importable `mempro_memory` package (`agents/`, `prompts/`, `retriever/`, `generator/`, `schemas/`) — overlay map `evolution_workspace.py:224-231`; imports `eval/locomo_test.py:25-42`.
2. `versions/<id>/` with the 4 core files and `registry/versions.json` carrying `version_id/parent_version/role/metrics` (`:16-26, 114-151, 240-251`).
3. Eval entry point `eval/<bench>_test.py` accepting `--outdir --start-idx --end-idx` + driver flags, writing per-question JSON/traces (`default_split_args` `:259-278`; `run_eval` `:281-320`).
4. Four OpenAI-compatible roles (`.env.example`) plus dense embeddings `BAAI/bge-m3`.

**Benchmarks/data:** LoCoMo (public, `snap-research/locomo/locomo10.json`, `scripts/download_data.sh:7`); LongMemEval (public HF `xiaowu0162/longmemeval-cleaned`, `download_longmemeval.py:12`); NarrativeQA (public HF `deepmind/narrativeqa`, `download_narrativeqa.py:18`); **HotpotQA 56K/224K/448K — NOT FOUND**: no downloader, no URL, placeholder default `/path/to/hotpotqa/eval.json` (`eval/hotpotqa_test.py:744`).

**Surface size:** `_shared/evolution_workspace.py` **369 LOC** is the whole engine; 16 workspace shims ≈116 LOC; 4 eval drivers 3,896 LOC. A harness adapter touches **~5 files, ~500 LOC** (shared engine, AGENTS.md contract, registry JSON, eval CLI, trace schema).

**Hard blockers:** external `codex` CLI + strong coding model (paper: gpt-5.4-medium, A.5 p.12); paid API keys for 4 roles; `openjdk=21` + `pyserini==0.22.1` + `faiss-cpu`; `BAAI/bge-m3` download; missing HotpotQA long-context data; GPUs optional at eval (CPU dense default) but Qwen runs used 8×H800 (p.13).

## G. Bottom line

- **Runnable in a harness supplying feedback + outcome + trajectory + process events + resource telemetry: PARTIAL.** Outcome/trajectory/process events map well (traces, category scores), but it also demands a version registry, the pipeline source as an editable artifact, and an on-demand re-execution hook, and it needs an externally supplied coding agent — logging alone is insufficient. Resource telemetry is requested by the prompts but not plumbed in code.
- **Single biggest blocker:** the updater is not implemented in the repo. The select/edit/debug/evaluate/accept loop is delegated to an external Codex CLI agent whose tools exist only as names in paper prompts; there is no callable entry point, no gate, no rollback in code.
- **Least sure about:** the exact rung. I claim F3–F4, but "provenance joins" is not a distinction the paper draws, and DebugRunner re-execution could arguably read as replay (it is on-policy, not counterfactual).

## Confidence

**Certain** (verbatim/structural): title, authors, arXiv ID; no weight updates; the 4–6-file editable set; whole-file overlay mechanism; prompt-only gate, no threshold; tools unimplemented; token plumbing absent; HotpotQA data gap; null registry metrics; LoCoMo split-index mismatch; the two `research_agent.py` cross-location discrepancies.

**Shaky:** F-rung placement; whether the private "version registry" holds a richer trace schema than the released `versions.json` (explicitly withheld); per-version evolution cost (excluded from reported cost, so no evidence either way).
