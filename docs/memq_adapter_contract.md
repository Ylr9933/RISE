# The MemQ adapter: what RSIMem must project, and when it must refuse

Scope: the RSIMem-side contract for feeding **MemQ** (`/mnt/20t/xubuqiang/Study/MemQ`,
git `e9c55a2`). Everything below is read from that checkout; the reader-facing summary of
the method itself is `docs/method_extractions/MemQ_extraction.md`.

## 1. The exact input MemQ consumes

`memq/service/memory_service.py:697-803` — `compute_bellman_td_and_accumulate(edges, memid_pair)`:

```python
edge = {"reward": float, "retrieved_ids": [parent_ids], "new_mem_id": child_id | None}
memid_pair: dict   # child_mem_id -> [parent_mem_ids], the DAG
```

For each edge, for each `parent_id` in `retrieved_ids`:

```
δ = reward + γ·Q(child) − Q(parent)
ΔQ[parent] += α·δ
```

then a BFS **up** the DAG from `parent_id` (i.e. over `memid_pair[parent_id]`, which holds
*that* memory's own parents) with per-depth discount `(γλ)^depth`, stopping at
`structural_max_depth` (default 7) and skipping any depth where `discount < 1e-12`.

Edges are produced once per task, per epoch, in the runner
(`memq/run/bfcl_rl_runner.py:849-853`), with `new_mem_id` backfilled after
`add_memories` returns the new memory ids (`:919-925`). The DAG is built from the *same*
per-task retrieval list (`:912-917`):

```python
memid_pair[new_mem_id].extend(retrieved_ids_list[task])   # FIFO-capped at 10_000
```

## 2. The projection (both views come from the provenance graph)

The two things MemQ needs are exactly the two kinds of edge RSIMem already publishes
(`memory/provenance_edges.py`), joined per episode:

| MemQ field | RSIMem source | Kind |
|---|---|---|
| `retrieved_ids` | children of the episode's retrieval operation | `ProvenanceEdgeKind.RETRIEVAL` |
| `new_mem_id` | the memory artifact that episode wrote | `WRITE_TIME` / `MUTATION` child, artifact kind restricted to memory artifacts |
| `reward` | `ProvenanceOutcome.success` → `success_reward` / `failure_reward` | per-episode outcome record |
| `memid_pair[child]` | the same `retrieved_ids`, accumulated across episodes | `RETRIEVAL` children of each episode's write |

**Per-occurrence safety is inherited, not assumed.** `memid_pair[key].extend(...)` means
duplicate occurrences must *not* collapse. RSIMem's edges are content-addressed over
`kind/parent/child/operation_id/policy_version`, and `operation_id` hashes
`OperationContext.to_payload()` which contains `episode_id` (`operation_graph.py:384-403`).
Two runs of the same task in different episodes therefore produce **different** edge ids,
so the log's dedup is per-occurrence-correct. This is worth a regression test in the
adapter rather than a comment: if episode identity ever leaves the operation id, MemQ's
structural counts silently change.

## 3. Three fail-closed rules

Every one of these guards a way MemQ reports success while doing nothing. They are the
reason the adapter is not a thin format conversion.

1. **γ > 0 and λ > 0 are required when `provenance_joins` is consumed.**
   `value_driven.RLConfig` defaults `gamma = 0.0` (`value_driven.py:21`), and with γ = 0 the
   child term is skipped (`if child_id and gamma > 0`) and every BFS depth has
   `(0·λ)^depth = 0 < 1e-12` → `continue`. The DAG becomes provably **inert**: supplying it
   perfectly changes nothing. The shipped YAMLs do set γ = 0.5 (0.35 for GPQA), so this is a
   config-omission trap, not the normal path. *A declared channel that cannot influence the
   update is information starvation and must be reported, exactly like a missing one.*
2. **Every projected parent id must resolve to a memory artifact in the store.**
   MemQ skips unresolvable parents silently (`parent_item = self._store.get(parent_id); if
   parent_item is None: continue`), so feeding it operation ids or artifact ids that its
   store does not know would yield `td_count = 0` — the zero-edge failure in a new place.
   The adapter must therefore project *the store's* ids and assert resolvability at
   projection time, not after the run.
3. **Missing required edges raise; they never become an empty edge list.**
   The `"[MemQ] No edges"` log line is a warning-shaped success. RSIMem's side must raise
   (`ProvenanceStarved` today) so the arm is reported as starved rather than measured as a
   no-op result.

## 4. Division of labour (what is instrument, what is method)

MemQ keeps **its own** memory store and its own loop; RSIMem is the instrument that supplies
the task surface, the grading, and the declared channel subset, then reads back what
happened. So the RSIMem-side artefact is an adapter in `src/rsimem/memory_systems/memq/`:

- **supplied already:** `RETRIEVAL` / `INJECTION` / `USE` / `OUTCOME` edges from the use-time
  plane, `DERIVATION` / `WRITE_TIME` / `MUTATION` edges from the write-time plane, the
  per-episode `ProvenanceOutcome`, and `ArtifactKind` to restrict parents to memory
  artifacts.
- **still missing:** RSIMem exposes `persistence` read-only on the native route, so the
  Q-values themselves cannot yet be written through a policy hook. MemQ owns its store
  today, so this is *not* on the critical path for the first working arm — it becomes
  necessary only if we want RSIMem to drive the Q-update as a component policy.
- **not needed:** `resource_telemetry`. MemQ logs tokens and phase timings for its own runs
  (`bfcl_rl_runner.py:932-938`, `:1044-1046`) but its update never reads them.

## 5. Blockers, stated plainly

- MemQ needs an external **LLM + embedding** provider; the core has no local model path.
- No `tests/` in MemQ, so the projection cannot be validated against their suite — it has to
  be validated by a local JSON-level test that compares our projection to the documented
  `edge`/`memid_pair` shapes.
- The paper-vs-code gaps already recorded in the extraction remain: `normalize_dq` default
  false (no `ε_clip`/`N_i` division), `q_floor`/`q_ceiling` default `None`, BFS depth 7 vs
  the paper's 4. The adapter must read these from config rather than assume the paper.
