# Third-Party Notices

## RRSI: Regularized Recursive Self-Improvement of Agent Harnesses

RRSI is the **subject system under study** -- the harness-evolution method whose
gains RISE decomposes. It is *not* a dependency of the measurement layer:
`src/rise/` reads only RRSI's output artifacts and must never import it (see
`docs/rise/rise_architecture.md`, rule R2, enforced by
`tests/quality/test_rise_boundaries.py`).

Because that coupling is files-and-nothing-else, **RRSI is not vendored**. This
repository holds only the patches that make it runnable here, plus the dataset
pin and setup instructions, in `tools/rrsi/` (68 KB rather than a second copy of
the tree). See `tools/rrsi/SETUP.md`.

- Repository: `https://github.com/google-research/rrsi`
- Commit: `e4d1a7a` (`Update paper link and modify update entries`)
- License: Apache License 2.0
- Copyright: Copyright 2026 Google LLC

Provenance and the local modifications are recorded here because upstream cannot
run in our environment, so every trace we produce depends on patches that live
only in this repository.

### Local modifications

Four patches, all verified to apply cleanly to the pinned commit, in sequence,
and to reproduce our files byte-for-byte.

| Patch | File | Upstream SHA-256 | Patched SHA-256 |
| --- | --- | --- | --- |
| `0001-rise-provider-and-extract-json.patch` | `rrsi/llm.py` | `44099451d4fc21c123f2d0b89604d4948ff8d2a12f72b8509c7da23779eae910` | `2ec31e1a29801b654adc07edb91bb160346717b83245d7377ecc5cc12b21f61d` |
| `0002-rise-harbor-registry-and-policy-provider.patch` | `domains/coding/scripts/run_eval.sh` | `841b3a6d0039a65c9caef80193b457a8ce59fa75cd4a507202ad1e22ed3a633e` | `1acc0f7cd61894a386c7949776dce4c7d33ef3c82da5d2b40f3355b8e66433f5` |
| `0003-rise-per-task-filter.patch` | `domains/coding/adapter.py` | see patch (`45de6db` blob) | intermediate: apply 0003+0004 |
| `0004-rise-explicit-task-filter.patch` | `domains/coding/adapter.py` | see patch (`17024c2` blob) | `4ceba7f6d6078af76adc7abad0162ed7e7ce9ec1ed07afaaf9a7c96e5470afb7` |

1. **Transport substitution (a disclosed deviation, not a reproduction).**
   Upstream reaches Claude Opus 4.8 through `AnthropicVertex`, which requires a
   GCP project; this checkout has none. The transport is replaced with any
   OpenAI-compatible endpoint, configured through `RISE_SEARCH_MODEL`,
   `RISE_SEARCH_BASE_URL` and `RISE_SEARCH_API_KEY` (the `RRSI_*` variables
   remain as fallbacks so an unmodified upstream run is not silently
   redirected). Round-robin across endpoints, retry-and-rotate, `json_only`,
   `extract_json` and `MAX_TOKENS` are otherwise unchanged. Two consequences
   are carried into every result produced with these patches: the search roles
   are **not** the paper's model, and `cache_prefix` is delivered as a stable
   plain text prefix rather than an Anthropic `cache_control` block.

2. **`extract_json` correctness fix (upstream defect, provider-independent).**
   Two bugs, both of which failed *silently* -- `generate` returned a fragment
   and the caller's `json.loads` raised far from the cause:
   - The start of the value was chosen with
     `min(t.find("{"), t.find("["))`, i.e. whichever opener came *first*. A
     reply whose prose contains a bracket was therefore cut from the bracket
     onward. Reproduced live: a model prefixed its object with
     `"Looking at step[1], I propose:"` and `extract_json` returned the
     two-character string `[1]` -- which `json.loads` accepts, so the bad value
     propagated silently.
   - Truncated values were closed with `rfind("}")` / `rfind("]")`, which is
     not string-aware and gives up when no closer exists yet.

   The fix selects the first *parseable* value with
   `json.JSONDecoder().raw_decode` (objects preferred over arrays), repairs
   truncation with a string-aware scan, and -- the actual root-cause fix --
   makes `generate` validate that a `json_only` reply parses, retrying when it
   does not.

   Regression test: `tools/rrsi/test_extract_json.py` (15 checks; run it with the
   RRSI checkout as its argument).
   Documented trade-off: a top-level array reduces to its inner object, because
   no heuristic separates a prose bracket from an intended array without
   reintroducing the first defect, and every search role is contractually
   required to emit an object.

3. **`run_eval.sh`: the Vertex guard, the dataset name, and the registry.**
   The `VERTEXAI_PROJECT` guard (`${VERTEXAI_PROJECT:?...}`) aborted the run on
   any other provider; it now applies only when `VERTEXAI_PROJECT` is set. The
   dataset default becomes `terminal-bench@terminal-bench-2-1`. `--registry-path`
   is now passed explicitly from `RISE_TB21_REGISTRY`, and `POLICY_LLM_KWARGS`
   can extend the policy's LiteLLM kwargs. Note that this file's `DATASET`
   *default* is not the effective value: `adapter.py` always passes
   `CFG["dataset"]`, so the live setting is `domains/coding/rrsi.json`.

4. **`adapter.py`: the per-task include filter.** Upstream builds it as
   `f"terminal-bench/{t}"`, hardcoding the dataset name as a prefix. Harbor
   matches a filter against `task_id.get_name()`, which is the bare task name, so
   the prefixed form matches nothing and every smoke or held-out run died at
   dataset resolution: *"No tasks matched the filter(s)
   ['terminal-bench/extract-elf', ...]. There are 89 tasks available in this
   dataset."* Full-set runs are unaffected, which is why only those paths broke.
   The filter is now the bare task name.

5. **`adapter.py`: the filter is passed even for a full task set.** Upstream
   guarded it with `set(ids) != set(self._tasks)`, so that a full run would not
   emit 89 separate flags. But `evolve_ids()` returns exactly `self._tasks`, so
   that condition is **always false** on the common path -- `baseline`, and every
   full evolve split -- and harbor received no filter at all. It therefore loaded
   the *whole registry dataset* regardless of what `tb21_tasks.txt` said, which
   shows up in the job config as `task_names: None`. Scoping the task list to ten
   entries changed nothing and the baseline ran all 89. The condition is now
   `ids is not None`, so a named task set is always named to harbor.

No baseline, benchmark or search-loop code is modified.

The upstream work is provided under the Apache License 2.0; see
`tools/rrsi/LICENSE` for the full text.

## MemBase Mem0 prompt design

RSIMem's local Mem0-flat prompt artifacts are rewritten from the design of
`FACT_RETRIEVAL_PROMPT` and `DEFAULT_UPDATE_MEMORY_PROMPT` in:

- Repository: `https://github.com/zjunlp/MemBase`
- Commit: `d2aca6c7abcb1d67b331586cb834495d037fa3a6`
- Path: `membase/baselines/mem0/configs/prompts.py`
- Source file SHA-256: `bf92192da5033a6793531d55d87945d8bf8728517e0c0c0690e83cb0e0042849`
- License: MIT
- Copyright: Copyright (c) 2026 ZJUNLP

The local templates retain the memory-construction ideas, but exclude MemBase
answering instructions, dynamic wall-clock text, and instructions to claim
that remembered information came from public internet sources. Local template
and modification digests are exposed through each `PromptArtifact` manifest
record.

The upstream work is provided under the MIT License:

> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in
> all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

## Vendored benchmarks and agents

- PAST-Bench is distributed under Apache License 2.0. See
  `benchmarks/past-bench/LICENSE`, `benchmarks/past-bench/NOTICE`, and
  `benchmarks/past-bench/RSIMEM_MODIFICATIONS.md`.
- Hermes Agent is distributed under the MIT License, copyright 2025 Nous
  Research. See `benchmarks/past-bench/agents/hermes-agent/LICENSE`.
- tau2-bench is distributed under the MIT License, copyright 2025 Sierra
  Research. See `benchmarks/tau2-bench/LICENSE`.
- Other vendored PAST-Bench agents retain their own license files in their
  respective directories under `benchmarks/past-bench/agents/`.
