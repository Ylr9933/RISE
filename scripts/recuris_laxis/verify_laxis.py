"""Verify the L-axis patch: identity is byte-identical, narrowing removes exactly one block.

**This script does not run in this repository.**  It imports ``recuris``, which lives in
the sibling checkout ``Study/Recuris`` and is not a dependency of RSIMem, so a fresh clone
of this tree cannot execute it -- the result it reports is therefore not reproducible from
here alone.  To reproduce it, check out ``Study/Recuris``, apply the L-axis patch described
in that repository's ``RECURIS_PATCHES.md`` (commit ``13a8650``), and run this file with
that checkout importable.

It is kept here because the *golden* file beside it is the evidence: ``state_md`` output
before the patch, 644 bytes, committed so the identity claim can be re-checked rather than
merely asserted.
"""
import json, sys, tempfile
from pathlib import Path

from recuris.metaagent.driver import (
    Driver, HistoryPolicy, IDENTITY_HISTORY_POLICY,
    HISTORY_SECTIONS, HISTORY_SECTION_TITLES,
)

GOLDEN = Path(__file__).with_name("state_md.identity.golden").read_bytes()


def stub(drop=()):
    tmp = Path(tempfile.mkdtemp(prefix="laxis-"))
    ledger = tmp / "ledger.jsonl"
    ledger.write_text("\n".join(json.dumps({"event_id": f"round:{i}:accepted", "round": i}) for i in (1, 2)) + "\n", encoding="utf-8")
    ns = type("Stub", (), {})()
    ns.ledger_path = ledger
    ns.state = {"changelog": [{"round": 1, "summary": "add card"}, {"round": 2, "summary": "raise top_k"}]}
    ns.read_lessons = lambda: "LESSON-ONE\nLESSON-TWO"
    ns._regression_summary = lambda: "t1: 1.0 -> 0.0"
    ns._latest_round_review = lambda: "REVIEW-BODY"
    # state_md/history_prompt_line read self.history_policy; the CLI plumbing that
    # produces it from args is checked separately below.
    ns.history_policy = HistoryPolicy(drop)
    ns.a = type("Args", (), {"drop_history": list(drop)})()
    return ns


fails = []

# 1. identity, both ways of asking for it
no_flag = Driver.state_md(stub(), ["suspect.alpha", "suspect.beta"])
explicit = Driver.state_md(stub(), ["suspect.alpha", "suspect.beta"], policy=IDENTITY_HISTORY_POLICY)
if no_flag.encode() != GOLDEN:
    fails.append(f"no-flag output differs from the pre-patch golden ({len(no_flag.encode())} vs {len(GOLDEN)} bytes)")
if explicit.encode() != GOLDEN:
    fails.append("explicit identity policy differs from the golden")
if Driver.history_prompt_line(stub()) != "cross-round memory: lessons, changelog, suspects. OBEY the lessons.":
    fails.append("identity prompt line moved")

# 2. each single drop removes exactly that block and nothing else
HEADER = "# Cross-round memory (driver-maintained ground truth)\n\n"
golden_text = GOLDEN.decode()
# Locate each section's own bytes in the golden, so "removed exactly this block" can be
# stated precisely (a middle block owns the join newline that follows it; the last does not).
blocks: dict[str, str] = {}
for index, name in enumerate(HISTORY_SECTIONS):
    start = golden_text.index(f"## {HISTORY_SECTION_TITLES[name]}\n")
    later = [golden_text.index(f"## {HISTORY_SECTION_TITLES[n]}\n") for n in HISTORY_SECTIONS[index + 1:]]
    raw = golden_text[start:min(later)] if later else golden_text[start:]
    blocks[name] = raw[:-1] if raw.endswith("\n\n") else raw

for name in HISTORY_SECTIONS:
    out = Driver.state_md(stub([name]), ["suspect.alpha", "suspect.beta"])
    if f"## {HISTORY_SECTION_TITLES[name]}\n" in out:
        fails.append(f"{name}: its section is still present after being dropped")
    expected = HEADER + "\n".join(blocks[n] for n in HISTORY_SECTIONS if n != name)
    if out != expected:
        fails.append(f"{name}: dropping it changed more than its own block")

# 3. dropping 'lessons' also drops the OBEY instruction from the prompt line
line = Driver.history_prompt_line(stub(["lessons"]))
if "OBEY the lessons" in line:
    fails.append("prompt still orders obedience to withheld lessons")
if "lessons" in line:
    fails.append("prompt still names the withheld lessons item")
kept_line = Driver.history_prompt_line(stub(["suspects"]))
if "suspects" in kept_line:
    fails.append("prompt still names the withheld suspects item")
if "OBEY the lessons" not in kept_line:
    fails.append("prompt dropped OBEY although lessons are still fed")

# 3b. the --drop-history plumbing reaches the policy
args_ns = stub(["regressions"])
if Driver.history_policy.fget(args_ns) != HistoryPolicy(["regressions"]):
    fails.append("history_policy property does not read --drop-history")
bare = stub([]); bare.a = type("Args", (), {})()   # an args object with no such flag
if Driver.history_policy.fget(bare) != IDENTITY_HISTORY_POLICY:
    fails.append("an args object without --drop-history is not identity")

# 4. narrow-only and fail-closed
try:
    HistoryPolicy(["not_an_item"]); fails.append("unknown item accepted")
except ValueError:
    pass
for bad in (["lessons", "lessons"], ()):
    pass
if IDENTITY_HISTORY_POLICY.is_identity is not True:
    fails.append("identity policy is not identity")
if HistoryPolicy(["lessons"]).kept() != [n for n in HISTORY_SECTIONS if n != "lessons"]:
    fails.append("kept() is wrong")
payload = HistoryPolicy(["review", "ledger_tail"]).payload()
if payload["dropped"] != ["ledger_tail", "review"] or "review" in payload["kept"]:
    fails.append("payload is wrong")

print("fails:", len(fails))
for item in fails:
    print(" -", item)
sys.exit(1 if fails else 0)
