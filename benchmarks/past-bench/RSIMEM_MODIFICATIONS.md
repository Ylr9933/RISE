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

## 2026-09-16 — default reasoning effort set to `low`

**Files:** `src/past_bench/models/self_evolve.py`, `src/past_bench/runner/self_evolve.py`
(`reasoning_effort` default `""` -> `"low"`)

Empty meant "unset", which `runtime/adapters/hermes.py:799` turns into `None` and
the agent resolves to its default of **medium** (`run_agent.py:601`).  Measured
consequence: one model call took **913.2s** for **73** visible output tokens,
with the stale-stream watchdog never firing (so data kept flowing) and no
retries -- i.e. the time went into hidden reasoning, not into a stall.

`medium` therefore pushed every episode into the per-task 300s wall budget
(`models/task.py:58`), truncating the agent mid-work.  Setting `low` uniformly:

  * is a client-side model setting, **not** `--task-timeout-override`, which the
    benchmark documents as DEBUG ONLY with "runs MUST use the task default"
    (`cli.py:3612`).  So this is not a deviation from the task's wall budget;
  * applies to every arm and row identically, so the comparison is unaffected;
  * should collapse the long call to seconds, after which the 300s budget stops
    binding.

Falsifiable prediction, to be confirmed by re-running one family: that call falls
from ~900s to ~seconds and the family no longer hits 300s.  If it does not, the
hidden-reasoning explanation is wrong and the upstream-latency hypothesis
returns.

Only the default changed; an explicit `reasoning_effort` in a sequence still wins.

## 2026-09-18 — token accounting is over the calls that could report usage

**Files:** `src/past_bench/runtime/adapters/hermes.py` (`_token_accounting_calls`,
`usage` construction), `src/past_bench/runner/agent_orchestrator.py`
(`_token_accounting_calls`, `TraceEnd` construction)
**Tests:** `tests/test_model_call_usage.py` (six cases, including that both adapters share
the rule)

**What was wrong.** `usage_complete` / `model_usage_complete` required usage from *every*
physical call:

```python
model_usage_complete = bool(model_calls) and all(record.usage_available for record in model_calls)
```

A failed attempt has no response (`run_agent.py:1274`), so `usage_available` is `False` for
it — by construction, not by accident. One retry therefore marked the whole episode
unaccounted, and `require_complete_phase` gates a whole *phase*, so a single provider
hiccup discarded a family that had run to completion. Measured on two independent probe
runs of one family (8 episodes): **3 of 3 retried episodes incomplete against 0 of 5
unretried**. Since the replicate batch allows one retry
(`run_replicate_batch(..., attempt_index in {0, 1})`), the 234-run sweep could not
complete. The defect was masked until 2026-09-18 because the phase gate itself was
unreachable (see the note in `docs/agent_coordination.md` R26).

**What changed.** Token totals are now computed over the calls that actually consumed
tokens, i.e. the successful ones. This loses nothing: a failed attempt reports zero tokens
because it produced none — verified across every trace in the probe runs (`status=error`
records all carry `in=0 out=0`; every `status=success` record carries usage). Two
properties are enforced rather than assumed:

* an attempt that failed **and** reported usage is refused, not dropped — that would mean
  the provider billed past the failure, and dropping it would publish a total omitting a
  real charge;
* a successful call without usage still makes the episode unaccounted, which is the
  original rule and is unchanged.

Retries remain visible as `model_request_count` and `model_retry_count`, and keep counting
*physical* attempts. That is deliberate: "how many requests did this take" is a real cost
question, and it is not the same question as "is the token total complete". The two were
previously answered by one expression, which is what made a retry look like an accounting
failure.

**Scope.** This changes only how the usage evidence is aggregated. No task definition,
answer key, grading criterion, reward, or persistence-control semantic is touched, and no
score changes. It does **not** relax the "incomplete usage must not enter the main table"
rule (R2/R7): the rule is preserved and now applies to the calls that can actually report.

**Disclosure consequence.** Family and benchmark token totals change for any episode that
retried: previously such an episode was reported usage-incomplete with the retry excluded
from nothing, and now it reports a complete total over its successful calls. Rows produced
before this date must not be aggregated together with rows produced after it.

## 2026-09-18 — the static AdaMem policy is scoped to persistence-enabled variants too

**File:** `src/past_bench/cli.py` (`cmd_evolve`; the save at the shared cold pre-pass, the
clear inside it, and the per-variant scope before the paired variant loop)
**Tests:** `tests/hosts/test_paired_protocol_policy_scoping.py` (three cases added)

**What was wrong.** A semantic-memory policy is meaningless in the
`without_persistence` variant, and both builders correctly refuse it there — the native one
via `build_hermes_extra_body` ("Hermes-native AdaMem policy requires native semantic
memory") and the static one via the same function ("AdaMem policy requires enabled static
semantic writeback"). Both variants share one `sequence` object, so the paired control
aborts unless the policy is scoped per variant.

That scoping was added for the **native** policy only
(`rsimem_hermes_adamem_policy_source_path`). The **static** policy
(`rsimem_adamem_policy_source_path`) was left unscoped, so a run on the static path — which
is what the AdaMem B2 condition uses — died in the suffix's `without_persistence` variant
**after** the prefix had run and the update had already been paid for. Observed on
2026-09-18: one family, `EP01_prior_case_recall`, prefix complete and the policy update
activated, then `ValueError: AdaMem policy requires enabled static semantic writeback`.

**What changed.** The static policy is now saved, cleared for the shared cold pre-pass, and
scoped per variant exactly as the native one is. A comment records that a future policy
needs all three touch points, and the source guard test asserts all three so a two-thirds
fix fails in the suite rather than after a paid run.

**Scope.** This decides which variants carry a policy; it does not weaken either
validation, and it does not touch task definitions, answer keys, grading criteria,
rewards, or the persistence-control semantics. The natively scoped behaviour is unchanged.
