# Experiment Protocols

This directory owns active paper-specific protocols and generic execution
infrastructure. The executable surface is:

- `experiments/base_memory/` for frozen baselines;
- `experiments/adamem/` for B0/B2 AdaMem and HermesNative + AdaMem contracts;
- `experiments/replicate_batch.py` and `replicate_batch_audit.py` for isolated
  three-replicate execution and audit.

`src/rsimem/` never imports these protocols. Legacy sensitivity, oracle,
adaptive, extraction optimizer, and native attribution routes were retired in
Stage 5 and are preserved only as read-only historical artifacts.
