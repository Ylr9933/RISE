# Experiment Protocols

This directory owns active paper-specific protocols and generic execution
infrastructure. The executable surface is:

- `experiments/base_memory/` for frozen baselines;
- `experiments/adamem/` for B0/B2 AdaMem and HermesNative + AdaMem contracts;
- `experiments/replicate_batch.py` and `replicate_batch_audit.py` for isolated
  three-replicate execution and audit.

`src/rsimem/` never imports these protocols. Legacy sensitivity, oracle,
adaptive, extraction optimizer, and native attribution routes were retired in
Stage 5 and **deleted** (`beb2f6c`, 2026-09-15: 50 files, 15,526 lines, together
with their 59 test files). They are not kept on disk and no read-only archive of
them survives in this tree; `git show beb2f6c^:experiments/legacy/...` is the only
way to read one. Recorded here because this paragraph used to promise an archive
that the same commit removed.
