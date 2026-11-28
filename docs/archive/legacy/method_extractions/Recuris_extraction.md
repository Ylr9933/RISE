# Recuris — Technical Extraction Report

Sources: repo `/mnt/20t/xubuqiang/Study/Recuris` (git `7d3745a` "split the leaderboard
badge in two, one per domain"), `README.md`, and the repo's own docs
(`docs/architecture.md`, `docs/skill-memory-format.md`, `docs/operations.md`).
**The paper PDF was not read for this report** — every claim below is from code or
in-repo docs, and the paper-only claims are marked as such.

## A. Identity verification

| Item | Value | Locator |
|---|---|---|
| Name | Recuris | `README.md` |
| Subtitle | "Recursive Experiential–Working Memory Evolution for Long-Horizon Agent Harnesses" | `README.md:11` |
| arXiv | `2608.24876` | `README.md:15` badge → `arxiv.org/abs/2608.24876` |
| Affiliations | NUS, Stanford, Oxford, Princeton | `README.md:26` |
| Package | `recuris` 0.1.0, "Evaluation and evolution code for Recuris: validation-gated Skill Memory for frozen agents" | `pyproject.toml:6-8` |
| License | Apache-2.0 | `LICENSE:1` |
| Local revision | `7d3745a` | `git log -1` |

**Completeness:** substantial. 29,171 LOC under `src/recuris/` (`driver.py` 11,058;
`settle.py` 3,274; `downstream.py` 1,814), three in-repo design docs, four shipped
Skill Memory packages (`skill_memories/{_base,skillflow,tau2_airline,tau2_retail,tb21_seed}`,
10–26 `em/**.md` cards each), frozen splits (`splits/tau2/*.json` + `split_manifest.json`,
`splits/tb21/*`), and a per-file sha256 lock (`integrity/anchors.json`,
`skill_memories/champions.lock.json`).

**Absent:** no `tests/` directory; no lockfile. ⇒ *end-to-end runnability was not
verified here* (nothing in this report was executed).

**Caveat, stated explicitly:** the shipped `skill_memories/tau2_retail/manifest.yaml` is a
**hand-evolved v3** package (its own comments cite "前任 2026-07-05 提案" and "Iter11"),
not necessarily a meta-agent product. So "the shipped champion" and "what the loop
produces" are two different artefacts and must not be conflated when we compare.

## B. The update operator

**What is updated:** the **Skill Memory package** `M = (E, W, ρ, C)` — files on disk.
`E` = experiential cards (`em/**/*.md`, one card per file); `W` = working memory (entry
schema + ledger, `wm:` in the manifest); `ρ` = invocation policy (`delivery:`);
`C` = checkers (`checkers:` + optional `plugin.py`). Sources: `docs/architecture.md`
table, `skillmemory.py:27-52` (`SkillMemory` dataclass), `skill_memories/tau2_retail/manifest.yaml`.

**Weight updates: NO.** README: "Training-free and model-agnostic. The downstream agent
stays frozen" (`README.md:53`). The kernel's own docstring separates the two: "The
ORDER of phases below is engine law … WHAT runs at each phase comes from the Skill Memory
package's bindings. Discipline surfaces … are executed HERE — strategies only propose."
(`runtime.py:1-9`).

**Representation / patch format:** one round produces `plan.json` plus a **disposable
candidate package**; the candidate is either adopted (changelog) or discarded, and the
ledger is appended either way (`driver.py:6-19`, `:10825-10836`). The loop is
`Phase E (code) → meta step (model) → Phase V (code) → Phase K (code) → Phase L (model)`.

**Write scope is closed by construction:** "You have scoped Edit only: create NOTHING
except plan.json and do not modify any package" (`driver.py:7513`), and `local:`
strategy imports are identifier-validated and confined to the package root
(`skillmemory.py:_load_local`, "module name is identifier-validated and the resolved path
must stay INSIDE the package root").

## C. Feedback channel — what the updater sees

**There are two consumers, and they need different channels.** This is the single most
important structural fact for the adapter:

| Consumer | Reads | RSIMem side |
|---|---|---|
| **downstream agent** (frozen) | cards delivered by `ρ`, verified task state | RETRIEVAL + EXPOSURE + USE |
| **meta-agent** (the updater) | failing tasks, sanitized trajectories, mechanism fingerprint, **and its own cross-round history** | ORGANIZATION + PERSISTENCE + the L axis |

The driver states its own cross-round memory verbatim:

> "Memory across rounds = files the driver injects every round (**latest change-to-outcome
> review + lessons + ledger tail + changelog + regression suspects + bounded same-task
> train evidence**), never the model's own context." — `driver.py:23-25`

and the meta-agent prompt orders it to be obeyed:

> "1. `{rel}/state.md` — cross-round memory: lessons, changelog, suspects. **OBEY the
> lessons.**" — `driver.py:7517`

`state_md()` builds that file from `read_lessons()` + changelog + `_regression_summary()` +
suspects + `_latest_round_review()` + the last 12 ledger lines (`driver.py:6452-6470`).

**⇒ RSI consequence (this is the L-axis evidence, in the method's own words):** the
updater's input contains its own update history, so Recuris is **L≥1** under RSIMem's
criterion (`RSI ⟺ 更新器输入里有它自己的更新历史`), *within the memory-system scope*
(self = the Skill Memory, not the base model). It is not an L0 method that we would be
misrepresenting.

**Rung:** the meta-agent needs failure detail + trajectories + its own history — i.e.
beyond F2. It does **not** need a counterfactual replay channel, so it is **not F5**.
(Carried over from the checklist's first read `docs/agent_coordination.md:524`; the
six-file list above is the precise form.)

## D. Acceptance / verification gate

`src/recuris/metaagent/gates.py` is 120 lines and is deliberately the whole discipline
layer — "Nothing here consults a model … A model proposes; arithmetic disposes."

| Gate | Mechanism | Locator |
|---|---|---|
| `held_out_paired_gate` | paired bootstrap **over items, not trials**; ACCEPT iff the interval excludes zero on the improving side **and** `n_dn ≤ reg_cap`. "This is the only admission gate." | `gates.py:31-75` |
| `leakage_check` | a card containing a test-set answer parameter is rejected outright | `gates.py:78-87` |
| `fingerprint_verify` | "False unless the prescribed carrier fired at least once" — the mechanism must actually have fired, so a score moved for an unrelated reason cannot be credited | `gates.py:89-97` |
| `Ledger` | the do-not-repeat record: `accepted` / `rejected[(key, reason)]` / `untreatable` | `gates.py:100-120` |

**This is a direct match to RSIMem's layer-2 contracts**: `held_out_paired_gate` ≈
`AcceptanceRule` (done), `gates.Ledger` ≈ `CampaignLedger` (done), and
`fingerprint_verify` is the **provenance/anchor requirement** — it is unsatisfiable
unless the run recorded which carrier fired, which is exactly what RSIMem's
`query_id` / `source_id` / `decision_id` anchors and the provenance edges provide.

**A second, independent precedent for the same discipline — and a clean evaluation-only
arm.** `metaagent/settle.py` (3,274 LOC) is "Fresh, fail-closed evaluation-only A/B for an
already frozen Meta-Agent candidate. The orchestrator intentionally does not expose any
editing or Meta-Agent tools. It evaluates **immutable package bytes** in **preregistered
task shards**, persists each completed shard independently, and only reports a gate after
**exact coverage and pairing checks** pass." (`settle.py:1-6`.) It contains **no**
lessons/changelog/ledger/suspect/review injection (grep-verified), so it is the formal
sibling of the `--rounds 0` route: a frozen package measured under pairing, with no
self-history anywhere in the loop.

## E. Cost / resource accounting

The driver reports **no** token, wall-clock, latency or money telemetry; the only
cost-aware text is a comment about a bootstrap grid (`driver.py:382`) and the paper-level
complexity remark is not republished in code. `tools/scorecard.py` deliberately prints
the **mechanism fingerprint before the score** ("Read the mechanism before you read the
score … it refuses to print a score without first printing what actually happened").

**⇒ `resource_telemetry` is not a Recuris requirement.** It is RSIMem's own instrument
obligation (the channel exists so that a *cost-aware* method can be handed it), and
Recuris' silence on cost is a fact about Recuris, not a gap for us to fill on its behalf.

## F. Integration surface

**The seam is a Protocol, not a package import.** `runtime.py:47-52` declares
`HarnessPort`:

```python
class HarnessPort(Protocol):
    """Environment plumbing the adapter implements (unchanged from v0.1)."""
    def incoming_kind(self, incoming: Any) -> str: ...
    def user_text(self, incoming: Any) -> str: ...
    def extract_receipts(self) -> list[ToolReceipt]: ...
    def genuine_user_texts(self) -> list[str]: ...
    def read_tool_results(self) -> dict: ...
    def ledger_llm(self, instruction: str) -> str: ...
```

and `skillmemory.py:1-6`: "A package = manifest.yaml (selects strategies by name) + em/
(md library) + strategies.py (optional, `local:` prefix, always human-reviewed).
Load-time validation: unknown names / missing SPI methods fail at startup, never
mid-run. **Switching tasks = switching the path.**"

`docs/architecture.md` (Adapters): "An adapter's job is to translate one benchmark's
message shapes into the kernel's, and nothing else. **No benchmark is modified.**"
Existing adapters: `adapters/tau2`, `adapters/tb21`, `adapters/skillflow`.

**⚠️ Architectural finding that changes the plan:** Recuris is **not a memory library that
RSIMem can host inside its own loop** the way AdaMem is. It is a **peer agent harness**
with its own runtime, its own benchmark adapters and its own splits. So:

- RSIMem cannot "host Recuris' memory" by implementing a `memory_systems/` policy;
- the RSIMem-side artefact is a **bridge in the `hermes_past_bridge` sense**: RSIMem supplies
  the task surface + grading, Recuris runs its own loop, and RSIMem reads Recuris'
  artefacts back (`results.json`, `fingerprint.jsonl`, ledger, changelog, package diff)
  as content-free evidence;
- the cheapest true integration is **via τ²-Bench**, which Recuris already adapts and which
  the W10 work already assembled (`.scratch/w10/tau2-bench`). PAST-Bench has no Recuris
  adapter, and writing one would be new benchmark code on Recuris' side.

## G. Bottom line

- **Is it RSI?** Yes, by its own documentation: the meta-agent is re-fed its own review,
  lessons, ledger tail, changelog and regression suspects (`driver.py:23-25`), and a
  deterministic arithmetic gate — not the model — decides what survives.
- **Can the L0 arm be built without patching Recuris?** **No.** See §H below: the
  evolution-count and EM/WM ablations are supported switches, but the L-axis ablation is
  not parameterised anywhere.
- **Is it a fit for the RSIMem instrument?** Yes, and unusually well: Recuris already
  separates "machine" from "memory" for exactly the reason RSIMem does, already bans the
  model from its own gate, and already refuses to print a score without a mechanism
  fingerprint. The measurable contrast is not "does memory help" but **"which parts of a
  method's own history does its updater need"** — our L axis, on a method that satisfies
  it natively.
- **Biggest risk:** it is a 29k-LOC harness with no tests, and the shipped champion package
  is hand-evolved, so a re-run may not reproduce the published table (which was produced
  on τ²-Bench / SkillFlow / TB2.1, not PAST-Bench).

## H. The L-axis ablation: switch or patch? (resolves the open question)

Three *different* ablations exist, and only two of them are ours to pick up for free:

| Ablation | Status | Evidence |
|---|---|---|
| **(1) EM/WM coupling** — cards only, no working memory / ledger / grounding / checkers / gates | ✅ **supported switch**: `recuris tau2-emonly --domain … --skill-memory … --save-to …` | `cli.py:10`, `adapters/tau2/emonly.py:1-12` — "The Recuris kernel is not imported here, on purpose" |
| **(2) evolution present/absent** — evaluate M0 with no evolution round | ✅ **supported switch**: `--rounds 0`. `start = round_done + 1` with `round_done = 0` gives `range(1, 1)` = no rounds executed | `driver.py:10827-10830`, `:10859` (`--rounds`, default 4); `--rounds < 0` is rejected at `:11022` |
| **(3) L-axis proper** — keep the loop running for N rounds, but withhold the method's **own update history** from the updater's input | ❌ **NOT parameterised ⇒ needs a narrow-only patch** | `state_md()` unconditionally concatenates `read_lessons()` + changelog + regression summary + suspects + latest review + ledger tail (`driver.py:6452-6470`); the prompt injects it and says "OBEY the lessons" (`:7517`); the six items are also hard-coded in a second template (`:6458-6466`). A grep of every `add_argument` in `driver.py` for `histor\|lesson\|ledger\|state\|memory\|suspect\|changelog` returns **nothing**. `settle.py` adds nothing (it is evaluation-only, see §D) |

**The six-item list is complete.** The one file that could have injected further
cross-round state, `metaagent/settle.py`, is evaluation-only and contains none of those
terms; the driver docstring's list (`:23-25`) and the two templates are the whole surface.

**Why (2) is not a substitute for (3):** with `--rounds 0` the operator never runs at all,
so "no history" and "no evolution" are the same arm — it cannot separate *the product
getting better* (L0) from *the operator getting better because it saw its own history*
(L≥1). That separation is the entire experiment.

**The patch to propose (narrow-only, identity-by-default), mirroring the retrieval/exposure
hook already landed:**

1. `state_md()` gains a policy parameter with `IDENTITY` default ⇒ byte-identical
   `state.md` for every existing run; the ablation arms are the *narrowed* ones.
2. The allowed narrowing is the six named items as **independent toggles** (review,
   lessons, ledger tail, changelog, suspects, same-task history) ⇒ a leave-one-out matrix,
   never an additive one (`selection_policy` precedent: a policy may only narrow).
3. The second template (`:6458-6466`) must be narrowed by the same object, or the two
   paths disagree and the ablation is silently partial — this is the `hermes_integration`
   "five sites, one rule" lesson repeating in a different repo.
4. Acceptance for the patch: with the identity policy, `state.md` and the meta-agent prompt
   are **byte-identical**; with a narrowed policy, the omitted section is absent and the
   fingerprint still verifies.

**Honest dependency:** (3) is a change *inside Recuris*, i.e. inside a third-party repo we
do not own. It must be carried as a disclosed patch (as `RSIMEM_MODIFICATIONS.md` does for
PAST-Bench), not as a silent edit, and the τ²-Bench-side work (W10) is its prerequisite.

## Confidence

- **Certain:** identity/licence/revision; the update target is the Skill Memory package and
  no weights are trained (README + kernel docstring, no optimizer/gradient code);
  the updater is re-fed its own history, stated in the driver's own docstring and
  implemented in `state_md()`; the gate is code-only and `fingerprint_verify` requires the
  mechanism to have fired; `HarnessPort` is the adapter seam; `--rounds 0` is a supported
  no-evolution arm; **no flag gates the six history injections** (grep-verified).
- **Shaky:** end-to-end runnability (not executed; no tests); whether the shipped
  hand-evolved champion matches what the loop produces; the paper's own numbers and its
  τ²-Bench/PAST-Bench comparability (paper not read for this report).
- **Checked and closed:** `settle.py` was read (it is the file that could have hidden a
  seventh cross-round input) — it is evaluation-only, so §H's six-item list is complete.
