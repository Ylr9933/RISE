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
reason the adapter is not a thin format conversion. **Implemented in
`src/rsimem/memory_systems/memq/projection.py`** (`project_memory_edges`,
`project_memid_pair`, `memq_update_input`), with 25 tests in
`tests/core/test_memq_projection.py`.

1. **The DAG half requires gamma > 0 *and* lambda > 0.** `value_driven.RLConfig` defaults
   `gamma = 0.0` (`value_driven.py:21`) while every shipped YAML sets 0.5 (GPQA 0.35).
   The two halves of the edge die separately, and the distinction matters:
   - the **child-value bootstrap** is skipped when gamma = 0 (`if child_id and gamma > 0`),
     so delta degenerates to `reward - Q(parent)`;
   - the **structural BFS** is dead when gamma*lambda tends to 0, because every depth has
     `(gamma*lambda)**depth < 1e-12` -> `continue`, so `memid_pair` cannot move any ancestor;
   - the **`retrieved_ids` list still updates parents** under gamma = 0 -- that *is* MemRL
     single-step, which is a legitimate arm, not a broken one.
   So the rule is precise rather than blanket: `require_structure=True` (the default) raises
   `MemQStructureInert` unless both factors are positive, and a gamma = 0 arm is reachable
   only by explicitly passing `require_structure=False`, where `memq_update_input` reports
   `dag_is_live: false` instead of hiding it.
2. **Every projected parent and child id must resolve in MemQ's store.**
   MemQ skips unresolvable parents silently (`parent_item = self._store.get(parent_id); if
   parent_item is None: continue`), so feeding it operation ids, or our artifact ids when
   the store keys are different, yields `td_count = 0`. `project_memory_edges` therefore
   requires the caller to pass the store's own id set and raises `MemQUnresolvableMemory`
   naming the offenders -- including the case where a plausible *operation* id is
   substituted for a memory id.
3. **Absent, ungraded and `None` stay distinguishable.**
   - a missing `new_memory_ids[evidence_id]` key raises `MemQUnresolvedNewMemory`
     ("never recorded"), while an explicit `None` means "created nothing" and is projected
     as `new_mem_id: None`, which MemQ represents honestly as `child_q = 0`;
   - an ungraded observation (`outcome_success is None`) raises `MemQRewardUndefined`
     rather than defaulting to failure, because a defaulted reward invents the TD target;
   - missing required edges raise (`ProvenanceStarved` at the graph level) rather than
     becoming an empty list, so the arm is reported starved instead of measured as a no-op.
   `effective_depth()` also recomputes how far credit actually reaches under MemQ's own
   `< 1e-12` stop rule, so a configured `structural_max_depth: 7` is not read as
   "seven hops" when the decay factor stops it at four.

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
- **deliberately not in `memory_systems/registry.py`:** that registry enumerates memory
  *backends* RSIMem's own runtime can drive (`MemorySystemCapability` + `MemoryKind`), and
  MemQ does not implement `MemoryBackend` — it has its own store and loop. `memory_systems/memq/`
  therefore holds a *projection*, and adding a `capability_for("memq")` entry would claim
  something untrue.

## 5. Blockers, stated plainly

- MemQ needs an external **LLM + embedding** provider; the core has no local model path.
- No `tests/` in MemQ, so the projection cannot be validated against their suite — it has to
  be validated by a local JSON-level test that compares our projection to the documented
  `edge`/`memid_pair` shapes.
- The paper-vs-code gaps already recorded in the extraction remain: `normalize_dq` default
  false (no `ε_clip`/`N_i` division), `q_floor`/`q_ceiling` default `None`, BFS depth 7 vs
  the paper's 4. The adapter must read these from config rather than assume the paper.
