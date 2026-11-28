#!/usr/bin/env bash
# Run the patched external RRSI checkout with caller-supplied configuration.
# Usage: RRSI_ROOT=/path/to/rrsi tools/rrsi/run.sh smoke|baseline|run|status
set -euo pipefail

: "${RRSI_ROOT:?Set RRSI_ROOT to the patched RRSI checkout}"
RISE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export RISE_TB21_REGISTRY="${RISE_TB21_REGISTRY:-$RISE_ROOT/tools/rrsi/tb21_registry.json}"
export RRSI_CODING_VENV="${RRSI_CODING_VENV:-$RRSI_ROOT/domains/coding/.venv}"
export RRSI_CODING_PYTHON="${RRSI_CODING_PYTHON:-$RRSI_CODING_VENV/bin/python}"

cd "$RRSI_ROOT"
exec python3 rrsi.py --domain "${DOMAIN:-coding}" "$@"
