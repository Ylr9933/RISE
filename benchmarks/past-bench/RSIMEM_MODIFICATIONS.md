# RSIMem Modifications

This copy originates from <https://github.com/Gen-Verse/PAST-Bench> and retains the upstream Apache-2.0 `LICENSE` and `NOTICE` files.

RSIMem vendors the benchmark to make experiment runtime changes reproducible. Local modifications must remain scoped to integration, telemetry, and lifecycle accounting unless a protocol change is explicitly documented. Task definitions, answer keys, grading criteria, and persistence-control semantics are not modified for the initial study.

## Local Changes

- Added request-level model usage evidence for runtime adapters and traces.
- Connected Hermes canonical provider usage to the benchmark telemetry contract.
- **Scoped the native semantic-memory policy to persistence-enabled variants**
  (`src/past_bench/cli.py`, the episode variant loop just before
  `for variant_label, persistence_enabled in variants:`).

  *Why*: `build_hermes_extra_body` correctly refuses to attach a semantic-memory
  policy when `persistence_enabled` is false
  (`runner/self_evolve.py`: "Hermes-native AdaMem policy requires native semantic
  memory"). Both variants of a paired run share one `sequence` object, so the
  `without_persistence` variant of `--compare-no-persistence` aborted before it
  could run. That aborted run produces no `sequence_comparison.json`, which makes
  `past-bench v2-report` exit and leaves every `FamilyEvolveScore` undefined.

  *Scope*: the change does **not** weaken the validation — it only decides which
  variants carry the policy, clearing the field for variants with no semantic
  store. Task definitions, answer keys, grading criteria and the
  persistence-control semantics themselves are untouched.
  Regression tests: `tests/hosts/test_paired_protocol_policy_scoping.py`.
