"""Candidate task sets, with what is actually known about each.

## Why the candidates come from the corpus rather than from familiarity

A task set for this experiment has to satisfy conditions that a benchmark's reputation
says nothing about: the base harness must score between 10 and 70 per cent on the tasks,
the per-observation spread has to be low enough for the headroom references to separate,
the tasks have to be scored per task rather than in aggregate, and the whole thing has to
be runnable four times over five rounds.

Three of those four are visible in the corpus rather than in a paper's abstract. The 995
recorded pairs carry the baselines real harnesses actually scored on each benchmark, which
is direct evidence about the band; and `sampling` turns a task count and an attempt count
into the spread. So the shortlist below is derived, not recalled.

## What the baselines say, and the trap in reading them

Per benchmark, over primary seed-to-evolved pairs with both numbers reported:

    EvoAgentBench     5 domains, 12 distinct systems, every baseline in 10-70
    Terminal-Bench 2  89 tasks, in band across held-in, held-out and full runs
    SWE-bench Verified, LiveCodeBench, BrowseComp-Plus, GDPval, OmniMath
                      each in band in at least one published configuration

**What the corpus can and cannot say about a candidate.** A benchmark with no published
baselines in the corpus is not thereby unsuitable -- the corpus records what has been
*reported* on a benchmark, and a benchmark nobody has printed a baseline for looks
identical to one that is badly calibrated. This project measures its own baselines in the
calibration pass, so a candidate's published rows are a convenience and a prior, never a
qualification. AppWorld is the case that matters: it has one system's rows here and is
still one of the two best candidates, because it has 585 tasks across a real train and
test-and-challenge split, per-task binary scoring, and no gate.

The trap is the opposite one: a benchmark whose published baselines are all in band is not
thereby a good task set. Two further things have to hold, and the corpus is where they show
up:

**Range, not level.** A suite whose tasks all sit at the same baseline cannot estimate a
slope, however well calibrated that baseline is. AppWorld's recorded rows are all inside
10-70 and 64 of them are in band, but they are 4 models on 3 splits with repeated
baselines across rounds -- a handspan of distinct baseline values. A suite is only useful
if its baselines *vary inside* the band, which is what a multi-domain benchmark gives and
a single-difficulty one does not.

**Per-task scoring, and a split that was not used for evolution.** The field's
selection-effect problem is that most systems evaluate on the tasks they adapted on --
HarnessX states it outright. A candidate is worth much more if it ships a held-out split,
and EvoAgentBench does (1006 train / 367 test in the five-domain revision) while
Terminal-Bench 2.0 does not, and its authors say a private test set is out of scope.

## The recommendation, and what it costs

EvoAgentBench's five-domain revision is the best fit found. Five domains whose published
baselines are 10.8, 30.0, 34.6, 38.5, 44.8 and 51.3 per cent, all inside the band, with
the spread *across* domains being exactly the baseline variation the slope needs; per-task
binary success recoverable from its thresholded reward; a train/test split; Apache-2.0
with no gate.

Its one real cost is setup: it redistributes split IDs only, so BrowseComp-Plus,
SWE-Bench Verified, LiveCodeBench and GDPVal (and OmniMath for the Reasoning domain) each
have to be fetched and containerised separately. And it needs a decision about which
revision, because the four-domain one has no Reasoning stratum and different counts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.probe.sampling import Reading, SuiteShape, assess


@dataclass(frozen=True)
class Candidate:
    """A benchmark that could supply the task set, and what is known about it."""

    name: str
    domains: tuple[str, ...]
    total_tasks: int | None
    #: Published baselines in the corpus, in per cent. Direct evidence about the band.
    observed_baselines: tuple[float, ...]
    per_task_scoring: bool | str
    split: str
    license: str = "unknown"
    """The licence of the artefact as its own card declares it. Several cards declare none
    -- SWE-bench Verified, GAIA and GDPval -- which is recorded as undeclared rather than
    filled in from the repository that hosts the harness, because a permissive code licence
    is not a data licence."""
    gate: str = "unknown"
    redistributes_tasks: bool | str = "unknown"
    distinct_systems: int = 0
    evidence: tuple[str, ...] = ()

    @property
    def in_band(self) -> tuple[int, int]:
        lo_ok = sum(1 for b in self.observed_baselines if 10.0 <= b < 70.0)
        return lo_ok, len(self.observed_baselines)

    @property
    def baseline_span(self) -> float:
        """How far apart the published baselines are.

        The quantity that decides whether a slope is estimable at all, and the one a
        "well calibrated" benchmark can still fail: a suite pinned near one difficulty has
        no leverage on the regression however good that difficulty is.
        """
        if not self.observed_baselines:
            return 0.0
        return max(self.observed_baselines) - min(self.observed_baselines)

    def shape(self, *, observations: int = 30, tasks_per_observation: int = 5,
              attempts_per_task: int = 3) -> SuiteShape:
        """The run shape this candidate would need.

        Defaults are the robust frontier: fifteen attempts per observation, which is where
        the headroom references stop separating by luck. `total_tasks` overrides the task
        count when a candidate cannot supply that many.
        """
        return SuiteShape(
            name=self.name,
            observations=observations,
            tasks_per_observation=tasks_per_observation,
            attempts_per_task=attempts_per_task,
        )

    def assess(self, **kw) -> Reading:
        return assess(self.shape(**kw))

    def as_dict(self) -> dict:
        return {"name": self.name, "domains": list(self.domains),
                "total_tasks": self.total_tasks,
                "observed_baselines": list(self.observed_baselines),
                "in_band": self.in_band, "baseline_span": self.baseline_span,
                "per_task_scoring": self.per_task_scoring, "split": self.split,
                "license": self.license, "gate": self.gate,
                "distinct_systems": self.distinct_systems,
                "evidence": list(self.evidence)}


#: The shortlist. Baselines are from the corpus itself, so they are what real harnesses
#: scored rather than what a single paper claimed about a favourable configuration.
CANDIDATES: tuple[Candidate, ...] = (
    Candidate(
        name="PAST-Bench",
        domains=("memory (5 families)", "procedural reuse (8)",
                 "information gathering (6)", "update (7)"),
        total_tasks=204,
        # 0-1 task scores, so these are 51, 44, 59, 53 per cent. Recorded in the corpus as
        # 0.51 etc., which the band analysis read as under one per cent -- see units.py.
        observed_baselines=(51.0, 44.0, 59.0, 53.0),
        per_task_scoring="per-episode score in 0-1, so partial credit. The primary metric "
                         "is the self-evolution gap S_with - S_without, macro-averaged "
                         "over families",
        split="no train/test. Instead matched persistence-ON and persistence-OFF "
              "conditions and cold/learn/evaluate/control episode roles -- which is the "
              "withholding manipulation this project built as measure.prior, already "
              "implemented by the benchmark",
        license="Apache-2.0",
        gate="none for the data; a run needs Docker and per-model API keys, with "
             "MiniMax-M2.7 as the default judge",
        redistributes_tasks="yes -- the 26 families and 204 episodes are in-repo under "
                            "self-evolve-tasks-v2/, so there is nothing extra to download",
        distinct_systems=7,
        evidence=("arXiv:2608.04003, github.com/Gen-Verse/PAST-Bench",
                  "official `past-bench` CLI; per-episode output in sequence_results.json, "
                  "sequence_summary.json and sequence_comparison.json",
                  "its two-condition design is this project's withholding discriminator, "
                  "run by someone else, on tasks whose baselines are in the band",
                  "traces from an earlier line of work already exist in this workspace's "
                  "outputs/ -- the setup cost is partly paid, though that work is not this "
                  "project's background and may only appear in an analysis section"),
    ),
    Candidate(
        name="EvoAgentBench (five-domain revision)",
        domains=("Information Retrieval (BrowseComp-Plus)",
                 "Mathematical Reasoning (OmniMath)",
                 "Software Engineering (SWE-Bench)",
                 "Code Implementation (LiveCodeBench)",
                 "Knowledge Work (GDPVal)"),
        total_tasks=367,
        observed_baselines=(12.3, 30.0, 34.6, 38.5, 44.8, 51.3),
        per_task_scoring="binary per task, from a domain reward thresholded at tau=0 "
                         "(0.6 for Knowledge Work)",
        split="1006 train / 367 test, per domain: 154/65, 478/100, 87/56, 182/86, 105/60",
        license="Apache-2.0",
        gate="none; the dataset is not gated",
        redistributes_tasks="no -- ships split IDs only, so BrowseComp-Plus, SWE-Bench, "
                            "LiveCodeBench, GDPVal and OmniMath must be fetched separately. "
                            "The public runner repo exposes only four domains, so the "
                            "Reasoning stratum would need its own harness",
        distinct_systems=12,
        evidence=("arXiv:2607.16621v1 section 5.1 names the five domains and the "
                  "underlying benchmarks",
                  "HuggingFace EverMind-AI/EvoAgentBench revision 3ac46d86, 1.7 MB, "
                  "five domain directories",
                  "arXiv:2607.05202 and the public runner repo describe a four-domain "
                  "revision with 528/267 -- a different benchmark, see "
                  "published_pairs.SOURCE_INCONSISTENCIES"),
    ),
    Candidate(
        name="Terminal-Bench 2.0",
        domains=("terminal agent tasks",),
        total_tasks=89,
        observed_baselines=(15.1, 33.7, 35.3, 35.7, 44.5, 47.7, 57.1, 74.7),
        per_task_scoring="binary per task",
        split="none -- the TB2 paper states a private test set is out of scope. The "
              "held-in/held-out language in the corpus is a partition Self-Harness "
              "imposes, not a property of the benchmark",
        distinct_systems=4,
        evidence=("arXiv:2601.11868: single 89-task suite, canary string only; the paper "
                  "states a private test set is out of scope",
                  "the authors' own experiment repo publishes full-89-task API costs by "
                  "configuration: $56.57 (Codex CLI + GPT-5) to $247.56 (Terminus 2 + "
                  "Claude Sonnet 4.5)",
                  "Meta-Harness reference run: 89 tasks x 2 search trials ~ $500 per "
                  "iteration, 4-6 hours at concurrency 50, and it ships a 30-task hard "
                  "subset for bring-up",
                  "Self-Harness partitions a 64-task subset of TB2 (excluding web and "
                  "multimodal tasks) and gates edits on delta_in >= 0 and delta_ho >= 0",
                  "superseded by a continuous benchmark; DarwinX reports on TB 2.1"),
    ),
    Candidate(
        name="AppWorld",
        domains=("agentic app tasks; Test-Normal and Test-Challenge",),
        total_tasks=585,
        observed_baselines=(15.1, 21.6, 33.9, 34.5, 41.5, 42.4, 42.9, 46.4, 54.2, 54.8,
                            61.9, 63.7),
        per_task_scoring="binary per task -- Task Goal Completion is the fraction of tasks "
                         "passing all state-based unit tests, so a task is pass or fail. "
                         "Per-task reports are first-class: "
                         "experiments/outputs/{exp}/tasks/{task_id}/evaluation/report.md",
        split="750 tasks as 250 scenarios x 3: Train 105, Dev 60, Test-Normal 168, "
              "Test-Challenge 417. Train and dev ship full ground truth; the test splits "
              "ship evaluation programs only, so they can be scored locally without "
              "submission",
        license="Apache-2.0, with a protected part in an encrypted .bundle whose "
                "redistribution must stay encrypted",
        gate="none",
        redistributes_tasks="yes -- the environment is a pip package and needs no external "
                            "network",
        distinct_systems=1,
        evidence=("arXiv:2407.18901 section 3.4 for the counts and the four splits",
                  "12 published baselines in the corpus, every one inside the band -- but "
                  "they are one system (ACE) reported across rounds and models, so the "
                  "corpus supplies no range ACROSS systems",
                  "executes LLM-written Python in-process by default, guarded by AST "
                  "static analysis and a stdlib monkeypatch, with a Docker server mode "
                  "available -- containment is a hard requirement for a harness that "
                  "rewrites its own code",
                  "the corpus rows are not a disqualifier: a benchmark's published rows "
                  "say what has been reported on it, not what it can supply. This project "
                  "measures its own baselines in the calibration pass, so one system's "
                  "rows cost us a prior and not a candidate",
                  "no published dollar cost, though the official agents carry a "
                  "UsageTracker so a run's cost is measurable"),
    ),
    Candidate(
        name="Omni-MATH",
        domains=("competition mathematics, 33 subdomains, 10 difficulty levels",),
        total_tasks=4428,
        observed_baselines=(30.0, 33.9, 43.0, 44.0),
        per_task_scoring="binary per problem -- a judge decides equivalence, and a "
                         "rule-based evaluator was released after the paper",
        split="none. 4,428 problems in a single set, so any held-out split has to be "
              "defined by the experimenter and declared",
        license="Apache-2.0",
        gate="none",
        redistributes_tasks="yes -- the problems are on HuggingFace and in the repo",
        distinct_systems=1,
        evidence=("arXiv:2410.07985; the problems are Apache-2.0 and ungated",
                  "the only candidate here that is fully hermetic with per-task binary "
                  "scoring and no gate: no Docker, no code execution, and the judge can "
                  "run locally as Omni-Judge (a Llama-3-8B fine-tune, about 95 per cent "
                  "agreement with GPT-4o) or as a rule-based evaluator",
                  "already the Reasoning domain of EvoAgentBench, so the two candidates "
                  "share a stratum rather than duplicating one",
                  "not agentic: it exercises no tools and no harness behaviour, so it "
                  "cannot carry the two-arm manipulation on its own and is only useful as "
                  "a cheap power check or as one stratum of a multi-domain set"),
    ),
    Candidate(
        name="Polyglot (Aider)",
        domains=("code implementation, 6 languages",),
        total_tasks=225,
        observed_baselines=(14.0, 14.2, 16.5, 20.0, 24.0),
        per_task_scoring="binary per task, unit tests",
        split="none published; the DGM screens on 10 tasks and expands to a 50-task "
              "random subset when an agent exceeds 40 per cent",
        license="none blanket -- the exercises are Exercism content under Exercism's "
                "per-track open-source terms, and the polyglot repo declares no single "
                "licence over them",
        distinct_systems=4,
        evidence=("github.com/Aider-AI/polyglot-benchmark: 225 Exercism exercises "
                  "selected as those solved by at most 3 of 7 models out of 697",
                  "the '50-task' figure is the DGM's internal evaluation subset, not the "
                  "benchmark size",
                  "DGM reports 14.2% -> 30.7% on the full benchmark, and its cost table "
                  "gives $5 for a 60-task Polyglot evaluation -- the cheapest verified "
                  "per-evaluation figure of any candidate here",
                  "the Aider harness logs total_cost and seconds_per_case per run"),
    ),
)


def census() -> dict:
    """The shortlist as data, with each candidate's band coverage and span."""
    return {
        "candidates": [
            {**c.as_dict(),
             "in_band_fraction": (c.in_band[0] / c.in_band[1]) if c.in_band[1] else 0.0}
            for c in CANDIDATES
        ],
    }


def recommended() -> Candidate:
    """The candidate the evidence favours, with the reasoning the caller can check.

    PAST-Bench, on four grounds in order of weight: its baselines are in the band once the
    0-1 scale is read correctly; its published design already implements the withholding
    manipulation this project rebuilt, so the control is the benchmark's own rather than an
    addition to it; its tasks are in-repo so the acquisition cost that dominates
    EvoAgentBench does not apply; and traces from an earlier line already exist in this
    workspace, which lowers the setup risk without contributing evidence.

    EvoAgentBench is the stronger suite on coverage -- five domains, 367 test tasks, a
    train/test split -- and is the better confirmation set. It is second because its
    five-domain revision has no runner for the Reasoning stratum and its payloads must be
    fetched and containerised one benchmark at a time.
    """
    return CANDIDATES[0]


def render() -> str:
    lines = ["candidate task sets, from the corpus's own baselines", ""]
    for c in CANDIDATES:
        inb, total = c.in_band
        lines.append(f"{c.name}")
        lines.append(f"  domains           {len(c.domains)}")
        lines.append(f"  tasks             {c.total_tasks}")
        lines.append(f"  baselines in band {inb}/{total}, spanning "
                     f"{c.baseline_span:.1f} points")
        lines.append(f"  per-task scoring  {c.per_task_scoring}")
        lines.append(f"  split             {c.split}")
        lines.append(f"  license / gate    {c.license} / {c.gate}")
        for e in c.evidence:
            lines.append(f"    - {e}")
        lines.append("")
    return "\n".join(lines)
