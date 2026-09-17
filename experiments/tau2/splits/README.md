# Frozen task selections borrowed from Recuris

These files are **copied byte for byte** from the Recuris repository
(`Study/Recuris/splits/tau2/`) so that a run here can use the same task selection as their
campaign and be compared with it.  The checksums below match the ones their
`split_manifest.json` pins, which is how the copy is known to be the same selection rather
than a similar one:

| file | sha256 | train | dev | test | k |
| --- | --- | --- | --- | --- | --- |
| `airline_from0_v3.json` | `116344a1…cdde3` | 11 | 10 | 0 | 6 |
| `retail_from0_v1.json` | `00921c14…33b5` | 16 | 12 | 0 | 3 |
| `retail_from0_v1_k4.json` | `f39bd22d…b7dd` | 16 | 12 | 0 | 4 |

## What their selection is, in their words

```
Train = tasks with vanilla llm_agent baseline pass<=1/8 (k=8) AND champion pass>=3/4,
        i.e. hardest-for-bare tasks with proven memory-fixability.
Dev   = anchors with vanilla 8/8 (regression sentinels) + improvable tasks with
        vanilla 1-2/8 and champion>=3/4.
Wall-suspect tasks (both vanilla<=2/8 and champion<=1/4) are excluded from train and dev.
```

Their champion is **their** method, so a task on this list is one *their* memory system
provably fixed -- not necessarily one ours can.  That is why a run using this selection still
measures its own baseline and its own candidate before drawing conclusions.

## How it maps onto our two phases

| their key | our role | what happens |
| --- | --- | --- |
| `train` | `BenchmarkSplit.TRAIN` | the method learns here |
| `dev` | `BenchmarkSplit.FINAL` | the frozen artifact is measured here |
| `test` (empty) | — | they ship none; we do not invent one |

Their `dev` contains two anchors that a bare agent passes every time (airline: tasks 0 and 9).
They are kept: an anchor is a regression sentinel, and a memory system that breaks one has
made the situation worse, which a mean over improvable tasks alone would hide.

## What this selection is *not*

**It is not tau2's official split.**  Ten of the airline twenty-one are in tau2's official
`train` and eleven are in its official `test`, because the tasks were chosen by measured
improvability rather than by the partition.  A run on this selection must say so; it cannot
also claim to use tau2's held-out set.
