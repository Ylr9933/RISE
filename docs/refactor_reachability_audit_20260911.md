# Refactor Reachability Audit

Status: `Stage 5 active-surface audit accepted`
Date: `2026-09-15`

## Active Surface

The executable experiment surface is limited to `experiments.base_memory`,
`experiments.adamem`, and the generic `experiments.replicate_batch` /
`experiments.replicate_batch_audit` infrastructure. AdaMem has exactly B0
(`Mem0Static`) and B2 (`Mem0 + AdaMem full trajectory`) conditions.

`pyproject.toml` no longer packages `experiments.legacy.*` or exposes their
console scripts. The deleted `experiments/legacy/` tree contained sensitivity,
oracle shortcut, adaptive, extraction optimizer, and native attribution/
repair/scheduler protocols. `tests/legacy/` and tests with direct legacy
imports were removed; active fixture imports are local to their owner tests.

## Verification

- Static import search finds no `experiments.legacy`, B1 condition, or old
  `adamem_batch_launcher`/`adamem_batch_audit` production import.
- PAST-Bench no longer registers sensitivity state/home aliases, full-HOME
  oracle seeds, adaptive manifest modes, or extraction validation CLI options.
  The remaining legacy config fields are explicit fail-closed guards and are
  not forwarded to the runner.
- The active manifest API accepts only `native`, `native+ledger`, and
  `native+adapter+ledger`; adaptive method/profile resolvers were removed.
- `874` active tests pass after the deletion and migration.
- `python -m compileall -q src experiments benchmarks/past-bench/src` and
  `git diff --check` pass.
- Provider-free HermesNative materialization passed for 26 families, two
  conditions, three replicates, and 156 isolated run identities at
  `outputs/hermes_native_adamem_formal_20260915/materialization/formal_materialization.json`.

Historical artifacts remain read-only under `outputs/` and dated documents.
Deprecated component-policy symbols may remain in focused fail-closed tests or
historical evidence schemas; they are not active experiment or CLI routes.
