# Running RRSI with Terminal-Bench 2.1

RISE reads artifacts from an external RRSI checkout. The patches in this directory
apply to Google Research's RRSI commit `e4d1a7a`. See `THIRD_PARTY_NOTICES.md`
and `tools/rrsi/LICENSE` for provenance and licensing.

The patches replace the search-model transport with an OpenAI-compatible API,
repair JSON extraction, configure the Harbor registry and policy provider, and
pass the selected task names to Harbor. Record the model, provider and run
configuration with any resulting artifacts. The transport and model choices can
affect comparison with the original RRSI configuration.

## Prepare the checkout

Set `RISE` to the absolute path of this repository and choose an external RRSI
checkout location. Run the following from a shell with Git and Python available.

```bash
export RISE=/absolute/path/to/RISE
export RRSI_ROOT=/absolute/path/to/rrsi
git clone https://github.com/google-research/rrsi.git "$RRSI_ROOT"
git -C "$RRSI_ROOT" checkout e4d1a7a
for patch in "$RISE"/tools/rrsi/patches/*.patch; do
    git -C "$RRSI_ROOT" apply "$patch"
done
python3 "$RISE/tools/rrsi/test_extract_json.py" "$RRSI_ROOT"
```

Install the RRSI search dependencies according to its setup instructions. The
coding runner needs Python 3.12 and Harbor 0.23.0, plus Docker and access to task
images. Create the coding environment at the location used by the adapter.

```bash
cd "$RRSI_ROOT"
python3.12 -m venv domains/coding/.venv
domains/coding/.venv/bin/pip install 'harbor==0.23.0' docker
```

The upstream coding runner uses a Docker shim in `domains/coding/bin`. Ensure
that its Docker invocation works in the local environment. Search and policy
endpoints must be reachable and have credentials. The search API must support
OpenAI-compatible chat completions.

## Registry and configuration

The bundled registry declares 89 tasks under
`terminal-bench@terminal-bench-2-1`, each pinned to commit
`7131e4375048a0e408a8fb404b5f499d726b695b` of
`harbor-framework/terminal-bench-2-1`. Harbor 0.23 resolves the version exactly.
The registry can be inspected without running a task.

```bash
export RISE_TB21_REGISTRY="$RISE/tools/rrsi/tb21_registry.json"
"$RRSI_ROOT/domains/coding/.venv/bin/harbor" datasets list --legacy \
    --registry-path "$RISE_TB21_REGISTRY"
```

The adapter passes the `dataset` value from `domains/coding/rrsi.json` to the
runner. Set that value to `terminal-bench@terminal-bench-2-1` and set
`policy_model` and `policy_label` for the intended policy before running. The
adapter also selects its coding virtual environment from
`domains/coding/.venv`. The task list and other run parameters are in the RRSI
checkout. Candidate worktrees use committed checkout contents, so commit any
intentional task-list changes in the external checkout before a run.

The registry generator accepts `--rrsi-root` and `--out`. It queries the GitHub
API for the current task directory listing and cross-checks the RRSI task list
when present. Review the output against the pinned commit before replacing the
bundled registry.

## Run

Export the search and policy settings for the chosen providers. The wrapper
uses `RRSI_ROOT` and defaults `RISE_TB21_REGISTRY` to the bundled registry.

```bash
export RISE_SEARCH_BASE_URL=https://your-search-endpoint/v1
export RISE_SEARCH_API_KEY=your-search-key
export RISE_SEARCH_MODEL=your-search-model
export OPENAI_API_BASE=https://your-policy-endpoint/v1
export OPENAI_API_KEY=your-policy-key

"$RISE/tools/rrsi/run.sh" smoke
"$RISE/tools/rrsi/run.sh" baseline
"$RISE/tools/rrsi/run.sh" run
```

The configured `policy_model` in `domains/coding/rrsi.json` determines the
model passed by the adapter. RRSI writes run artifacts under its `runs/coding/`
directory. Preserve the run configuration, task list, patches and artifacts
alongside any results. A full run can require substantial model, container and
storage resources.
