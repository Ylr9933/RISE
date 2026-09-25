#!/usr/bin/env python3
"""Regression test for `rrsi.llm.extract_json` (RISE patch 0001).

Two upstream defects, both of which failed *silently* -- `generate` returned a
fragment and the caller's `json.loads` raised far away:

1. The opener was chosen with
   `min([i for i in (t.find("{"), t.find("[")) if i != -1])`, i.e. the earliest
   of `{` and `[`. Reproduced live against `gpt-6-luna` on the real proposer
   prompt: the model prefixed its object with `"Looking at step[1], I propose:"`
   and `extract_json` returned the two-character string `[1]`.
2. A truncated value was closed with `rfind("}")` / `rfind("]")`, which is not
   string-aware and gives up entirely when no closer exists yet.

Run against an RRSI checkout with patch 0001 applied:

    python3 tools/rrsi/test_extract_json.py /path/to/rrsi
    RRSI_ROOT=/path/to/rrsi python3 tools/rrsi/test_extract_json.py

Run it before applying the patch to watch every "defect" case fail.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _rrsi_root() -> Path:
    if len(sys.argv) > 1:
        return Path(sys.argv[1]).expanduser().resolve()
    if os.environ.get("RRSI_ROOT"):
        return Path(os.environ["RRSI_ROOT"]).expanduser().resolve()
    raise SystemExit(__doc__)


ROOT = _rrsi_root()
if not (ROOT / "rrsi" / "llm.py").is_file():
    raise SystemExit(f"not an RRSI checkout (no rrsi/llm.py): {ROOT}")
sys.path.insert(0, str(ROOT))
from rrsi.llm import extract_json  # noqa: E402

FAILS: list[str] = []

REPLY = {"component": "control_flow", "hypothesis": "collapse duplicates",
         "diff": "+ source = collapse_consecutive_duplicate_lines(source)\n"}
NESTED = {"component": "config", "hypothesis": "shrink the default map",
          "diff": "+ cfg = {'a': 1}\n+ run(cfg)\n"}
BODY = json.dumps(REPLY)
BODY_NESTED = json.dumps(NESTED)


def check(name: str, raw: str, want) -> None:
    """`want=None` means 'any outcome is acceptable'; only used for genuinely
    unrepairable input, where the requirement is merely that we do not crash."""
    try:
        got = json.loads(extract_json(raw))
    except Exception as e:  # noqa: BLE001
        ok = want is None
        print(f"  {'PASS' if ok else 'FAIL'}  {name}"
              + ("" if ok else f"  -> raised {type(e).__name__}"))
        if not ok:
            FAILS.append(name)
        return
    ok = want is None or got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}"
          + ("" if ok else f"  -> got {got!r}, want {want!r}"))
    if not ok:
        FAILS.append(name)


print("extract_json regression (RISE)")

# --- defect 1: an earlier bracket in prose used to win over the object ------
check("prose contains '[' before the object",
      "Looking at step[1], I propose:\n" + BODY, REPLY)
check("prose contains '{' before the object",
      "The handler {see below} should change:\n" + BODY, REPLY)
check("prose brackets before and after",
      "Step[1]:\n" + BODY + "\nNote[2]: done.", REPLY)

# --- defect 2: truncation ---------------------------------------------------
check("truncated after a complete pair",
      '{"component": "prompt", "hypothesis": "h"',
      {"component": "prompt", "hypothesis": "h"})
check("truncated inside a key",
      'Here:\n{"a": 1, "b": ', {"a": 1})

# --- must not regress: upstream already handled these -----------------------
check("plain object", BODY, REPLY)
check("markdown fence", f"```json\n{BODY}\n```", REPLY)
check("bare fence", f"```\n{BODY}\n```", REPLY)
check("prose after a complete object", BODY + "\nLet me know.", REPLY)
check("nested braces inside the diff string", BODY_NESTED, NESTED)
# Documented trade-off, not a defect: because objects are tried before arrays, a
# top-level array reduces to its first object. No search role emits a bare array
# (`_JSON_SUFFIX` mandates an object) and no heuristic separates a prose bracket
# from an intended array without reintroducing defect 1.
check("array reduces to its inner object (documented trade-off)",
      '[{"a": 1, "b": 2}]', {"a": 1, "b": 2})
check("fence with prose before it", f"Here[draft]:\n```json\n{BODY}\n```", REPLY)

# --- genuinely unrepairable: only require that we do not crash --------------
check("truncated mid-string", '{"component": "pro', None)
check("truncated mid-diff", BODY[:-12], None)
check("no JSON at all", "I cannot help with that.", None)

print()
if FAILS:
    print(f"{len(FAILS)} FAILURE(S): {', '.join(FAILS)}")
    sys.exit(1)
print("all checks passed")
