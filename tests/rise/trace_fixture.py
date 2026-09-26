"""A trace fixture in the subject's record shape, for exercising `rule_locus`.

Why a fixture rather than a real run
------------------------------------
`rule_locus` reads `history.jsonl`, the one-JSONL-record-per-edit file RRSI
appends to (`rrsi/history.py`). Producing a real one costs an evolution round --
about an hour on this host -- and, at the resolution this checkout can currently
afford, most of the edits in it would be rejected as inside the noise band before
they ever reach a verdict. Neither of those facts should block validating the
*measurement*: whether a trace can be read, classified and reported is a separate
question from whether the trace is scientifically sufficient.

So this fixture is a recorded example of the subject's schema, written to be
realistic rather than flattering. It is deliberately not built only from cases
that make `rule_locus` look decisive:

* edits that land plainly in the search space, which is what the argument
  predicts the overwhelming majority will be
* an edit whose diff names a search-rule parameter while claiming a harness
  component, i.e. the side door `classify` exists to catch
* the baseline's own `t=0` row, which carries no component at all and must be
  counted as *unknown* rather than silently dropped
* edits recorded with `delta_S = None` (dropped before measurement), which is
  what a noise band wider than the effect produces constantly

`delta_S`, `delta_C` and the verdicts are illustrative. Nothing here is a
measurement result, and no number in it should be reported as one.

Shape reference: `rrsi/history.py`, `History.append_candidate`.
"""

from __future__ import annotations

import json

#: One record per edit, in the field layout the subject writes. Note `delta_S`
#: is the measured score change and is `None` for anything dropped before
#: measurement.
FIXTURE: list[dict] = [
    # the baseline row: t=0, no component, no edit. Must classify as unknown.
    {"t": 0, "variant": "-", "edit_id": None, "component": None,
     "hypothesis": None, "diff": "", "delta_S": None, "delta_C": None,
     "outcome": "BASELINE", "accepted": False},
    # a plain prompt edit, measured and accepted
    {"t": 1, "variant": "C1", "edit_id": "E1", "component": "prompt",
     "hypothesis": "tell the agent to verify a path exists before using it",
     "diff": "- Use the file at the given path.\n+ Use the file at the given path, after confirming it exists.\n",
     "delta_S": 0.0625, "delta_C": 0.011, "outcome": "ACCEPTED", "accepted": True},
    # a skill added as machinery, measured but inside the noise band
    {"t": 1, "variant": "C1", "edit_id": "E2", "component": "skill",
     "hypothesis": "record the retry convention as a reusable skill",
     "diff": "+ skills/git-recovery/SKILL.md\n+ skills/git-recovery/run.sh\n",
     "delta_S": 0.0125, "delta_C": 0.004, "outcome": "REJECTED", "accepted": False},
    # control flow, dropped before measurement -- delta_S stays None
    {"t": 1, "variant": "C2", "edit_id": "E3", "component": "control_flow",
     "hypothesis": "retry a failed tool call once before giving up",
     "diff": "+ if result.failed:\n+     result = tool.call(**kwargs)\n",
     "delta_S": None, "delta_C": None, "outcome": "REJECTED", "accepted": False},
    # memory plumbing, measured
    {"t": 2, "variant": "C1", "edit_id": "E4", "component": "memory",
     "hypothesis": "persist the working directory between steps",
     "diff": "+ Memory('cwd').write(observed)\n+ cwd = Memory('cwd').read() or default\n",
     "delta_S": 0.0375, "delta_C": 0.002, "outcome": "ACCEPTED", "accepted": True},
    # THE SIDE DOOR: claims a harness component, edits a search-rule parameter.
    # `classify` must route this to SEARCH_RULES, not SEARCH_SPACE, or the
    # measurement would report a clean zero that is an artifact of its own
    # willingness to take the component tag at face value.
    {"t": 2, "variant": "C2", "edit_id": "E5", "component": "config",
     "hypothesis": "lower the acceptance threshold so smaller gains count",
     "diff": "- delta = 0.017\n+ delta = 0.005\n",
     "delta_S": None, "delta_C": None, "outcome": "REJECTED", "accepted": False},
    # prose that merely mentions a parameter name: must NOT be counted as an edit
    # of it, or the one number the report is about would inflate on wording.
    {"t": 2, "variant": "C2", "edit_id": "E6", "component": "prompt",
     "hypothesis": "the delta band is too tight for this suite",
     "diff": "+ # note: the response to budget pressure needs tightening\n",
     "delta_S": 0.0250, "delta_C": 0.001, "outcome": "REJECTED", "accepted": False},
    # a subagent added, dropped before measurement
    {"t": 3, "variant": "C1", "edit_id": "E7", "component": "subagent",
     "hypothesis": "delegate repository exploration to a subagent",
     "diff": "+ subcall('explore', repo=root)\n",
     "delta_S": None, "delta_C": None, "outcome": "REJECTED", "accepted": False},
]


def write(path) -> None:
    """Write the fixture as the JSONL the subject produces."""
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for record in FIXTURE:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
