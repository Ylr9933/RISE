#!/usr/bin/env bash
# Fetch the tau2-Bench *data* at the pinned tag into this directory.
#
# Only the code of tau2-Bench is vendored (see RSIMEM_MODIFICATIONS.md); the data is
# 734 MB and belongs in .gitignore, so it is fetched here instead of committed.
#
#   bash benchmarks/tau2-bench/setup.sh            # fetch data/ if missing
#   bash benchmarks/tau2-bench/setup.sh --check    # report code, data and pins
#
# The fetch is a partial, sparse clone: only `data/tau2` blobs at the pinned tag are
# downloaded, and the temporary clone is removed afterwards, so no nested `.git` is
# left inside the data directory.
#
# If github.com is unreachable, point TAU2_GIT_URL at a mirror (a ghproxy prefix
# works: TAU2_GIT_URL=https://ghproxy.net/https://github.com/sierra-research/tau2-bench.git).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIN="$HERE/PIN"
DATA_TAG="$(sed -n 's/^data_tag=//p' "$PIN")"
HARNESS_COMMIT="$(sed -n 's/^harness_commit=//p' "$PIN")"
GIT_URL="${TAU2_GIT_URL:-https://github.com/sierra-research/tau2-bench.git}"
DEST="$HERE/data"

check() {
    local problems=0
    if [ -d "$HERE/src/tau2" ]; then
        echo "  ok    code:      $HERE/src (pinned harness ${HARNESS_COMMIT:0:12})"
    else
        echo "  MISSING code:   $HERE/src/tau2"; problems=$((problems + 1))
    fi
    # The vendored tree has no .git, so the harness pin can be reported but not
    # re-verified here; RSIMEM_MODIFICATIONS.md records where it came from.
    if [ -f "$DEST/tau2/user_simulator/simulation_guidelines.md" ]; then
        echo "  ok    data:      $DEST (tag $DATA_TAG)"
    else
        echo "  MISSING data:   run 'bash $0' to fetch tag $DATA_TAG"; problems=$((problems + 1))
    fi
    local domains
    domains="$(ls -d "$DEST"/tau2/domains/*/ 2>/dev/null | wc -l)"
    if [ "$domains" -gt 0 ]; then
        echo "  ok    domains:   $domains under data/tau2/domains"
    else
        echo "  MISSING domains: no data/tau2/domains/*/ found"; problems=$((problems + 1))
    fi
    echo "  note  harness ${HARNESS_COMMIT:0:12} and data $DATA_TAG are recorded in PIN;"
    echo "        no third-party patch is applied to this tree (RSIMEM_MODIFICATIONS.md)."
    if [ "$problems" -ne 0 ]; then
        echo "$problems thing(s) to fix."
        return 1
    fi
    echo "Everything this checked is in place."
    return 0
}

if [ "${1:-}" = "--check" ]; then
    check
    exit $?
fi

if [ -e "$DEST" ]; then
    echo "$DEST already exists; remove it to re-fetch." >&2
    exit 1
fi
if [ -z "$DATA_TAG" ]; then
    echo "PIN does not declare data_tag" >&2
    exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "--- fetching data at tag $DATA_TAG (sparse, blobs only) ---"
git clone --quiet --filter=blob:none --sparse --depth 1 --branch "$DATA_TAG" \
    "$GIT_URL" "$TMP/tau2-bench"
git -C "$TMP/tau2-bench" sparse-checkout set data/tau2
echo "data commit: $(git -C "$TMP/tau2-bench" rev-parse HEAD)"

mv "$TMP/tau2-bench/data" "$DEST"
echo "--- placed $DEST ---"
check
