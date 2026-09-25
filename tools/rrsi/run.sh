#!/usr/bin/env bash
# Run RRSI in this environment.
#
# Kept as a script rather than a shell history so the configuration is recorded:
# the two substitutions RISE makes (search roles and frozen policy) are not the
# paper's models, and that has to be visible at the point of running rather than
# buried in an exported variable someone set once.
#
# Usage:  ./run.sh smoke | baseline | run | status
set -euo pipefail

RRSI_ROOT="${RRSI_ROOT:-/path/to/rrsi}"   # the RRSI checkout, per SETUP.md
RISE_ROOT=/mnt/20t/xubuqiang/Study/RISE
KEYFILE=/mnt/20t/xubuqiang/Study/api_key.md

# --- credentials ---------------------------------------------------------------
# The key file lists an endpoint as a `key:` line followed by a `base_url` line,
# so a parser that expects both on one line silently finds nothing. One pass
# builds the endpoint -> key map, and both roles are read from it.
#
# Search roles (proposer, analyst, critic): the paper uses Claude Opus 4.8 on
# Vertex AI; this host has no GCP project, so an OpenAI-compatible endpoint
# serves gpt-6-luna instead.
# Frozen policy: the paper uses Claude Opus 4.8; here it is deepseek-flash,
# reached through harbor's LiteLLM wrapper.
# Both are disclosed deviations -- see THIRD_PARTY_NOTICES.md and tools/rrsi/SETUP.md.
eval "$(python3 - "$KEYFILE" <<'PY'
import re, sys

text = open(sys.argv[1], encoding="utf-8").read()
endpoints: dict[str, str] = {}
key = None
for raw in text.splitlines():
    line = raw.strip()
    if not line:
        continue
    found_key = re.search(r"(sk-[A-Za-z0-9_\-]+)", line)
    found_url = re.search(r"https?://[^\s\"']+", line)
    if found_key:
        key = found_key.group(1)
    if found_url and key:
        endpoints[found_url.group(0).rstrip("/")] = key

def pick(*needles: str) -> str:
    for url, value in endpoints.items():
        if any(n in url for n in needles):
            return url, value
    raise SystemExit(f"no endpoint matching {needles}; found {list(endpoints)}")

search_url, search_key = pick("tu-zi")          # cheap endpoint serving gpt-6-luna
policy_url, policy_key = pick("api.deepseek.com")

print(f"export RISE_SEARCH_BASE_URL={search_url}")
print(f"export RISE_SEARCH_API_KEY={search_key}")
print(f"export OPENAI_API_BASE={policy_url}/v1")
print(f"export OPENAI_API_KEY={policy_key}")
PY
)"
export RISE_SEARCH_MODEL="${RISE_SEARCH_MODEL:-gpt-6-luna}"
export MODEL="${MODEL:-openai/deepseek-flash}"

# --- dataset ------------------------------------------------------------------
export RISE_TB21_REGISTRY="$RISE_ROOT/tools/rrsi/tb21_registry.json"

# --- coding runner environment ------------------------------------------------
# RRSI's own instance README wants `harbor>=0.18`, but the vendored
# `harbor_terminus2` imports `harbor.llms.litellm_config`, which does not exist
# in 0.1.45; 0.20 or newer is required and 0.23 is what this checkout uses.
# `RRSI_CODING_PYTHON` drives the compile and constructor checks in
# adapter.smoke (adapter.py:57) and `RRSI_CODING_VENV` is where run_eval.sh looks
# for the `harbor` executable. Upstream derives both from `domains/coding/.venv`.
export RRSI_CODING_VENV="${RRSI_CODING_VENV:-$RRSI_ROOT/domains/coding/.venv}"
export RRSI_CODING_PYTHON="${RRSI_CODING_PYTHON:-$RRSI_CODING_VENV/bin/python}"

cd "$RRSI_ROOT"
echo "search : $RISE_SEARCH_MODEL @ $RISE_SEARCH_BASE_URL"
echo "policy : $MODEL @ $OPENAI_API_BASE"
exec python3 rrsi.py --domain "${DOMAIN:-coding}" "$@"
