# MemQ — Technical Extraction Report

Sources: `MemQ.pdf` (converted with `pdftotext -layout` → `memq_paper.txt`) and repo `/mnt/20t/xubuqiang/Study/MemQ` (git `e9c55a2` "Initial commit").

## A. Identity verification

| Item | Value | Locator |
|---|---|---|
| Title | "MemQ: Integrating Q-Learning into Self-Evolving Memory Agents over Provenance DAGs" | paper p.1 (line 1) |
| Authors | Junwei Liao, Haoting Shi, Ruiwen Zhou, Jiaqian Wang, Shengtao Zhang, Wei Zhang, Ying Wen, Zhiyu Li, Feiyu Xiong, Bo Tang, Weinan Zhang, Muning Wen | p.1 |
| Affiliations | SJTU, Shanghai Innovation Institute, NUS, Xidian, USTC, MemTensor | p.1 |
| ID printed | "arXiv:2605.08374v3 [cs.AI] 14 May 2026" | p.1, line 18 |
| Venue | NOT FOUND (no venue printed) | — |
| Code URL | https://github.com/jwliao-ai/MemQ | p.1 abstract, line 41-42 |

**Repo README** (`README.md:1`): "# MemQ: Integrating Q-Learning into Self-Evolving Memory Agents over Provenance DAGs". It claims this identity explicitly (`README.md:5` arXiv badge `2605.08374`; `README.md:154-162` bibtex with the same title/authors). First descriptive lines (`README.md:9-11`): *"Episodic memory allows LLM agents to accumulate and retrieve experience… **MemQ** applies TD(λ) eligibility traces to memory Q-values, propagating credit backward through a **provenance DAG**…"*

**Caveat / mismatch, stated explicitly:** the package is a merged codebase. Core module docstrings still say *"Core MemoryService implementation for the **Memp** procedural memory system"* (`memq/service/memory_service.py:2`) and `"implements the **Memp** procedural memory algorithms"` (`:151-153`); the CLI says *"**MemRL** command-line interface"* (`memq/cli/main.py:1`); `run/run_bfcl.py:1` says *"BFCL Multi-Turn experiments with **MemRL2**"*. This is consistent with paper Appendix C, which says the RAG/MemP/MemRL baselines were run from the official MemRL codebase (§C, p.19). So: same project line, but the MemQ layer sits on a MemP/MemRL-derived harness rather than a clean-room release.

**Completeness:** substantial, not a stub. Present: 6 entry points (`run/run_{llb,gpqa,bfcl,erqa,mmmu,lcb}.py`), 6 config templates (`configs/*_template.yaml`), `requirements.txt`, `pyproject.toml` (console script `memq`), ~18.6k LOC under `memq/` (56.4k including vendored `3rdparty/`). 4 benchmark repos vendored under `3rdparty/`. Absent: no `tests/` directory although `pyproject.toml` sets `testpaths = ["tests"]`; no lockfile; configs require `YOUR_API_KEY_HERE` placeholders (`configs/gpqa_template.yaml:5-6`).

## B. The update operator

**What is updated:** per-memory scalar Q-values attached to episodic memory entries. Each memory is a tuple `mi = (ci, ei, Qi)` (§4.1, p.6). Also, memory *content* is added: proceduralization stores an LLM-distilled "3 to 5 step script" plus raw trajectory on success; on failure an LLM-generated reflection is stored as a separate memory (§4.1, p.6). Repo: Q lives in metadata (`memq/service/memory_service.py:683-690`); content built at `memq/service/builders.py:183-208`.

**Weight updates: NO.** Explicit: "To bypass the intractable combinatorial action space … **without updating the LLM's weights**" (§3, p.5). "All methods use frozen LLM backbones" (§5.1, p.9). README `README.md:19`: "**No Weight Updates**: Frozen LLM backbone — all learning happens through Q-value updates on episodic memories". Repo evidence: no optimizer/gradient code; `torch` appears only for TensorBoard logging (`memq/run/bfcl_rl_runner.py:41`).

**Representation / patch format:** updates are accumulated in an in-memory ΔQ buffer per epoch and flushed at epoch boundaries: `Q(mi) ← Q(mi) + clip(ΔQ(mi)/Ni, −ϵclip, ϵclip)` (§4.3, p.8, Eq. after Eq. 6). Repo: `_accumulated_dq` / `flush_memq_updates` (`memq/service/memory_service.py:192-193`, `:805-839`). The *content* side uses an explicit op dict `{"op": "add"|"update"|"noop", ...}` produced by `prepare_update_op` and applied by `execute_update_op` (`memq/service/updater.py:117-145`).

## C. Feedback channel — what the updater sees

Inputs to the reflection/update step:

| Input | Locator |
|---|---|
| Terminal binary reward `Rj` (1.0 success / 0.0 failure) | Table 3, p.19; `memq/service/value_driven.py:28-29`; `memq/run/bfcl_rl_runner.py:843-846` |
| Retrieved set `Aj` (memory IDs used for the task) | Eq. 5-6, §4.3 p.7-8; edge dict `{"reward", "retrieved_ids", "new_mem_id"}` at `memq/run/bfcl_rl_runner.py:849-853` |
| Bootstrap value `Q(mnew)` of the newly built memory | Eq. 5, p.7; `compute_bellman_td_and_accumulate` `memq/service/memory_service.py:738-762` |
| Provenance DAG `parents(mnew) = Aj`; BFS to ancestors at depth d with `(γλ)^d` | Eq. 6, §4.3 p.8; `memid_pair` built at `memq/run/bfcl_rl_runner.py:912-917` |
| Raw task trajectory τ — fed to Build (proceduralization) and, on failure, to the reflection prompt ("Task: … Failed trajectory: …") | §4.1 p.6; `memq/service/updater.py:208-222` |

**Rung: F4** (= F2 + canonical process events + provenance joins). Retrieval-ID records are process events; `parents(mnew)=A` edges are provenance joins. **Not F5** — there is no counterfactual replay anywhere in the paper or repo.

**Does it need harness instrumentation beyond trajectory + grader output? YES.** The Q-update consumes the per-task retrieved-memory ID list and the child→parent DAG edges, neither of which is in the task trajectory nor a grader artifact. Cite: `memq/run/bfcl_rl_runner.py:995-997` `compute_bellman_td_and_accumulate(epoch_memq_edges, memid_pair)`; `memq/service/memory_service.py:702-715` (edge schema).

## D. Acceptance / verification gate

**NO GATE** on updates. Accumulated ΔQ is applied unconditionally at epoch end (`flush_memq_updates`, `memq/service/memory_service.py:805-839`; called unconditionally for `algorithm == "memq"` at `memq/run/bfcl_rl_runner.py:1002`). Thresholds (α, γ, λ, ε, θsim) are **fixed constants** from config (§4.3; Appendix D Tables 4-9), not calibrated from history per-update. Held-out test splits exist (§5.1 p.8) but are used only for the reported leaderboard, never to accept/reject an update.

The only gate-like logic is build-side and fixed: `ValidationUpdater` returns `{"op": "noop"}` when `not success` (`memq/service/updater.py:264-265`). The default `adjustment` strategy adds a new memory on success and appends a failure-reflection memory on failure, unconditionally (`memq/service/updater.py:285-304`). "Rejection" behavior is therefore: skip memory creation (validation mode) or no-op; Q-updates are clipped/deferred, never rejected.

Small paper-vs-code discrepancy: paper's flush applies an `ϵclip` clip and divides by `Ni` (§4.3); code divides only when `normalize_dq` is true and `q_floor`/`q_ceiling` default to `None` i.e. disabled (`memq/service/value_driven.py:25-30`, `memq/service/memory_service.py:826-833`). Also paper uses BFS depth `D = 4` (Table 3, p.19) while code default `structural_max_depth = 7` (`memq/service/value_driven.py:34`).

## E. Cost / resource accounting

Paper reports **no** token, wall-clock, latency, or money metric in the experiments. Only a complexity remark: "maintaining the provenance DAG incurs continuous storage overhead, and the BFS-based credit propagation costs **O(|Aj| · D) per task**" (§7 Limitations, p.11). Per-benchmark "Max tokens" values appear only as generation caps in Appendix D (e.g. p.19-22).

Cost is **not** a first-class objective — no Pareto front, no cost term in the objective (`max V^πret(M0)`, §3 p.5). Repo *does* log cost telemetry for its own runs: per-batch token counts `tok={batch_input_tokens}in+{batch_output_tokens}out` and phase timings `exec=/rl=/mem=` (`memq/run/bfcl_rl_runner.py:932-936`), plus provider-level token totals (`:1044-1046`).

## F. Integration surface

**Minimum needed from a host harness:** for each task, (1) a task description string, (2) the trajectory text, (3) a binary success flag, and (4) the ordered list of memory IDs retrieved for that task. Plus an LLM provider and an embedding provider (the method calls them; `memq/service/memory_service.py:161-198`). Code that reads host state: `add_memories(..., retrieved_memory_ids_list=...)` (`memq/service/memory_service.py:1128-1160`), `update_values(successes, retrieved_ids_list)` (`:502-545`), `compute_bellman_td_and_accumulate(edges, memid_pair)` (`:697-803`).

**Benchmarks / data:** six — LifeLongAgentBench, BFCL v3, LiveCodeBench v6, MMMU Pro, ERQA, GPQA Diamond (§5.1, p.8-9; README table `README.md:142-149`). All public: BFCL and GPQA data are vendored in-tree (`3rdparty/gorilla/berkeley-function-call-leaderboard/bfcl_eval/data/*.json`, `3rdparty/gpqa/dataset.zip`); LLAB source is vendored at `3rdparty/LifelongAgentBench/`; download links for ERQA/MMMU/LiveCodeBench are in the README table.

**Interface size:** core service package = ~3.2k LOC over 6 files (`memory_service.py` 1915, `updater.py` 383, `configs/config.py` 382, `retrievers.py` 305, `builders.py` 257, `memory_store.py` 230, `value_driven.py` 72). An adapter for a new harness would most plausibly touch those ~6 files plus one benchmark runner (e.g. `memq/run/bfcl_rl_runner.py` 1217 LOC); realistically **~6-8 files, 3-4k LOC**.

**Hard blockers:** needs external LLM + embedding API credentials (no local model path in the core); LLAB additionally needs Docker + MySQL (`requirements.txt:16-17`); no test suite; paper's backbones (`Gemma-4-E4B-it`, `Qwen3.5-35B-A3B`, GPT-4o-mini; §5.1 p.9) may not be obtainable under those names. No GPU requirement in the core path (frozen API LLM).

## G. Bottom line

- **Yes, runnable in such a harness — with one addition.** MemQ needs terminal outcome + trajectory (both provided) **plus** per-task retrieved-memory-ID records and the provenance parent edges; if the harness's "memory operation graph" exposes retrieval sets per task (F4), the fit is direct. No weights are trained, so no extra compute class is needed.
- **Biggest blocker:** the update is only meaningful when the harness can attribute each new memory to the exact set of memories retrieved for that task (`retrieved_ids` + `memid_pair`); without a memory-operation/provenance graph the method degrades to plain γ=0 single-step EMA (MemRL), and the code's `compute_bellman_td_and_accumulate` silently produces no edges.

> **Amendment (2026-09-17, verification pass).** The γ=0 degeneration is not only the
> consequence of a missing graph — it is also the **config default**:
> `value_driven.RLConfig.gamma = 0.0` (`value_driven.py:21`), while every shipped YAML
> template sets `gamma: 0.5` (GPQA `0.35`). With γ=0 the child term is skipped
> (`if child_id and gamma > 0`) *and* every BFS depth has `(0·λ)^depth < 1e-12` →
> `continue`, so the provenance DAG is provably inert **even when supplied correctly**. A
> declared `provenance_joins` channel under γ=0 is information starvation and must be
> reported, not measured. See `docs/memq_adapter_contract.md` §3.
- **Least sure about:** whether the code as shipped reproduces the paper's numbers — the update path lacks the paper's `ϵclip` normalization by default, the BFS depth default differs (7 vs 4), and there are no tests or released result artifacts to verify against.

## Confidence

- **Certain:** title/authors/arXiv ID; no weight updates (stated in both paper §3 and README:19, plus absence of gradient code); update target = per-memory Q-values in a vector store; NO acceptance gate on updates; F4 rung (retrieved-ID + DAG edges required); paper reports no cost metrics beyond O(|Aj|·D).
- **Shaky:** exact runnability end-to-end (no tests, API-dependent, not executed here); the precise numeric discrepancy between paper's `ϵclip`/D=4 and code defaults (I read defaults, not the actual per-benchmark YAML overrides); whether the two GitHub URLs (jwliao-ai/MemQ vs pyproject Homepage MemTensor/MemQ) host identical code.
