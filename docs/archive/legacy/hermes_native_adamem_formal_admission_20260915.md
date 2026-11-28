# HermesNative + AdaMem Formal Admission

Status: `preflight, materialization, and Luna-only smoke accepted; two cheap-route provider attempts rejected fail-closed`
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

Frozen preparation artifacts:

- `outputs/hermes_native_adamem_formal_20260915/formal_manifest.json`
- `outputs/hermes_native_adamem_formal_20260915/materialization/formal_materialization.json`
- `outputs/hermes_native_adamem_formal_20260915/provider_preflight.json`

The original preparation manifest used an uncommitted working-tree label and
is retained only as a historical admission artifact. The first reproducibly
frozen formal manifest is:

- `outputs/hermes_native_adamem_formal_20260915_frozen_beb2f6c/formal_manifest.json`

It binds the 26-family B0/B2 protocol to commit
`beb2f6c660a4e4ace5beb45c458f90f95772aceb` and a clean working tree. Its
provider-free materialization accepted all 156 run identities.

## Smoke Boundary

The earlier Terra/Luna smoke is retained as historical code-path evidence. A
subsequent Luna SM01 B0/B2 pair completed the same-provider admission set.
The aggregate admission artifact is
`outputs/hermes_native_adamem_formal_20260915/luna_smoke_admission.json`.
It contributes no score, mean, standard deviation, or main-table row.

An earlier same-provider Luna SM01 attempt timed out before B2 completion;
that incomplete artifact remains excluded. The subsequent B2 retry completed
all three replicate suffixes and produced 21 native binding receipts.

The earlier cheap-route probe is recorded at
`outputs/hermes_native_adamem_formal_20260915/provider_route_probe_20260915.json`.
It returned HTTP 503 for the cheap key; the stable and expensive keys returned
HTTP 200 with complete usage. Those alternate keys are not substituted for the
checklist's cheap-route formal run.

Two subsequent full B0 attempts for `EP01_prior_case_recall`, each under the
frozen manifest and an isolated output root, were rejected. The first and
second attempt roots are respectively:

- `outputs/hermes_native_adamem_formal_20260915_frozen_beb2f6c/provider_runs/`
- `outputs/hermes_native_adamem_formal_20260915_frozen_beb2f6c/provider_runs_retry1/`

Both stop at `HermesNative_static`, before B2 or any following family. Their
`batch_result.json` files report `accepted=false` and `infrastructure_failure`.
The raw episode usage includes incomplete model usage after repeated HTTP 502/
503 responses from `https://kuaipao.ai/v1` for `gpt-5.6-luna`; these attempts
are excluded from every formal audit and aggregate. Small standalone requests
intermittently returned HTTP 200, but did not establish capacity for the real
tool-using PAST-Bench workload.

After explicit authorization to try the relative-stable route, its separate
key also failed a five-request preflight: three calls terminated by connection
reset or a 60-second no-response timeout, followed by two HTTP 200 responses
with complete usage. This does not meet the Stage 6 provider-capacity gate, so
no stable-route formal output root or full-suite attempt was created. The
most-expensive route was not used.

The separately authorized backup route at `https://coding.tu-zi.com/v1` was
then probed five times with the same model and request shape. All five returned
HTTP 503 with incomplete usage, so it is also ineligible and produced no
formal-run artifact.

Increasing the stable-route client timeout from 60 to 180 seconds improved its
subsequent five-request probe to four HTTP 200 responses with complete usage
(17.19 to 53.26 seconds). The remaining request still received a provider-side
HTTP 504 after 60.55 seconds with incomplete usage, demonstrating that the
failure is an upstream gateway limit rather than a local client timeout. This
is partial recovery, not full-suite admission; no new batch was launched.

A subsequent isolated stable-route smoke tested whether retry could absorb
this transient behavior under the real EP01 workload. Commit
`f2510bb361aebc6932e5bc5be93064a961b385ae` makes the Hermes transient retry
limit configurable (default 3, bounded 1-8). The smoke used six attempts and
a 180-second stream read timeout under its own frozen manifest/output root:
`outputs/hermes_native_adamem_stable_retry_smoke_20260915_f2510bb/`.

Its first B0 replicate nevertheless exhausted all six retries and wrote a
request-dump artifact with incomplete usage. Since this makes the batch
ineligible by construction, execution was stopped before B2 to avoid
additional provider cost. The partial root is retained as failed provenance;
it is not an accepted smoke and cannot be aggregated.

## Decision

The repository code and provider-free protocol are ready, but the cheap route
is not currently admitted for a formal provider run. The formal launcher now
records a terminal `failed` progress state with the failed family, condition,
exception type, and output root, so a rejected attempt cannot be mistaken for
an in-progress run. The next provider attempt must use a new output root and a
manifest re-frozen for the then-current committed revision; it must remain
separate from smoke and failed-attempt roots. No formal aggregate is produced
from smoke or rejected artifacts.
