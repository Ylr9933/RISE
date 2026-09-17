# Handoff: the PAST-Bench side

Written on splitting the work in two -- one agent on τ²-Bench, one on PAST-Bench -- so that
the split is a division of directories rather than a race for files.  Read this together with
`docs/agent_coordination.md` (the running log, both sides append) and
`docs/tau2_experiment_plan.md` (what the other side is doing and why).

## Why the split is possible at all

The repository is three slots plus a run layer, and the two benchmarks exercise different
sides of it:

```
benchmark   src/rsimem/benchmarks/{tau2,past}/     one side each
host        src/rsimem/hosts/hermes/               PAST: hermes_past_bridge / hermes_integration
                                                   tau2: hermes_tau2_*
run layer   src/rsimem/campaign/ + experiments/     tau2_arm/provenance/task_selection | PAST runners
method      src/rsimem/memory_systems/             SHARED
```

## Ownership

| area | owner |
| --- | --- |
| `src/rsimem/benchmarks/tau2/`, `experiments/tau2/`, `src/rsimem/hosts/hermes/hermes_tau2_*`, `src/rsimem/campaign/{tau2_arm,provenance,task_selection}.py`, `src/rsimem/memory_systems/outcome_lessons/` | τ² agent |
| `src/rsimem/benchmarks/past/`, `benchmarks/past-bench/`, `src/rsimem/hosts/hermes/{hermes_past_bridge,hermes_integration,hermes_host_adapter}.py`, `experiments/adamem/`, `src/rsimem/evaluation/` | PAST agent |
| `src/rsimem/memory/`, `src/rsimem/memory_systems/{hermes_native,static_writeback,adamem,memq,recuris}/` | **shared -- negotiate before editing** |
| `src/rsimem/run_contract.py`, `pyproject.toml`, `tests/quality/`, `.gitignore` | **shared -- small commits, say so in the log** |

Rules for the shared rows, in order of preference:

1. Prefer adding a new file over editing a shared one.
2. If a shared file must change, keep the commit to that change alone, so the other side can
   see it and revert it without losing unrelated work.
3. Announce it in `docs/agent_coordination.md` in the same commit.
4. Never leave the tree in a state where the full suite fails.  Both sides run
   `pytest tests -q` before committing; it takes about two minutes.

`experiments/adamem/**` is off limits to the τ² side, and the mainline campaign's frozen
worktree (`RSIMem-r8-*`) is off limits to everyone: it runs from its own checkout and its
numbers must not be disturbed.

## The invariants that were expensive to learn

Each of these was a real defect found by measurement, not a style preference.

* **A capability is not an intervention.**  Enabling hermes' memory toolsets produced arms
  that never called a memory tool once in thirty episodes: 224 tool calls, zero to the memory
  tool.  Memory has to be pushed into the turn, not offered as a tool the agent may reach for.
* **A silent parser turns a broken component into a silent one.**  `_parse_lessons` returned
  "no lessons" for replies it could not read, so an updater whose model was spending its whole
  budget on reasoning recorded four episodes of nothing with no error anywhere.  Unreadable is
  not empty; raise.
* **Separate the failure fields.**  A harness failure, an unscorable episode and a failed
  update are three different things.  Collapsing them hides the hardest samples: three of ten
  retail episodes were discarded *after completing*, because scoring failed.
* **An unmeasured episode is not a failure.**  Not in a pass rate, not in a mean, not in a
  classification.  Counting one makes a broken apparatus look like a hard task.
* **Content stays out of the evidence.**  A method may read the conversation; the results row
  and the ledger carry ids, lengths and decisions, never text.
* **Never assemble a comparison by hand.**  Two arms were launched here with a hand-written
  channel pair that differed in two things, one of them accidentally.  Derive the arms
  (`channel_subsets`), or have the tool print its own summary.
* **Measure the baseline before choosing tasks.**  Hard is a property of the task *and* the
  agent *and* the model: a selection validated for one agent is worthless for another (their
  twenty-one "hardest" tasks all pass for the other side's agent).
* **A channel name is not a channel.**  `canonical_events` sat in the vocabulary with no
  producer, so `validate_channels` refused it and the `F3`-`F5` rungs were unreachable on τ².
  The τ² side now produces it (`rsimem/benchmarks/tau2/events.py`); note that the
  `_PRODUCED` table in `outcome_lessons/updater.py` is **per method, not per run stack**.  If
  the PAST arm cannot emit a canonical event stream, it must keep refusing that channel for
  its own runs -- inheriting the yes would give it an empty list and report the absence of a
  producer as the absence of information, which is exactly what the refusal exists to stop.

## What is known to be pending on this side

From the gap inventory in the coordination log, the PAST-side items:

* **`memq` and `recuris` are bridges, not runnable methods.**  Both point at implementations in
  other repositories (`memq/service/memory_service.py`, Recuris' driver); nothing in the run
  path calls them.  Either wire them to a run or record them as readers.
* **No validation and no rollback for method state.**  The PAST side has
  `JsonRevocationRegistry`; the lesson-style methods have nothing.  (The τ² side added
  retirement-by-credit, which is a limited form of the same idea and might be worth sharing.)
* **The retrieval/exposure hook is wired but has no policy installed by default.**  See
  `docs/retrieval_exposure_hook_plan.md`; the production entry point now exists and is
  documented there.
* **The two hosts have different method interfaces.**  PAST methods arrive as a
  `MemorySystemBinding` (registry factory + policy binder) and are injected into the bridge;
  τ² methods arrive as a `MethodContribution` (toolsets, environment, turn wrapper, observe).
  A method written for one is not automatically runnable on the other.  Unifying them is
  probably the next real architectural win, and it is a decision for both sides rather than
  one -- do not do it unilaterally.
