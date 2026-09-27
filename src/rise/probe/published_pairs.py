"""Published (baseline, evolved) pairs, transcribed from pinned full texts.

## The rule this file follows

Both numbers must be **as printed**. A paper that reports only a delta cannot supply a
pair, because reconstructing a baseline from a delta and a final score is how a table
acquires rows the authors never measured. Rows that only carry a delta are recorded in
`DELTA_ONLY` so the cost of the rule is visible rather than hidden.

Every entry names its table, and the arithmetic of each row is checked against the
printed delta by `tests/rise/test_published_pairs.py`, because a transcription error in
this file would propagate silently into every headroom fit computed from it. One such
error was already found and fixed while building it: HarnessX's SWE-bench row for GPT-5.4
prints +18.2, not the +18.1 first written down.

## Why the corpus cannot answer the temporal question

Step 0's prediction is about time -- that the accessible room is used up as the field
proceeds. Every paper pinned here carries a 2026 date, so the corpus has one year in it.
`YEARS_PRESENT` reports that, and the analysis is expected to refuse the temporal reading
rather than fit a trend to a single point in time.

What the corpus *can* answer is the structural half: does headroom explain the gains
within a suite? HarnessX alone supplies three models per suite across five suites, which
is enough for the within-suite fit that the headroom module says is the only version of
the test that is not confounded by suite composition.
"""

from __future__ import annotations

from dataclasses import dataclass


#: What kind of comparison a pair represents, and what each answers. The three answer
#: different questions, and a corpus that mixes them without saying so reports on none of
#: them -- which is a live risk here, because two of the three are easy to mistake for the
#: first.
#:
#: A mapping rather than a tuple-with-comments: the first version interleaved names and
#: descriptions in one tuple, so ``isinstance(t, str)`` was true for every element and any
#: loop over the "names" silently got eight entries instead of four.
PAIR_TYPES: dict[str, str] = {
    "seed_to_evolved":
        "The system's own seed harness versus the same system after evolution. The only "
        "kind that speaks to what evolution added.",
    "variant_ablation":
        "Two configurations of the same system, neither being the unevolved seed -- a "
        "regularizer switched off, a component removed. Says what a component "
        "contributes, not what evolution contributed.",
    "cross_model_or_split":
        "The same evolved artifact evaluated on another model or split. Says whether a "
        "result transfers, not how large the evolution gain was.",
    "seed_vs_third_party":
        "A third-party baseline scored in the same harness. Says how a system compares to "
        "another, not what evolution added to either -- and where the third party was "
        "re-implemented by the reporting authors, the number describes that "
        "re-implementation rather than the published method.",
}


@dataclass(frozen=True)
class Pair:
    """One reported baseline and one reported evolved score, nothing derived."""

    system: str
    suite: str
    model: str
    baseline: float
    evolved: float
    metric: str
    year: int
    source: str
    selection_effect: str = ""
    pair_type: str = "seed_to_evolved"

    def __post_init__(self) -> None:
        if self.pair_type not in PAIR_TYPES:
            raise ValueError(
                f"{self.system}/{self.suite}: pair_type {self.pair_type!r} is not one of "
                f"{[t for t in PAIR_TYPES if isinstance(t, str)]}"
            )

    @property
    def delta(self) -> float:
        return self.evolved - self.baseline

    @property
    def is_evolution_gain(self) -> bool:
        """Whether this pair measures what evolution added, as opposed to something
        adjacent that is frequently pooled with it."""
        return self.pair_type == "seed_to_evolved"


def evolution_gains(pairs) -> list[Pair]:
    """Only the pairs that speak to what evolution contributed.

    Used wherever a claim is about evolution rather than about a component or a transfer,
    because the three are not interchangeable and the corpus contains all of them.
    """
    return [p for p in pairs if p.is_evolution_gain]


#: HarnessX Table 4, pass@2, fifteen model-benchmark configurations, transcribed from
#: `harnessx.txt:881-899`. The caption states "Evolved = peak accuracy achieved" and the
#: table carries a "Best round" column, so every evolved figure is a maximum over up to
#: fifteen rounds on the same task set it is scored on -- a selection effect that inflates
#: the gain and is *not* corrected for here, because correcting it needs the unselected
#: trajectory, which the table does not print.
_HARNESSX = "harnessx.txt:881-899, Table 4 (pass@2)"
_PEAK = "peak over up to 15 rounds, on the same set it is scored on"
HARNESSX: tuple[Pair, ...] = tuple(
    Pair("HarnessX", suite, model, base, evolved, "pass@2", 2026, _HARNESSX, _PEAK)
    for suite, model, base, evolved in (
        ("ALFWorld", "Claude Sonnet 4.6", 83.6, 94.8),
        ("ALFWorld", "GPT-5.4", 76.9, 97.8),
        ("ALFWorld", "Qwen3.5-9B", 53.0, 97.0),
        ("WebShop", "Claude Sonnet 4.6", 60.0, 76.0),
        ("WebShop", "GPT-5.4", 55.0, 73.0),
        ("WebShop", "Qwen3.5-9B", 36.0, 49.0),
        ("GAIA", "Claude Sonnet 4.6", 73.8, 83.5),
        ("GAIA", "GPT-5.4", 73.8, 73.8),
        ("GAIA", "Qwen3.5-9B", 20.3, 37.4),
        ("SWE-bench Verified", "Claude Sonnet 4.6", 76.4, 87.3),
        ("SWE-bench Verified", "GPT-5.4", 45.5, 63.6),
        ("SWE-bench Verified", "Qwen3.5-9B", 23.6, 41.8),
        ("tau3-Bench", "Claude Sonnet 4.6", 89.6, 95.0),
        ("tau3-Bench", "GPT-5.4", 76.2, 90.7),
        ("tau3-Bench", "Qwen3.5-9B", 93.5, 94.6),
    )
)

#: AHE Table 2, SWE-bench Verified, per repository, transcribed from `ahe.txt:383-392`.
#: Four systems share a target agent and seed, so the rows are comparable *within* the
#: table. NexAU0 is the unevolved seed and the other three are evolved from it.
_AHE = "ahe.txt:383-392, Table 2 (SWE-bench Verified)"
AHE: tuple[Pair, ...] = tuple(
    Pair("AHE", f"SWE-bench Verified / {repo}", "GPT-5.4", nexau0, ahe, "success rate",
         2026, _AHE)
    for repo, nexau0, ahe in (
        ("All", 75.2, 75.6),
        ("django", 79.2, 81.0),
        ("sympy", 70.7, 70.7),
        ("sphinx-doc", 68.2, 70.5),
        ("matplotlib", 73.5, 73.5),
        ("scikit-learn", 93.8, 87.5),
        ("pydata", 77.3, 72.7),
        ("astropy", 54.5, 50.0),
    )
)

#: RRSI Table 3, the same method under two frozen policies, transcribed from
#: `rrsi_clean.txt:522-528`. Two points cannot give a slope; recorded because it is the
#: closest published thing to an experimental manipulation of headroom.
RRSI: tuple[Pair, ...] = (
    Pair("RRSI", "Terminal-Bench 2.1", "Claude Opus 4.8", 74.2, 80.2, "pass@1", 2026,
         "rrsi_clean.txt:522-528, Table 3"),
    Pair("RRSI", "Terminal-Bench 2.1", "Gemini 3.5 Flash", 64.6, 78.7, "pass@1", 2026,
         "rrsi_clean.txt:522-528, Table 3"),
)

ALL: tuple[Pair, ...] = HARNESSX + AHE + RRSI

#: Years represented in the hand-transcribed `ALL` subset.
#:
#: **One, which is why that subset cannot test the temporal prediction.** The full corpus
#: at ``data/published/pairs_raw.json`` spans four years and can. This constant describes
#: only the rows transcribed here, and an earlier version of the analysis read it as a
#: property of the corpus -- concluding the temporal question was unanswerable when a
#: wider collection already made it answerable. Anything that needs the full span must
#: load the corpus rather than consult this.
YEARS_PRESENT: tuple[int, ...] = tuple(sorted({p.year for p in ALL}))

#: Rows the collection rule excludes, kept so the sample's cost is visible. A
#: meta-analysis that quietly drops what it could not use reports on a sample nobody can
#: reconstruct.
DELTA_ONLY: tuple[dict, ...] = (
    {"system": "RRSI", "suite": "Terminal-Bench 2.1", "delta": 6.0,
     "source": "rrsi_clean.txt:428-433",
     "why": "the EngDesign and Frontier-Eng gains are delta-only; absolute scores exist "
            "only in a figure whose text layer is mojibake"},
)


#: Rows where the source's own arithmetic does not close. Recorded rather than silently
#: reconciled, because which number is authoritative is the authors' decision and not a
#: transcriber's: a meta-analysis that quietly picks one is no longer reporting on what was
#: published. The first entry is a 0.1-point arithmetic slip, invisible without the check.
#: The second is not an error at all but a version ambiguity: the same benchmark name is
#: live in two revisions that do not contain the same domains, so "which number is
#: authoritative" has no answer until the revision is named.
SOURCE_INCONSISTENCIES: tuple[dict, ...] = (
    {"kind": "arithmetic_slip",
     "source": "harnessx.txt:881-899, Table 4",
     "row": "SWE-bench Verified / GPT-5.4",
     "printed_delta": 18.2,
     "delta_from_printed_scores": 18.1,
     "impact": "one row by 0.1; the fifteen-row mean rounds to +14.5 either way"},
    {"kind": "version_ambiguity",
     "source": "arXiv:2607.16621v1 Tables 1, 3 and 7, against EvoAgentBench",
     "row": "the domain list: the source reports five domains, and that is correct",
     "printed": ["Information Retrieval (BrowseComp-Plus)",
                 "Mathematical Reasoning (OmniMath)",
                 "Software Engineering (SWE-Bench)",
                 "Code Implementation (LiveCodeBench)",
                 "Knowledge Work (GDPVal)"],
     "also_live": ["Web Research (BrowseComp-Plus)",
                   "Algorithmic Reasoning (LiveCodeBench)",
                   "Software Engineering (SWE-Bench Verified)",
                   "Knowledge Work (GDPVal)"] + ["four domains"],
     "impact": (
         "EvoAgentBench exists in two live revisions and they are not the same benchmark. "
         "The HuggingFace dataset (EverMind-AI/EvoAgentBench, revision 3ac46d86) carries "
         "five domains with 1006 train / 367 test, and the source paper's own section 5.1 "
         "names those same five. The peer-facing paper (arXiv:2607.05202) and the public "
         "runner repo describe four domains, drop OmniMath, narrow SE to SWE-Bench "
         "Verified, and report 528 / 267. **The rows here are the five-domain revision, "
         "so they are not a transcription error and must not be reconciled against the "
         "four-domain one.** What it does affect is this project's use of them: the "
         "domains are the strata a calibrated task set would sample on, and a stratified "
         "design built from these rows would have a Reasoning stratum whose underlying "
         "benchmark the four-domain revision does not contain. Any citation of these "
         "numbers has to name the revision"
     )},
)


def suites() -> dict[str, list[Pair]]:
    out: dict[str, list[Pair]] = {}
    for p in ALL:
        out.setdefault(p.suite, []).append(p)
    return out


def systems() -> dict[str, list[Pair]]:
    out: dict[str, list[Pair]] = {}
    for p in ALL:
        out.setdefault(p.system, []).append(p)
    return out
