# Running a τ² experiment

Everything under this directory drives τ²-Bench through the three-slot pipeline: a
**benchmark** (`src/rsimem/benchmarks/tau2/`, which owns the case list, the episode protocol
and the scoring), a **host** (`src/rsimem/hosts/hermes/`, which produces the agent turns), and
a **method** (`src/rsimem/memory_systems/`, chosen by the run layer).  The run layer
(`src/rsimem/campaign/tau2_arm.py`) composes them and records what happened.

## 1. Environment

The main `.venv` does not have τ² installed, deliberately: adding it would change the shared
environment's pip freeze and fail the baseline test.  τ² runs use `.scratch/w10/.venv`
(Python 3.12), built by `.scratch/w10/install_env.sh`.

```bash
export TAU2_ROOT=$PWD/benchmarks/tau2-bench          # vendored code
export PYTHONPATH=src:$PWD/benchmarks/past-bench/agents/hermes-agent
PY=.scratch/w10/.venv/bin/python
```

Task data (734 MB) is fetched, not committed: `benchmarks/tau2-bench/setup.sh` (add
`--check` to verify).  Which data a run used is recorded in its provenance file.

Models and endpoints are environment variables; the agent and the customer simulator may sit
on different providers, which is what lets a study vary the agent while holding the simulator
fixed:

```bash
export TAU2_AGENT_LLM=deepseek-flash   TAU2_AGENT_BASE_URL=https://api.deepseek.com
export TAU2_AGENT_API_KEY=...
export TAU2_USER_LLM=openai/gpt-5.6-terra TAU2_USER_BASE_URL=https://kuaipao.ai/v1
export TAU2_USER_API_KEY=...
export TAU2_REASONING=low              # the agent's effort; tau2's own runs pin low
export TAU2_UPDATER_LLM=$TAU2_AGENT_LLM      # what a memory method thinks with
export TAU2_UPDATER_REASONING=none           # summarising is not a reasoning task
```

## 2. One arm, two phases

A memory arm is measured in two phases, and the second one cannot learn:

```bash
# train: the method updates from every measured episode
$PY experiments/tau2/arm_run.py --domain airline --split train --tasks 0-29 \
    --arm L1 --method outcome-lessons \
    --channels terminal_outcome,trajectory,update_process_memory \
    --state-dir .scratch/arms/l1 --out .scratch/pilots/l1.train.jsonl

# held out: the same artifact, frozen, on cases it has never seen
$PY experiments/tau2/arm_run.py --domain airline --split final --tasks 0-19 \
    --arm L1 --method outcome-lessons \
    --channels terminal_outcome,trajectory,update_process_memory \
    --state-dir .scratch/arms/l1 --no-update \
    --out .scratch/pilots/l1.final.jsonl
```

`--split` speaks the contract's roles: `train` is tau2's `train`, `final` is tau2's `test`
(the held-out set), `validation` is refused because tau2 ships none.  `--resume` skips cases
already in `--out`; a retail arm is hours of wall-clock.

Add `--judge <model>` for retail, whose reward includes an LLM-judged NL assertion that tau2
pins to `gpt-4.1-2025-04-14`.  None of our endpoints serves that model, so a retail arm
cannot be scored without either an endpoint that does or this override, which is printed
loudly and recorded on every row because it changes what the reward means.

## 3. A whole ablation

```bash
$PY experiments/tau2/sweep.py --name ablation-1 --domain airline \
    --tasks-train 0-29 --tasks-final 0-19 \
    --base-channels terminal_outcome,trajectory \
    --vary update_process_memory,provenance_joins --mode add-one
```

The arms are *derived*, one per varied channel, each differing from the base in exactly that
channel -- because two runs were once launched by hand with a pair that differed in two.
`--dry-run` prints them without running anything.

## 4. Choosing the tasks

A comparison needs tasks that can distinguish the arms: hard for the baseline, fixed by the
candidate.  Measure first, then classify:

```bash
# baseline only, to see which tasks are saturated
$PY experiments/tau2/arm_run.py --domain airline --split final --method none \
    --selection experiments/tau2/splits/airline_from0_v3.json --no-update \
    --arm hr-r1 --out .scratch/pilots/hr-r1.jsonl        # ... and r2, r3

$PY experiments/tau2/classify_tasks.py --domain airline \
    --selection experiments/tau2/splits/airline_from0_v3.json \
    --baseline .scratch/pilots/hr-r*.jsonl
```

It sorts every task into `fixable` / `improvable` / `anchor` / `wall_suspect` and says how
many have headroom.  With `--candidate` as well it writes a selection file of the same shape
as the borrowed ones, which `--selection` accepts directly.  `experiments/tau2/splits/`
explains the borrowed selections and why a task on one of them is not necessarily one *our*
method can fix.

## 5. Reading the results

```bash
$PY experiments/tau2/compare_arms.py  <base>.final.jsonl <arm>.final.jsonl  # paired + McNemar
$PY experiments/tau2/noise_report.py  <arm>-r1.jsonl <arm>-r2.jsonl ...    # the noise floor
$PY experiments/tau2/describe_arm.py  .scratch/arms/<arm>                  # the artifact
```

Three of them because a score alone is not interpretable.  `compare_arms` reports the
disagreements rather than the means and names the cases both arms fail, which are constants
rather than measurements.  `describe_arm` reads the method's own state -- lessons, updates,
credits, retirement, ledger -- and says whether the artifact was ever put in front of the
model, which is what separates "the memory changed nothing" from "the memory was never used".
`noise_report` measures how much one arm moves on its own, which is the band a difference has
to clear; on airline it is roughly one flip in eighty episodes.

## 6. What a row means

Every episode writes one content-free line: the configuration that produced it, the reward and
database match, and three *different* failure fields.

| field | meaning | what it does not mean |
| --- | --- | --- |
| `harness_error` | the episode never ran | — |
| `score_error` | the episode ran and could not be scored | not an agent failure |
| `method_error` | the episode was measured but the method failed to learn from it | not an episode failure |

A row also records `learning`, so a train file and a held-out file are distinguishable after
the fact rather than by remembering which command produced which.  Unmeasured rows are
excluded from every mean; an arm whose updater failed every time is not the condition it
claims to be, which is what `method_failures` in the summary is for.

## 7. Invariants worth not breaking

* **The agent's credentials never go through the environment.**  hermes is given its own;
  the customer simulator and tau2's judge reach theirs through litellm, which reads
  `OPENAI_*`.
* **Content stays out of the evidence.**  Transcripts reach the method (that is what a lesson
  is written from) and never the results row or the ledger.
* **The held-out phase is frozen.**  A phase that kept updating would be scoring an artifact
  it is still changing.
* **One episode per process.**  hermes' tool registry is global, so parallel arms need
  separate processes, which is what the sweep does.
* **`--channels` is the independent variable.**  Two arms in a comparison must differ in
  exactly that, and nothing else.
