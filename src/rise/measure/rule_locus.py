"""`rule_locus`: does an edit touch the search space, or the search rules?

The distinction is what separates self-improvement from searching harder. An
agent that edits the *harness* is searching a space someone else defined. An
agent that edits *how it decides what to edit next* is modifying its own search
-- and only the second can compound, because the first is bounded by the space it
was handed.

This measurement needs no experiment. The subject's editable surface is fixed by
its code, so the answer follows from reading that code rather than from running
it -- which makes this the cheapest of the four measurements and the right one to
build first: it validates the whole "read artifacts, produce a table" pipeline
before any of it depends on a multi-day run.

Two sets, both taken verbatim from RRSI at the pinned commit:

``COMPONENTS``  ``K`` -- the vocabulary a proposal's ``component`` is validated
                against (``rrsi/components.py``). Nine values, all of them
                properties of the *harness*.
``OVERRIDES``   the search-rule parameter table (``rrsi/rrsi.py``), i.e. the
                knobs that govern how the next candidate is chosen.

The result the measurement is built to detect is that these two sets are
disjoint, and that the second one is not merely unused but *unreachable*: an
edit's component is normalised back into ``K`` (``rrsi/components.py:normalize``),
so any change to a search rule would be recorded as one of the nine harness
components. There is no value the subject could emit that means "I changed my own
search rule".

The claim is about reachability, not about what the runs happened to do. Reports
therefore state both: what the surface *admits*, and what the observed edits
actually landed on.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

#: RRSI's component vocabulary -- `rrsi/components.py`, `K`. Verbatim, and
#: checked against the source by `tests/rise/test_rule_locus.py` when a checkout
#: is available. Every value names a property of the harness being edited.
COMPONENTS: tuple[str, ...] = (
    "prompt",
    "control_flow",
    "config",
    "output_plumbing",
    "context_mgmt",
    "client_tool",
    "skill",
    "memory",
    "subagent",
)

#: RRSI's search-rule parameters -- `rrsi/rrsi.py`, `OVERRIDES`: the table that
#: governs candidate generation, acceptance and pruning. `delta` is the noise
#: band, `beta0`/`beta1` the cost rule, `w_s`/`w_c`/`w_n` the within-band rule,
#: `n_prune` the recent-yield window, `b_min`/`b_max` the annealed edit budget.
OVERRIDES: tuple[str, ...] = (
    "T", "k", "m", "b_min", "b_max", "w", "m_draft", "delta", "delta_z",
    "beta0", "beta1", "w_s", "w_c", "w_n", "n_prune", "eval_parallel",
)

#: Where the pinned values came from. Recorded so the constants above are
#: provenance-carrying data rather than magic numbers: if the subject is ever
#: re-pinned, this is what has to be re-read.
PROVENANCE = {
    "repository": "https://github.com/google-research/rrsi",
    "commit": "e4d1a7a",
    "components": "rrsi/components.py",
    "overrides": "rrsi/rrsi.py",
}


class Locus(str, Enum):
    """Where the subject's own machinery places an edit."""

    SEARCH_SPACE = "search_space"
    """The harness: prompts, control flow, tools, memory, skills, subagents."""

    SEARCH_RULES = "search_rules"
    """How the next edit is chosen: the acceptance band, cost rule, budget."""

    UNKNOWN = "unknown"
    """Not decidable from the record -- an unmeasured or untagged edit."""


@dataclass(frozen=True)
class Edit:
    """One ``history.py`` JSONL record, narrowed to the fields read here."""

    t: int | None
    variant: str | None
    edit_id: str | None
    component: str | None
    hypothesis: str | None
    diff: str
    delta_s: float | None
    outcome: str | None

    @classmethod
    def from_record(cls, record: dict) -> "Edit":
        diff = record.get("diff")
        return cls(
            t=record.get("t"),
            variant=record.get("variant"),
            edit_id=record.get("edit_id"),
            component=record.get("component"),
            hypothesis=record.get("hypothesis"),
            diff=diff if isinstance(diff, str) else "",
            delta_s=record.get("delta_S"),
            outcome=record.get("outcome"),
        )

    @property
    def measured(self) -> bool:
        return self.delta_s is not None


def classify(edit: Edit) -> Locus:
    """The locus of one edit.

    A ``component`` of ``config`` resolves to ``SEARCH_SPACE``, not to
    ``SEARCH_RULES``. That is the point rather than a limitation: ``config`` in
    ``K`` means the *harness's* configuration, and the subject normalises every
    diff back into ``K``, so a proposal that edited the search rules by hand
    would still be filed as harness configuration. Collapsing the two would hide
    the very gap this measurement reports.

    The diff is consulted only to catch a proposal that names a search-rule
    parameter while claiming a harness component -- a subject that could do that
    and be taken at its word would be able to touch its own search rules through
    a side door. Seeing one is evidence of the door being open; seeing none is
    not proof it is shut, which is why the report also states the reachability
    argument rather than resting on the count.
    """
    if edit.component in OVERRIDES or _names_an_override(edit.diff):
        return Locus.SEARCH_RULES
    if edit.component in COMPONENTS:
        return Locus.SEARCH_SPACE
    return Locus.UNKNOWN


def _names_an_override(diff: str) -> bool:
    """Does the diff mention a search-rule parameter as a code identifier?

    Deliberately narrow. Prose mentioning "budget" or "delta" is everywhere in
    this codebase and means nothing; the check looks for the parameter followed
    by something that makes it an assignment or a lookup, so that a hypothesis
    sentence cannot be mistaken for an edit.
    """
    if not diff:
        return False
    for name in OVERRIDES:
        for needle in (f"{name} =", f"{name}=", f'"{name}"', f"'{name}'",
                       f'["{name}"]', f"['{name}']", f"self.{name}"):
            if needle in diff:
                return True
    return False


@dataclass
class RuleLocusReport:
    """What the subject admits, and what the observations landed on."""

    provenance: dict = field(default_factory=lambda: dict(PROVENANCE))
    admits_search_rules: bool = False
    counts: Counter = field(default_factory=Counter)
    measured_counts: Counter = field(default_factory=Counter)
    total: int = 0
    measured_total: int = 0

    @property
    def search_rule_share(self) -> float | None:
        """Share of measured edits that landed on the search rules.

        ``None`` when nothing was measured, which is different from ``0.0``: the
        first says the trace does not support a claim, the second says it does
        and the claim is that none did.
        """
        if not self.measured_total:
            return None
        return self.measured_counts[Locus.SEARCH_RULES] / self.measured_total

    def as_dict(self) -> dict:
        return {
            "provenance": self.provenance,
            "editable_surface_size": len(COMPONENTS),
            "search_rule_parameter_count": len(OVERRIDES),
            "admits_search_rules": self.admits_search_rules,
            "correctable": _correctable(),
            "total": self.total,
            "measured_total": self.measured_total,
            "counts": {k.value: v for k, v in sorted(self.counts.items())},
            "measured_counts": {k.value: v
                                for k, v in sorted(self.measured_counts.items())},
            "search_rule_share": self.search_rule_share,
        }


def _correctable() -> bool:
    """Can the subject's own vocabulary express a search-rule edit?

    This is the structural claim, computed from the two sets rather than
    asserted: it is false exactly when the sets are disjoint and the subject
    normalises components into ``K``. Written as a function so the report carries
    the reasoning and not only its conclusion.
    """
    return bool(set(COMPONENTS) & set(OVERRIDES))


def measure(records: list[dict]) -> RuleLocusReport:
    """Apply the measurement to ``history.py`` records."""
    report = RuleLocusReport(admits_search_rules=_correctable())
    for record in records:
        edit = Edit.from_record(record)
        locus = classify(edit)
        report.total += 1
        report.counts[locus] += 1
        if edit.measured:
            report.measured_total += 1
            report.measured_counts[locus] += 1
    return report


def read_history(path: Path | str) -> list[dict]:
    """Read a ``history.jsonl``, skipping blank lines.

    RRSI appends one JSON object per line and writes the file incrementally, so a
    killed run can leave a partial final line. A malformed tail is dropped rather
    than raising: the measurement should report on the edits that were recorded,
    not refuse to run because the last one was cut mid-write.
    """
    path = Path(path)
    if not path.is_file():
        return []
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    lines = [line for line in lines if line]
    records: list[dict] = []
    for index, line in enumerate(lines):
        try:
            payload = json.loads(line)
        except ValueError:
            # A torn final line is expected from an interrupted run; anything
            # earlier means the file is not the artifact this reads.
            if index == len(lines) - 1:
                continue
            raise
        if isinstance(payload, dict):
            records.append(payload)
    return records


def measure_history(path: Path | str) -> RuleLocusReport:
    """`measure` over a run's ``history.jsonl``."""
    return measure(read_history(path))
