# τ²-Bench experiment plan

What runs make the table, why each one is there, and what is measured.  Statuses are
current as of the last update; the coordination log (`docs/agent_coordination.md`, R10–R22)
carries the evidence behind each claim.

## The claim

A memory system can only improve its *operator* -- as opposed to accumulating more of the
same -- if its updater is shown its own update history: what it decided earlier, and what
those decisions turned out to be worth.  The experiment makes that a channel declaration, not
an argument: two arms run the same method and differ in exactly one feedback channel.

## The slots

```
benchmark  src/rsimem/benchmarks/tau2/     cases, episode protocol, scoring
host       src/rsimem/hosts/hermes/        agent turns, tools, environment, usage
method     src/rsimem/memory_systems/      what is remembered and how it is updated
run layer  src/rsimem/campaign/            composes them, records what happened
```

Nothing in the run layer imports a host or a method; nothing in a host imports a method.
Adding a method is a contribution there, never an edit to a slot.

## The arms

| arm | method | channels | what it tests |
| --- | --- | --- | --- |
| `none` | — | — | the floor: no memory at all |
| `L0` | `outcome-lessons` | `terminal_outcome,trajectory` | memory that accumulates: the updater sees each episode, never its own decisions |
| `L1` | same | `+update_process_memory` | the updater also sees its own earlier updates and their credited outcomes |
| `L2` | same | `L1+provenance_joins` | and which of its lessons reached which episodes -- the operator that retires lessons nothing came of |

`--channels` is the independent variable, and `channel_subsets` derives the arms from a base
so that two arms differ in exactly the declared channel.

## The protocol

Two phases per arm, because a held-out score has to describe a frozen artifact:

```
train   airline train (or a chosen selection), the method updates
final   the same artifact, --no-update, on cases it has never seen
```

## Choosing tasks: measure before running

A task where the baseline already succeeds cannot show that memory helps; a task where
nothing succeeds cannot either.  Which tasks those are is a property of the task **and** the
agent **and** the model, so it has to be measured here rather than borrowed.

```
arm_run --method none --no-update, k replicates   -> per-task baseline rate
arm_run --method outcome-lessons, ... , k reps    -> per-task candidate rate
classify_tasks.py                                 -> fixable / improvable / anchor / wall_suspect
```

Measured so far (airline, our agent and model, no memory):

* Recuris' borrowed 21-task selection: **0 tasks with headroom** -- 18 of 21 pass three times
  out of three.  Their selection was validated with τ²'s stock `llm_agent` on
  `gpt-4.1-2025-04-14`, which is not our agent and not a model our endpoints serve.
* Our own airline headroom: **7 of 50 tasks** -- 7, 32, 44, 39 never passed; 18 and 21 about
  half the time.  Tasks 32 and 18 are also on Recuris' list, which is the useful intersection.

## Status

| what | state |
| --- | --- |
| τ² as a benchmark slot (cases, episode protocol, scoring) | done |
| hermes as host, method contributions applied by a host factory | done |
| `outcome-lessons` method: injection, updates, credit, retirement, ledger | done |
| frozen held-out phase, provenance, resume, derived ablations, replicates | done |
| analysis: paired comparison, noise floor, artifact description, artifact diff | done |
| first end-to-end L reading, official airline split (30 train / 20 held out) | **flat**, and explained: the baseline is at 0.84 |
| candidate measurement on our own 7 hard tasks | running |
| retail headroom measurement | not started |

## What a null result needs in order to mean something

Three checks, all of which the tooling answers:

1. **Was the memory used?**  `describe_arm` reads the ledger: injections per episode, lessons
   per turn, characters.  A memory arm that never injected is not a memory arm.
2. **Did the arms build different artifacts?**  `diff_arms` compares lesson sets by content
   hash.  The first reading: ninety lessons each, **zero textual overlap** -- the same themes
   phrased differently.  So the manipulation changed the wording and not the content, which is
   a fact about the method's operator, not about memory.
3. **Can the tasks distinguish the arms at all?**  `classify_tasks` and `noise_report`.  A
   domain where the baseline scores 0.84 has one case of noise per twenty and three cases of
   headroom, so nothing below a three-case difference is detectable there.

## Costs, measured

| | per episode | per arm, 20 cases, 1 replicate |
| --- | --- | --- |
| airline | 60–200 s | ~40 min |
| retail | ~400 s | ~2.2 h |

Six arms in parallel are comfortable against the DeepSeek endpoint; hermes' tool registry is
process-global, so parallel arms are separate processes.

## Known limits

* **No second method on τ² yet.**  `memq` and `recuris` are bridges to implementations in
  other repositories, so the method slot currently holds `hermes-memory` and
  `outcome-lessons` only.
* **`canonical_events` and `counterfactual_replay` have no producer** and are refused rather
  than silently empty; the channel ablation is over five channels, not seven.
* **Retail needs a judge override.**  Its reward includes an LLM-judged NL assertion pinned to
  `gpt-4.1-2025-04-14`, which no endpoint we have serves; `--judge` overrides it loudly and
  every row records that it was overridden.
* **Mock is not an instrument.**  Four models scored identically on all ten tasks, and two of
  those tasks are unwinnable by construction (`check_mock_task_defects.py`).
