# Running RRSI to produce the traces RISE analyses

RRSI is the **subject system**: the harness-evolution method whose gains RISE
decomposes. RISE never imports it (`docs/rise_architecture.md`, rule R2) -- it
reads RRSI's output artifacts only. Because the coupling is files-and-nothing-
else, RRSI is kept **outside this repository** and this directory holds just
what is needed to reproduce our runs:

```
tools/rrsi/
├── patches/
│   ├── 0001-rise-provider-and-extract-json.patch      # transport + correctness fix
│   ├── 0002-rise-harbor-registry-and-policy-provider.patch
│   ├── 0003-rise-per-task-filter.patch
│   └── 0004-rise-explicit-task-filter.patch
├── make_tb21_registry.py                              # regenerates the pin
├── run.sh                                             # the working invocation
├── tb21_registry.json                                 # Terminal-Bench 2.1, pinned
├── test_extract_json.py                               # regression test for patch 0001
└── SETUP.md
```

## Why patches instead of a vendored copy

Upstream cannot run in our environment, and one of our changes is a genuine
upstream bug fix. Without those changes recorded somewhere, any trace we
produce is unreproducible by anyone else -- including us, later. Storing the
patches (a few KB) keeps that provenance without carrying a second copy of the
tree. Each patch is verified to apply **cleanly** to the pinned commit and to
reproduce our file byte-for-byte:

| Patch | File | Upstream SHA-256 | Patched SHA-256 |
| --- | --- | --- | --- |
| 0001 | `rrsi/llm.py` | `44099451d4fc21c123f2d0b89604d4948ff8d2a12f72b8509c7da23779eae910` | `2ec31e1a29801b654adc07edb91bb160346717b83245d7377ecc5cc12b21f61d` |
| 0002 | `domains/coding/scripts/run_eval.sh` | `841b3a6d0039a65c9caef80193b457a8ce59fa75cd4a507202ad1e22ed3a633e` | `6e56d42104a3a64a0a5961e0be96e76d9a0a0983bad68a1e8783546e530120c3` |
| 0003 | `domains/coding/adapter.py` | see patch (`45de6db` blob) | `609cb2002834b6d61616de236664ddb1863de00e8ebbbebbc3aaa155432a5080` |
| 0004 | `domains/coding/adapter.py` | see patch (`17024c2` blob) | `4ceba7f6d6078af76adc7abad0162ed7e7ce9ec1ed07afaaf9a7c96e5470afb7` |

Provenance: `https://github.com/google-research/rrsi`. The patches were written
against `e4d1a7a` and are **verified against `be50316`** (the upstream head at
the time of writing): only documentation changed between the two, and
`rrsi/llm.py` still hashes to the value recorded above. Apache License 2.0,
Copyright 2026 Google LLC. See `THIRD_PARTY_NOTICES.md`.

## Environment adaptations (not patches)

Four things have to be adjusted locally that are *not* code changes, and are
kept here rather than in `patches/` because a patch should be a change to the
subject's behaviour, not a change to how this host is set up.

**Docker Hub must be reachable, and here it is not.** This is the one blocker
that stops a run outright on a mainland-China host, and it is worth stating
plainly because the failure looks like a harness problem rather than a network
one. Every Terminal-Bench task runs in its own image (`alexgshaw/<task>:<date>`),
which harbor pulls per probe. Without access, `smoke` fails with:

```
Docker compose command failed for environment extract-elf ... Return code: 1
Image alexgshaw/extract-elf:20251031 Error failed to resolve reference
"docker.io/alexgshaw/extract-elf:20251031": failed to do request: Head
"https://registry-1.docker.io/v2/alexgshaw/extract-elf/manifests/20251031":
dial tcp 108.160.169.186:443: i/o timeout
```

Note the shape: the dataset resolved, all 89 tasks were found, compose started,
and only the **image fetch** failed. Nothing upstream of the pull is broken.

Pulling *through* a mirror by rewriting the reference does not work either, and
the reason is worth knowing before spending time on it. `docker pull
hub.rat.dev/alexgshaw/extract-elf:20251031` reports success and stores the image
under the **Docker Hub** name, not the mirror name, so `docker images` shows
nothing matching `hub.rat.dev/...` and the retag step has nothing to act on. The
blobs it needs still resolve to `registry-1.docker.io`.

The supported fix is a registry mirror at the daemon level, which applies to
every pull regardless of the platform harbor asks for:

```bash
sudo tee /etc/docker/daemon.json <<'JSON'
{ "registry-mirrors": ["https://docker.1ms.run", "https://hub.rat.dev"] }
JSON
sudo systemctl restart docker
```

Mirrors verified reachable from this host (a `hello-world` pull each):
`docker.1panel.live`, `hub.rat.dev`, `docker.1ms.run`, `docker.m.daocloud.io`.
`dockerproxy.net` and `docker.xuanyuan.me` failed.

**Restarting the daemon is not free.** On this host it interrupts long-running
services — check `docker ps` and each container's restart policy first. It does
not delete anything: containers keep their state and `unless-stopped` services
come back on their own.

**harbor >= 0.20, in this repo's own venv.** `domains/coding/README.md` asks for
`harbor>=0.18`, but the vendored `harbor_terminus2` imports
`harbor.llms.litellm_config`, which does not exist in 0.1.45. Install a current
harbor into `domains/coding/.venv` as the instance README describes:

```bash
python3 -m venv domains/coding/.venv
domains/coding/.venv/bin/pip install "harbor>=0.20" docker
export RRSI_CODING_VENV="$PWD/domains/coding/.venv"
export RRSI_CODING_PYTHON="$RRSI_CODING_VENV/bin/python"
```

`RRSI_CODING_PYTHON` is separate from `RRSI_CODING_VENV` and easy to miss: the
former drives the compile and constructor checks in `adapter.smoke`
(`adapter.py:57`), the latter is where `run_eval.sh` finds the `harbor`
executable. Upstream defaults both to `domains/coding/.venv`.

**The docker shim.** `domains/coding/bin/docker` wraps `sudo -E -n docker`, and
`run_eval.sh` puts that directory first on `PATH`. `-n` means non-interactive, so
on a host where `sudo` wants a password every Docker call fails. If the invoking
user is already in the `docker` group the hop is unnecessary:

```bash
printf '#!/bin/sh\nexec /usr/bin/docker "$@"\n' > domains/coding/bin/docker
chmod +x domains/coding/bin/docker
```

This is a local edit to a vendored file, so it does not travel with the patches.
Check `docker info` works without `sudo` before changing it.

**`domains/coding/rrsi.json` is a run configuration.** `policy_model` and
`policy_label` name the frozen policy for this environment. Changing them is
expected per run; they are not part of `patches/`.

## What the patches change

**0001 -- `rrsi/llm.py`, two things.**

1. *Transport.* Upstream reaches Claude Opus 4.8 through `AnthropicVertex`,
   which needs a GCP project; we have none. The transport becomes any
   OpenAI-compatible endpoint, configured by `RISE_SEARCH_MODEL` /
   `RISE_SEARCH_BASE_URL` / `RISE_SEARCH_API_KEY` (the `RRSI_*` names remain as
   fallbacks so an unmodified upstream run is not silently redirected).
   **This is a disclosed deviation from the paper, not a reproduction of it:
   the search roles are not the paper's model.** `cache_prefix` also stops being
   an Anthropic `cache_control` block and becomes a stable plain-text prefix.
2. *Correctness.* `extract_json` picked its start with
   `min(t.find("{"), t.find("["))` -- whichever opener came *first* -- so a reply
   whose prose contains a bracket was cut from the bracket onward. Reproduced
   live: a model prefixed its object with `"Looking at step[1], I propose:"` and
   `extract_json` returned the two-character string `[1]`, which `json.loads`
   **accepts**, so the bad value propagated silently. Truncated values were also
   closed with a non-string-aware `rfind`. Now the first *parseable* value is
   selected via `raw_decode`, truncation is repaired with a string-aware scan,
   and `generate` validates that a `json_only` reply actually parses.

**0002 -- `domains/coding/scripts/run_eval.sh`, three things.**

1. The `VERTEXAI_PROJECT` guard (`${VERTEXAI_PROJECT:?...}`) aborted the run on
   any other provider; it now applies only when `VERTEXAI_PROJECT` is set, and
   otherwise requires `OPENAI_API_KEY` + `OPENAI_API_BASE` for the frozen policy.
2. The dataset default becomes `terminal-bench@2.1`. Upstream asks for
   `terminal-bench/terminal-bench-2-1`, which contains no `@`, so harbor treats
   the whole string as a dataset name and never matches it in any registry.
3. `--registry-path "$RISE_TB21_REGISTRY"` is passed explicitly, and
   `POLICY_LLM_KWARGS` can extend the policy's LiteLLM kwargs.

## Setup

```bash
git clone https://github.com/google-research/rrsi.git /path/to/rrsi
cd /path/to/rrsi
git checkout e4d1a7a

RISE=/path/to/this/repo
git apply --verbose "$RISE/tools/rrsi/patches/0001-rise-provider-and-extract-json.patch"
git apply --verbose "$RISE/tools/rrsi/patches/0002-rise-harbor-registry-and-policy-provider.patch"
git apply --verbose "$RISE/tools/rrsi/patches/0003-rise-per-task-filter.patch"
git apply --verbose "$RISE/tools/rrsi/patches/0004-rise-explicit-task-filter.patch"

# verify patch 0001 -- 15 checks, all of which should pass
python3 "$RISE/tools/rrsi/test_extract_json.py" /path/to/rrsi
```

Then install the search core and the coding runner:

```bash
pip install -e .                    # the search core (needs Python >= 3.10)
# harbor for the Terminal-Bench runs -- a pre-existing env satisfies this:
#   export RRSI_CODING_VENV=/path/to/env      # must contain `harbor>=0.18`
```

## Terminal-Bench 2.1, and why `tb21_registry.json` exists

Two independent problems, both of which have to be solved for the dataset to
resolve:

- **harbor cannot fetch its own default registry.** `DEFAULT_REGISTRY_URL` is
  `https://raw.githubusercontent.com/laude-institute/harbor/main/registry.json`
  (13.6 MB). Its httpx client dies with `ConnectError: [Errno 104] Connection
  reset by peer` on every attempt, while plain `urllib` gets the same URL fine.
- **That registry has no TB2.1 anyway.** It carries `terminal-bench@2.0` pinned
  to `laude-institute/terminal-bench-2@69671fba`, a commit that predates the
  2.1 task fixes.

`tb21_registry.json` declares `terminal-bench@2.1` pinned to
`harbor-framework/terminal-bench-2-1@7131e4375048a0e408a8fb404b5f499d726b695b`
(tasks at `tasks/<name>`). The pin's correctness was checked, not assumed: that
repository's `tasks/` holds exactly 89 task directories and they match RRSI's
own `domains/coding/data/tb21_tasks.txt` element-for-element after sorting
(89 == 89, empty symmetric difference).

```bash
export RISE_TB21_REGISTRY="$RISE/tools/rrsi/tb21_registry.json"

# confirm harbor can see it
harbor datasets list --registry-path "$RISE_TB21_REGISTRY"
#   terminal-bench | 2.1 | 89 | Terminal-Bench 2.1 (89 tasks), pinned...

# fetch the tasks (61 MB into ~/.cache/harbor/tasks, not into git)
harbor datasets download terminal-bench@2.1 \
    --registry-path "$RISE_TB21_REGISTRY"
```

## Running

```bash
cd /path/to/rrsi
export RISE_TB21_REGISTRY="$RISE/tools/rrsi/tb21_registry.json"

# search roles (proposer, analyst, critic)
export RISE_SEARCH_BASE_URL=https://your-endpoint/v1
export RISE_SEARCH_API_KEY=...
export RISE_SEARCH_MODEL=<model-id>

# frozen policy, reached through harbor's LiteLLM wrapper
export MODEL=openai/<model-id>
export OPENAI_API_KEY=...
export OPENAI_API_BASE=https://your-endpoint/v1

python3 rrsi.py --domain coding smoke     # extract-elf + fix-git, 1 trial each
python3 rrsi.py --domain coding baseline  # 89 tasks x k=2 = 178 trials
python3 rrsi.py --domain coding run       # T=20 rounds
```

Artifacts land in `runs/coding/`: the frontier, the edit history (one JSONL
record per edit, with component / hypothesis / measured score and cost change /
verdict) and the raw trials. **Those are the files RISE reads.** Note that
`runs/` is gitignored upstream -- if you need a trace to outlive this checkout,
copy it somewhere durable.

## Cost warning

At the paper's configuration (`T=20`, `k=2` candidates per round) one coding
run is roughly 7,000 containerised trials, each a Docker container plus a tmux
session -- days of wall-clock, not hours. `domains/coding/rrsi.json` holds the
knobs; `--T`, `--k` and `eval_parallel` can be overridden on the command line.

## Verified: smoke runs end to end

`smoke` was run to completion on 2026-09-25 with the substitutions above in
place. What it establishes is that every stage works, not that the numbers are
the paper's:

```
runs/coding/jobs/smoke/result.json
  n_completed_trials: 2
  evals: rrsi-terminus2__deepseek-flash__terminal-bench
    fix-git         reward 1.0
    extract-elf     VerifierTimeoutError (verifier exceeded its 900 s budget)
  n_input_tokens: 224,166   n_cache_tokens: 194,816   n_output_tokens: 92,832
```

Two things to read carefully there. The reward of 1.0 is a real task solve by the
frozen policy inside the Terminus-2 harness, so the harness, the container, the
verifier and the policy transport are all genuinely wired up -- this is not a
mock run. The `VerifierTimeoutError` is an infrastructure classification rather
than a harness failure: `adapter.py` treats a container that never came up, or a
verifier that never returned, as an invalid round to be re-measured, not as a low
score. The 87% cache-token share also confirms the stable-prefix intent survives
the transport substitution (`cache_prefix` is a plain prefix here, not an
Anthropic `cache_control` block, but the endpoint still caches it).

`smoke` writes no edit history, so it proves the pipeline but produces no trace
for `rule_locus` to count. That needs `baseline` and then `run`.

## Scope: 10 tasks, not 89

The pull is the bottleneck on this host -- Docker Hub is unreachable and the
mirrors stall intermittently -- so pulling all 89 task images (~130 GB) would put
image transfer rather than the experiment on the critical path. The checked-out
copy scopes `domains/coding/data/tb21_tasks.txt` to ten tasks, making the
baseline 10 x k=2 = 20 trials and one evolution round 3 x 20 = 60.

That is a **stated selection bias, not an equivalence claim**: tasks whose images
are multi-gigabyte (`caffe-cifar-10`, `compile-compcert`, `build-pov-ray` and
similar) are excluded for size. Any result from this scope describes these ten
tasks only. The full list is recoverable by reverting the commit that scoped it.
The task list must be **committed**, not merely edited: every candidate harness is
evaluated in a git worktree checked out from `evolve/coding`, so an uncommitted
edit is invisible to the run.

## Never put the API key in argv

`--api-key` on a command line is visible in `ps` and in tracebacks. Use the
environment variables above; that is what the patches expect.
