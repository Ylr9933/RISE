# The Recuris adapter: which direction RSIMem can actually implement

Scope: the RSIMem-side contract for **Recuris** (`/mnt/20t/xubuqiang/Study/Recuris`,
git `7d3745a`). The method itself is characterised in
`docs/method_extractions/Recuris_extraction.md`; this file is the adapter plan, and it
exists because round 11 established that Recuris is a **peer harness**, not a memory
library RSIMem can host the way it hosts AdaMem.

## 1. The two directions are not equally available

| Direction | What it needs | Status |
|---|---|---|
| **RSIMem → Recuris** (feed tasks so Recuris can run) | a Recuris-side benchmark adapter. Recuris ships adapters for `tau2`, `tb21`, `skillflow` only (`src/recuris/adapters/`), and `docs/architecture.md` is explicit that an adapter "translates one benchmark's message shapes into the kernel's, and nothing else. **No benchmark is modified.**" | ❌ **third-party work**, and PAST-Bench has no Recuris adapter |
| **Recuris → RSIMem** (read a Recuris run back as evidence) | file readers on our side only | ✅ **implementable alone**, and the subject of this plan |

So the honest first deliverable is the reader. The prerequisite for the other
direction is τ²-Bench, which Recuris already adapts and which W10 already assembled
(`.scratch/w10/tau2-bench`).

## 2. What Recuris writes (verified shapes)

| Artifact | Shape | Locator |
|---|---|---|
| `results.json` (or a run dir; the dir case picks the newest `*.json`) | root `{"simulations": [...]}`; each simulation carries `task_id`, `trial`, `seed`, `reward_info.reward`, `termination_reason`, `messages`, `extra_body`, `reasoning_effort` | `tools/scorecard.py:115-125`, `:144-150`; `tools/avgk.py:47-59` |
| `fingerprint.jsonl` | the per-run mechanism fingerprint, passed to the scorecard as `--fingerprint fp.jsonl` | `tools/scorecard.py:1-12` |
| the meta-agent's per-round inputs | `state.md`, `evidence.md`, `evidence/task_<id>.md`, `history_index.md`, `regression_evidence.md` | `metaagent/driver.py:7505-7525`, `:6452-6470` |
| a frozen-candidate settlement | immutable package bytes in preregistered shards, with exact coverage and pairing checks | `metaagent/settle.py:1-6` |

## 3. Status: the reader is implemented

`src/rsimem/memory_systems/recuris/reader.py` (29 tests in
`tests/core/test_recuris_reader.py`) reads a run and refuses exactly what Recuris'
own scorer refuses:

| Refusal | Mirrors |
|---|---|
| missing / duplicate / out-of-range trial | `tools/avgk.py:682-716` |
| no numeric or non-finite reward | `tools/avgk.py:694-703` |
| task set differs from the declared set (missing/extra named) | `tools/avgk.py:720-726` |
| `info.num_trials` disagrees with the required trial count | `tools/avgk.py:627-630` |
| no simulations at all | the "at least one graded episode" rule |
| attribution requested for a carrier that never fired | `metaagent/gates.py:89-97` |

`read_fingerprint` aggregates a fingerprint jsonl the same way
`fingerprint.aggregate` does (counters summed across lines, plus the line count), and
`terminal_outcome_payload()` emits the **existing** `terminal_outcome` channel shape
(`graded_episode_count` / `passed_count` / `failed_count` / `outcomes`, one
`{task_id, passed}` per episode, matching `build_outcome_only_feedback`), so a Recuris
run becomes consumable by the channel vocabulary we already have instead of a new one.

Two limits worth stating: **without `expected_task_ids` a wholly missing task cannot be
detected** (the observed tasks are all there is to compare against, which is why `avgk`
reconciles against a manifest), and the payload is content-free by construction, so the
trajectory is deliberately *not* carried here -- that is the `trajectory` channel's job.

## 4. Status: the campaign-ledger bridge is implemented

`src/rsimem/memory_systems/recuris/ledger_bridge.py` (24 tests in
`tests/core/test_recuris_ledger_bridge.py`) expresses each gated Recuris round as
`CampaignLedger` `UpdateAttempt` records, so a Recuris campaign and our own land in one
cross-round record.

| Recuris | RSIMem | Why |
|---|---|---|
| `versions_dir / f"M{rnd}"` | `candidate_policy_version = "M{rnd}"` | Recuris' own package identity; the parent is `M{rnd-1}` |
| `ledger_events/<sha256(event_id)>.json` (authoritative) and `ledger.jsonl` (derived) | `read_ledger_events` / `read_ledger_jsonl` | Recuris rebuilds the JSONL from the per-event files and "refuses unsafe resume" without them, so the authoritative form is the default reader |
| `plan_summary[].component/cluster/fixes` | `attempt_key = (component, action, target)` | Recuris bans by `(cluster_id, carrier, primitive)`; same shape, one attempt per cluster |
| gate verdict numbers | `decision_evidence` | the quantities the gate decided on |
| `ceilings` (a sibling of `verdict`) | `ceilings.<name>` in the evidence | still a gate quantity, namespaced rather than dropped |
| the round's paired net | `resolve(... observed_delta)` | Recuris already measured it; discarding it would throw away the campaign's own measurement |
| no cost reported | `ResourceSample()` (all `None`) | "not measured" is not "free" |

Two distinctions the tests pin. **Ceilings alone do not make a decision calibratable**:
`verdict_evidence()` (the gate's own numbers) is what must be non-empty, and a round
without it is refused, while `ceilings` still travel in the recorded evidence. And **a
round with quantities but no net stays unresolved** rather than being resolved to zero,
because a missing measurement is not a measured no-effect.

Its refusals also mirror Recuris' own: a filename that disagrees with the sha256 of the
event id, a duplicate event, an event id (`round:<rnd>:<outcome>`) that disagrees with
the record's content, an outcome outside `accepted`/`rejected`/`converged`, a plan
summary whose `fixes` are not strings (Recuris writes action names there; coercing a
plan-shaped dict would mint a plausible-looking ban key), and a verdict carrying the
private dev matrices Recuris deliberately strips before writing.

## 5. Status: the organization component is implemented

`src/rsimem/memory_systems/recuris/organization.py` (17 tests in
`tests/core/test_recuris_organization.py`) turns a round's `plan.json` into ORGANIZATION
evidence, so a Recuris campaign's card writing is audited by the same thin-layer contract
as our own organization path.

Its `M = (E, W, rho, C)` separates cleanly onto our components: **`E` is ORGANIZATION**
(cards distilled from prior failures), `rho` is retrieval/exposure, `C` is use.  A
capability is declared beside the other concrete backends —
`ComponentCapability("recuris-skill-memory-v1", "recuris", ORGANIZATION, SEMANTIC,
(OBSERVE, CONSOLIDATE), policy_hook=False, evidence_hook=True,
"recuris_organization_policy_hook_unavailable")` — because Recuris' meta-agent authors the
plan: RSIMem narrows what a method *sees*, never what it is allowed to *do*.

| plan.json | evidence |
|---|---|
| `clusters[].evidence_tasks` | `source_ids` |
| `clusters[].fixes[].card_id` | `candidate_artifact_ids` |
| `cluster_id` / actions / counts | `output_value` (ours, so the contract digest stays meaningful) |

**Content is the part a blacklist cannot do.** A fix carries `sketch` ("what the card will
teach, 2-4 sentences") and a cluster carries `symptom` — both prose, both innocuously
named, so no key-based guard would flag them. This module therefore **whitelists** the
five fields it reads (`action`, `card_id`, `em_type`, `trigger_event`, `trigger_tool`) and
drops everything else by construction; a test proves the sketch and symptom cannot appear
in the events or in the observation digests.

One observation per **cited evidence task**, not per cluster: the thin contract wants a
`task_id`, and the honest value is a task Recuris actually cited rather than a cluster
dressed up as one. The actions accepted are Recuris' own `ACTIONS_BY_COMPONENT["E"]`, and
its `plan_schema.ledger_key(component, action, target)` is literally the triple RSIMem
bans repeats by — the two vocabularies already agree.

## 6. The two fail-closed rules Recuris' own code teaches us

1. **Refuse an incomplete matrix; never average what happens to be there.**
   `tools/avgk.py:43` defines `ResultValidationError`, "Raised when a result file is
   not a complete, scoreable trial matrix". A reader that averaged a partial matrix
   would publish a number under an average's name — exactly the failure our own
   `resource_telemetry` refuses in `total()` (partial ⇒ `None` plus `coverage()`).
   The rule transfers verbatim: **a Recuris run with missing trials is starved, not
   partially scored.**
2. **Carry the fingerprint, and refuse to attribute without it.**
   `metaagent/gates.py:89-97` `fingerprint_verify` is False unless the prescribed
   carrier fired at least once, "so a change which merely captured the output format
   cannot claim the improvement it did not cause". A run whose fingerprint is absent
   therefore cannot be credited to a mechanism — the reader must surface the
   fingerprint as evidence rather than let the score speak alone (which is also why
   `tools/scorecard.py` "refuses to print a score without first printing what
   actually happened").

## 7. Mapping onto RSIMem's components and channels

| Recuris | RSIMem side |
|---|---|
| `E` (experiential cards) | ORGANIZATION, and the write-time provenance edges (failure → card) |
| `ρ` (delivery) | RETRIEVAL + EXPOSURE — the two thin components the hook work made writable |
| `C` (checkers) | USE |
| the package files | PERSISTENCE (still read-only on the native route) |
| `held_out_paired_gate` | `AcceptanceRule` (done) |
| `gates.Ledger` | `CampaignLedger` (done) |
| `fingerprint_verify` | the attribution anchors + provenance edges (produced since round 10) |
| `results.json` simulations | `terminal_outcome` + `trajectory` per episode |
| `state.md` and its five companions | **the L-axis input surface** — what the L0/L1 contrast must withhold |

## 8. Do not conflate two different ablations (carried from round 11)

`--rounds 0` (evaluate M0, no evolution) and `recuris tau2-emonly` (cards without the
machinery) are **supported switches**, but neither is the L-axis ablation: the first
merges "no evolution" with "no self-history" and the second changes which components of
`M` exist. Withholding the method's own update history while the loop runs is **not
parameterised** (`state_md()`, `metaagent/driver.py:6452-6470`; no `add_argument` gates
any of the six items), so it needs a disclosed narrow-only patch whose identity setting
is byte-identical. That patch is third-party code and follows `RSIMEM_MODIFICATIONS.md`
practice.

## 9. Blockers, stated plainly

- Nothing here was executed; these are read shapes, and Recuris has **no test suite**.
- The shipped `skill_memories/tau2_retail` champion is hand-evolved, so re-running the
  loop need not reproduce it — the shipped package and the loop's product are different
  artefacts.
- Feeding Recuris our own benchmark needs a Recuris-side adapter (third-party), so the
  τ²-Bench route is the only near-term way to put Recuris and our instrument in the same
  run.
