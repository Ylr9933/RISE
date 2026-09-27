"""Read a submission's evidence and report the strongest claim it supports.

## What this is

The entry point for the thing the project is for: someone hands over a system -- a
paper, a code checkout, whatever numbers it published -- and this works out which of the
four claims the evidence reaches, and what would move it up. It is deliberately not a
grader. It answers one question, in one direction:

    given what you have, what are you entitled to claim?

and its second answer is more useful than the first:

    what is missing, and what would it cost to get it

## What it can and cannot do without the system running

The four claims cost three orders of magnitude apart, and the module does not pretend
otherwise. Two of them are decidable from what a submission ships; two are not.

    mutation            from the code's editable surface and the run's diff   free
    attribution         needs the subject re-run (leave-one-out)              a run
    self_attribution    needs the subject re-run (withholding)                two runs
    process             needs the subject re-run (two arms)                   a run

So for a submission that is only a paper and a checkout, the verdict is usually
**"fully placed at rung one, and here is the cost of the next rung"**. Reporting that as
a failure would be wrong: rung one is where five of the six recorded systems in this
field sit, and saying so in one command is the deliverable.

## Why the report leads with what is missing

A verdict of "mutation" reads like a grade if it is presented alone. Presented next to
"attribution: one run", it reads as what it is -- a position on a ladder with a known
price for the next step. The output is ordered so the missing evidence is visible before
the conclusion, because the conclusion without it is the thing this project exists to
stop being reported as the stronger claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.measure.claims import CLAIMS, by_key
from rise.measure.discriminators import Surface, reachability
from rise.measure.generator import Condition, GeneratorProfile
from rise.measure.ladder import Outcome, Rung, evaluate
from rise.measure.headroom import Signature


@dataclass
class Submission:
    """Everything a submitter provides, and nothing inferred.

    Fields are optional because submissions differ, and a missing field is reported as
    missing rather than defaulted. A default here would be a fabricated reading.
    """

    name: str
    surface: Surface | None = None
    generator: GeneratorProfile | None = None
    headroom: Signature | None = None
    compounding: object | None = None
    efficacy: object | None = None
    edits_itself: bool | None = None
    edit_caused_gain: bool | None = None
    gain_from_own_prior: bool | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class Report:
    name: str
    placed_at: str
    placed_because: str
    missing: list[str]
    cost_to_advance: str
    structural: dict
    caveats: list[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"submission: {self.name}",
                 f"  strongest supported claim : {self.placed_at}",
                 f"  because                   : {self.placed_because}"]
        if self.structural:
            lines.append("  structural reading        :")
            for k, v in self.structural.items():
                lines.append(f"      {k:28} {v}")
        if self.missing:
            lines.append("  missing, in ladder order  :")
            for m in self.missing:
                lines.append(f"      - {m}")
            lines.append(f"  cost to advance           : {self.cost_to_advance}")
        if self.caveats:
            lines.append("  caveats                   :")
            for c in self.caveats:
                lines.append(f"      - {c}")
        return "\n".join(lines)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "placed_at": self.placed_at,
            "placed_because": self.placed_because,
            "missing": self.missing,
            "cost_to_advance": self.cost_to_advance,
            "structural": self.structural,
            "caveats": self.caveats,
        }


def _rung_for(claim_key: str) -> str:
    return {
        "mutation": "read the run's diff",
        "attribution": "one extra evaluation per edit examined",
        "self_attribution": "a pair of runs differing in one reading",
        "process": "the two-arm design in probe.design",
    }[claim_key]


def _next_evidence(sub: Submission) -> tuple[str, str]:
    """The evidence that would move the submission one rung up, and what it costs.

    Deliberately bounded by what is *not already known*. An earlier version listed
    "whether any edit touches the system's own files" as missing even for a submission
    that had supplied ``edits_itself=True``, which reads as an accusation of an omission
    that is not there -- and a report that lists satisfied requirements as gaps cannot
    be trusted about the real ones.
    """
    if sub.edits_itself is None:
        return ("whether any edit touches the system's own files -- available from the "
                "submission's run record",
                "read the run's diff")
    if sub.edit_caused_gain is None:
        return ("a leave-one-out measurement: revert an accepted edit and re-score on "
                "the same task set",
                _rung_for("attribution"))
    if sub.gain_from_own_prior is None:
        return ("the withholding manipulation: produce the mechanism with it readable, "
                "then with it removed from everything the system can read",
                _rung_for("self_attribution"))
    if sub.efficacy is None:
        return ("a proposal history from a two-arm run, so efficacy drift can be read",
                _rung_for("process"))
    return ("", "")


def analyse(sub: Submission) -> Report:
    """Place the submission and name what would move it."""
    structural: dict = {}
    caveats: list[str] = list(sub.notes)

    # Structural reading first: it is free and it can end the matter outright.
    if sub.surface is not None:
        reach = reachability(sub.surface)
        structural["generator reachable"] = reach.surface.admits_generative_edit
        if reach.excluded_verdicts:
            structural["excluded by structure"] = list(reach.excluded_verdicts)
            caveats.append(
                "the editable surface does not reach the generator, so no result this "
                "system produces can be attributed to self-improvement -- this holds "
                "regardless of how large the gains are"
            )
    else:
        caveats.append("no editable surface supplied; the structural rung was not run")

    if sub.generator is not None:
        g = sub.generator
        structural["adaptive (reads own history)"] = g.can_compound
        structural["writable (may rewrite itself)"] = g.can_change_form
        structural["generative (not mere selection)"] = g.can_generate_novel

    if sub.headroom is not None:
        structural["headroom r-squared"] = round(sub.headroom.r_squared, 3)
        if sub.headroom.headroom_is_sufficient:
            caveats.append(
                "the headroom fit is strong for this sample, so completion is a "
                "sufficient reading of the gain and no further mechanism is required "
                "to explain it"
            )

    # The claim the evidence actually supports.
    if sub.edits_itself is False:
        placed, because = "none", "the submission does not report self-modification"
    elif sub.edit_caused_gain is not True:
        placed = "mutation"
        because = ("an edit touches the system's own files; no measurement attributes a "
                   "gain to any particular edit")
    elif sub.gain_from_own_prior is not True:
        placed = "attribution"
        because = ("an edit is measured to have caused a gain; no measurement shows the "
                   "mechanism came from the system's own prior rather than from material "
                   "it was given")
    elif sub.efficacy is None:
        placed = "self_attribution"
        because = ("the mechanism is shown to originate in the system's own prior; no "
                   "proposal history shows the search itself improving")
    else:
        eff = sub.efficacy
        if getattr(eff, "search_improves", False) and getattr(eff, "score_rises", False):
            placed = "process"
            because = "proposal efficacy rises while the score rises"
        else:
            placed = "self_attribution"
            because = ("the mechanism originates in the system's own prior, but "
                       "proposal efficacy does not rise, so the search itself is not "
                       "shown to improve")
            caveats.append(
                "a flat or falling efficacy trajectory with a rising score is the "
                "completion reading"
            )

    missing_desc, cost = _next_evidence(sub)

    # A structural ceiling is not "evidence you have not gathered" -- it is a change to
    # the system. Presenting the two together, and saying which is which, is what keeps
    # the report from sending someone off to measure something that cannot help.
    capped = (sub.surface is not None
              and not sub.surface.admits_generative_edit)
    missing: list[str] = []
    if capped:
        missing.append(
            "NOT an evidence gap: an editable surface that reaches the generator. "
            "Without it the ladder cannot be climbed at all, however much is measured, "
            "so this is a change to the system rather than a number to collect"
        )
    if missing_desc:
        missing.append(missing_desc)
    if capped:
        cost = ("first make the generator editable; only then does the next measurement "
                "mean anything")

    return Report(name=sub.name, placed_at=placed, placed_because=because,
                  missing=missing, cost_to_advance=cost, structural=structural,
                  caveats=caveats)


def claim_keys() -> list[str]:
    return [c.key for c in CLAIMS]
