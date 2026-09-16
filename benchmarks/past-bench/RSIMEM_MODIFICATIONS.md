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

## 2026-09-16 — generalize the no-reasoning gateway override

**File:** `agents/hermes-agent/run_agent.py` (`_build_api_kwargs`)
**Test:** `tests/test_hermes_luna_reasoning.py`

This gateway defaults tool-bearing `/v1/chat/completions` requests to reasoning,
and rejects that combination unless a top-level `reasoning_effort` is explicit.
The existing override preserved the configured no-reasoning mode, but keyed on
one model name:

```python
and self.model.lower() == "gpt-5.6-luna"
```

The behaviour is a property of the route, not of that model, so every other
model served by it silently lost the override.  The campaign is moving to
`gpt-5.6-terra`, which would have hit exactly that rejection.  The condition now
tests membership in a named set, `_NO_REASONING_GATEWAY_MODELS`, containing both
models; behaviour for `gpt-5.6-luna` is unchanged, and the "other models do not
receive the override" test still holds for a model outside the set.

This is a disclosed benchmark modification.  It changes what the agent sends on
the wire, so it invalidates the frozen `hermesAgent.gitTreeDigest` recorded in
`docs/archive/baseline_manifest_20260901.json`.
