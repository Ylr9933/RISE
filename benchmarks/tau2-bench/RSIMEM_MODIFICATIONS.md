# tau2-Bench in RSIMem: provenance

| | |
|---|---|
| Upstream | <https://github.com/sierra-research/tau2-bench> (Sierra) |
| Harness commit | `8ebb7499622fc2be9b9d510d6f7a7653461f4f29` |
| Data revision | tag `v1.0.1` — the release that corrected 75+ retail/airline tasks |
| License | Apache-2.0 (upstream `LICENSE` kept in this directory) |
| **Our changes to the harness** | **none** |

## What is vendored, and what is not

Vendored (5.0 MB, 251 Python files): `src/`, `pyproject.toml`, and upstream
`README.md`, `CHANGELOG.md`, `LICENSE`.

**Not vendored:** `data/` (734 MB) — fetched by `setup.sh` into `data/` in this
directory, which `.gitignore` excludes; plus upstream `docs/`, `figs/`, `examples/`
and `scripts/`, which are not needed to run a simulation.

## Deliberate: this tree carries no third-party patch

The checkout this was copied from (`.scratch/w10/tau2-bench`, assembled by W10's
`setup_tau2.sh`) had **Recuris' 901-line patch applied**. That patch adds harness
switches to `src/tau2/orchestrator/orchestrator.py` (`TAU2_GATE_TERM`,
`TAU2_GATE_TERM_WM`, `TAU2_GATE_TERM_V5`, `TAU2_GATE_TERM_A2`), and touches
`config.py`, `agent/llm_agent.py`, `agent/write_review.py`, the telecom environment
and the knowledge pipeline.

**The first vendoring pass copied that patched tree.** It was caught by grepping the
copied source for those switches and reverted before anything was committed, by
restoring `src/` from the pinned commit in the source checkout and re-syncing.

The reason is a measurement requirement, not tidiness: a row's score must not depend
on another method's harness features. Our rows drive the turn loop themselves and use
tau2 as the task and score source, so Recuris' orchestrator switches are irrelevant
to us and would only make our numbers unattributable.

**Consequence to disclose:** Recuris' own tau2 runs use their patched tree; ours use
pristine upstream. The *task data is identical* (same `v1.0.1` tag), so the
difference is harness, not tasks.

## Why the harness commit is Recuris' pin

`8ebb7499622fc2be9b9d510d6f7a7653461f4f29` is the commit Recuris'
`third_party/tau2/upstream.commit` pins. Using it means the only harness difference
between their runs and ours is *their patch* — the difference we intend to state
rather than hide.

## Data is required at runtime

`tau2.utils.DATA_DIR` resolves to `TAU2_DATA_DIR` when it is set, and otherwise to
`<this directory>/data`. Every domain's `tasks.json`/`db.json` and the user
simulator's `simulation_guidelines*.md` live there, so a run without data does not
work at all (and the user simulator is part of the measuring instrument, which is why
its bytes are pinned upstream rather than edited here). `setup.sh --check` reports
whether the data is present.

## Reproduce

```bash
bash benchmarks/tau2-bench/setup.sh            # fetch the data at the pinned tag
bash benchmarks/tau2-bench/setup.sh --check    # report code + data + pins
```
