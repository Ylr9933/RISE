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

Six of the seven channels now have a producer on this stack; only `counterfactual_replay` is
still refused by `validate_channels`, so the `F0`-`F5` ladder is reachable except for its last
rung.  `canonical_events` is produced by the run layer
(`src/rsimem/benchmarks/tau2/events.py`) as a pure function of the recorded episode and carried
on each results row, so every method declaring it is handed the same stream.  It is a
*rendering* of the episode -- typed one-line events, no reward, no database match -- so a
contrast between it and `trajectory` measures presentation and has to be reported that way.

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

Measured so far (our agent and model, no memory):

* **airline**, Recuris' borrowed 21-task selection: **0 tasks with headroom** -- 18 of 21 pass
  three times out of three.  Their selection was validated with τ²'s stock `llm_agent` on
  `gpt-4.1-2025-04-14`, which is not our agent and not a model our endpoints serve.
* **airline**, our own measurement over the 50-task base split: **7 tasks with headroom** --
  7, 32, 44, 39 never passed; 18 and 21 about half the time.  Tasks 32 and 18 are also on
  Recuris' list, which is the useful intersection.  Against those 7, the frozen `L1` artifact
  repairs **none** -- four are walls, two are unchanged, and one got worse (0/4 against a
  baseline of 3/4, p≈0.14).  So airline cannot carry the L-axis here for a second reason.
* **retail**, Recuris' borrowed selection (16 train / 12 dev): **24 episodes measured, 22
  passed, 2 failed** -- task 31 in train and task 63 in dev, one run each.  Four episodes were
  lost to the user-simulator truncation (fixed since; nothing to recover, no trajectory was
  written).  Judge repeats: five trajectories scored twice gave five identical rewards.  A
  two-case difference over 28 tasks is below what the noise floor can resolve, so retail cannot
  carry the L-axis either.
* **telecom** (τ²'s hardest domain: multi-fault diagnostic tasks against a technical-support
  manual): measurement running over the first 20 train tasks.  The single smoke episode failed
  at the step budget, which is why the default budget is now tau2's own (100 steps) rather than
  the 60 this campaign had been using.

## Status

| what | state |
| --- | --- |
| τ² as a benchmark slot (cases, episode protocol, scoring) | done |
| hermes as host, method contributions applied by a host factory | done |
| `outcome-lessons` method: injection, updates, credit, retirement, ledger | done |
| frozen held-out phase, provenance, resume, derived ablations, replicates | done |
| analysis: paired comparison, noise floor, artifact description, artifact diff | done |
| analysis: paired **process** comparison over the event stream | `compare_events.py` |
| first end-to-end L reading, official airline split (30 train / 20 held out) | **flat**, and explained: the baseline is at 0.84 |
| L axis re-run with the event channel, airline train 30, none/L0/L1 | score **flat** (p=1.000); process **not** flat: L1 episodes use 13% fewer user turns (p=0.012) |
| oracle upper bound on the four walls (hand-written procedures, k=4) | **0/28** -- the walls are capability walls, not information walls |
| candidate measurement on our own 7 hard tasks | done: **fixes none of them** -- airline cannot carry the L-axis |
| retail headroom measurement | done: 2 failures in 21 measured tasks; too few to distinguish arms |
| telecom headroom measurement | running (first 20 train tasks) |
| `pass^k` and replicate-aware paired comparison | done |
| all seven channels produced | 6 of 7; `counterfactual_replay` still has no producer |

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
| retail | 100–400 s (13–31 steps) | ~1.5 h |
| telecom | 300–600 s (long, many tools) | ~3 h |

Six arms in parallel are comfortable against the DeepSeek endpoint; hermes' tool registry is
process-global, so parallel arms are separate processes.

## What the instrument has already shown that a score cannot

* **The reward hides its factors.**  Task 7 reached a correct database in 17 of 31 episodes and
  scored zero in all 31: the natural-language criterion wanted a total the agent miscomputed
  ($708 against an expected $1628).  `EpisodeRecord.criteria` keeps the factors apart, and
  telecom's reward does not contain the database check at all.
* **Saturation is measurable, and so is its cause.**  Airline: 4 walls and 7 of 50 tasks with
  any failure.  Retail (borrowed selection): 2 failures in 24 episodes.  Telecom (first 20 train
  tasks): every failure was the step budget, and doubling it gave 20/20.
* **A better memory is not a neutral one.**  Hand-written procedure lessons moved nothing on the
  walls (0/28) and trended *negative* on the tasks the baseline passes (12/24 -> 9/24 -> 5/22,
  p=0.125), which is a direction the field usually assumes away.
* **Process is where the difference is.**  With identical rewards, the arm whose updater sees its
  own history finishes in 13% fewer user turns (p=0.012) while the trajectory-only arm is
  indistinguishable from no memory at all.
* **The event channel changes what the operator writes.**  Replaying the same 26 stored episodes:
  0 of 64 lessons mention a figure or a total without the channel; 11 of 66 do with it.

## The knowledge domain: the one place the domain does not hand over the answer

`airline` and `retail` put the whole policy in the agent's system prompt, so the only thing a
memory can add there is procedure -- and procedure only moves a score when the agent is below
its ceiling, which for this host it is not.  `banking_knowledge` is built the other way round:
97 tasks, 698 documents, and a per-task `required_documents` list (median nine).  tau2 also
ships the access ladder itself, so the question "is this domain retrieval-bound or
application-bound?" is answered by running it rather than by argument:

| leg | `--retrieval-config` | what it is |
| --- | --- | --- |
| floor | `no_knowledge` | no corpus at all |
| realistic | `bm25` | search over the corpus |
| ceiling | `golden_retrieval` | the task's required documents, inlined |

`experiments/tau2/knowledge_report.py` reads recall of the required set out of the stored
episodes and splits failures into retrieval-bound (memory has room) and application-bound (the
same wall the airline hard set showed).  The labelling rule: lessons may carry *procedure and
document classes*, never task-specific facts, and `golden_retrieval` is a control, never a
source for the memory.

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
