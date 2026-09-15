# HermesNative + AdaMem Formal Admission

Status: `preflight, materialization, and Luna-only smoke accepted; provider full run not started`
Date: `2026-09-15`

## Accepted Preconditions

- Native Hermes semantic extraction hook preflight: accepted.
- Independent formal manifest: accepted, 26 frozen families, B0/B2 only,
  three replicates per condition, target `semantic x extraction`.
- Provider-free materialization: accepted, 156 isolated run identities.
- Formal aggregate implementation is ready at
  `experiments/adamem/hermes_native_formal_aggregate.py`; it uses one macro
  value per replicate across the frozen 26-family set for uncertainty.
- Provider preflight: accepted for both base model and meta-agent model using
  the same `gpt-5.6-luna` route at the configured endpoint; responses had
  HTTP 200, content, and usage.
- Stage 5 active-surface cleanup: accepted by the active test suite and
  reachability audit.
- Luna-only representative smoke: accepted for SM01, EP01, PC01, and PG01,
  with each B0/B2 pair matched and auditable.

Artifacts:

- `outputs/hermes_native_adamem_formal_20260915/formal_manifest.json`
- `outputs/hermes_native_adamem_formal_20260915/materialization/formal_materialization.json`
- `outputs/hermes_native_adamem_formal_20260915/provider_preflight.json`

## Smoke Boundary

The earlier Terra/Luna smoke is retained as historical code-path evidence. A
subsequent Luna SM01 B0/B2 pair completed the same-provider admission set.
The aggregate admission artifact is
`outputs/hermes_native_adamem_formal_20260915/luna_smoke_admission.json`.
It contributes no score, mean, standard deviation, or main-table row.

An earlier same-provider Luna SM01 attempt timed out before B2 completion;
that incomplete artifact remains excluded. The subsequent B2 retry completed
all three replicate suffixes and produced 21 native binding receipts.

The current cheap-route probe is recorded at
`outputs/hermes_native_adamem_formal_20260915/provider_route_probe_20260915.json`.
It returned HTTP 503 for the cheap key; the stable and expensive keys returned
HTTP 200 with complete usage. Those alternate keys are not substituted for the
checklist's cheap-route formal run.

## Decision

The repository is ready for a human decision on a formal provider run, but the
formal run has not been launched. The full 26-family provider run must remain
separate from all smoke and failed-attempt roots. No formal aggregate is
produced from these smoke artifacts.
