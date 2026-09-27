"""The pre-registered design bound to a machine: model, task set, split, conditions, cost.

## Why this is a separate artifact from `probe.design`

`probe.design` is the part that must not change once a run starts: the arms, the held-fixed
quantities, the decision rules. This module is the part that *must* be machine-specific --
which endpoint, which model, which tasks, which split, how many observations -- and keeping
them apart is what lets the design stay fixed while the instantiation is corrected.

It also carries the one thing the design left open: the RRSI reproduction's own reported
result that methods separate out of distribution and not in distribution. If that holds
here, a run with no held-out split measures nothing, so the split is part of the
instantiation rather than an afterthought.

## The task set, and why this one

Terminal-Bench 2.1, 89 containerised tasks, reachable through Harbor with a local registry
pinned to the TB2.1 fixes. It is chosen over the alternatives on three properties that the
design needs and one that it does not:

    binary per task        the scoring the band and sampling arithmetic both assume
    containerised          a task's environment is a container, so the score is the
                           platform's and never the method's -- a held-fixed item
    already installed      the registry and the Harbor build exist on this machine
    no held-out split      TB2's authors state a private test set is out of scope, so the
                           split is imposed here and must be declared as imposed

The 89 tasks are split into a held-in part that evolution may see and a held-out part it
may not. Self-Harness partitioned a 64-task subset of the same benchmark for the same
reason; this design uses every task and a simple split instead, because dropping tasks
costs the baseline range that the headroom rung needs.

## The model

`gpt-6-luna` on the `coding.tu-zi.com` endpoint, which is the route this machine has and
which was measured to satisfy the three hard requirements a proposer has: it accepts a
long prompt, it emits parseable JSON, and it does not need Anthropic's cache-control
extension. The frozen policy is `deepseek-flash`, held separate from the search role so a
change in proposer cannot be confused with a change in the agent under test.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rise.probe.power import GATE_PHASE, FACTORIAL, Deficit, PowerReport, RepairDepth
from rise.probe.sampling import SuiteShape, assess, rollout_budget

#: Environment variables the runner reads. Named for this project so an un-migrated
#: upstream run cannot be silently redirected onto a different endpoint, which is the
#: failure that motivates a prefix rather than a reuse of someone else's variables.
SEARCH_MODEL_ENV = "RISE_SEARCH_MODEL"
SEARCH_BASE_URL_ENV = "RISE_SEARCH_BASE_URL"
SEARCH_API_KEY_ENV = "RISE_SEARCH_API_KEY"

#: The search role and the frozen policy, held apart on purpose: if the same model both
#: proposes edits and executes tasks, a gain cannot be attributed to the proposal mechanism
#: rather than to the policy's own variance.
SEARCH_MODEL = "gpt-6-luna"
SEARCH_BASE_URL = "https://coding.tu-zi.com/v1"
FROZEN_POLICY = "deepseek-flash"

#: The suite. 89 tasks, and the local registry that exposes it without a git fetch.
SUITE = "terminal-bench"
SUITE_VERSION = "2.1"
TB2_TASKS = 89
REGISTRY = "tools/rrsi/tb21_registry.json"
REGISTRY_PIN = "7131e4375048a0e408a8fb404b5f499d726b695b"

#: The pool the split is drawn from. Not the 89 tasks on their own: `probe.pool` shows a
#: single 89-task suite requires 56 per cent of its tasks to be placeable, and the
#: effective-band finding says not to assume that. With AppWorld's test splits the
#: requirement falls to 7.4 per cent, and AppWorld also ships a real train and
#: test-and-challenge split that Terminal-Bench does not.
#:
#: Read from `probe.pool` rather than retyped, so a change to the pool analysis cannot leave
#: this module planning a run against a pool the analysis has rejected. It did, before this:
#: `n_tasks` was the literal 89 while `gaps` was already reporting that 89 was too shallow.
def _pool_tasks() -> int:
    from rise.probe.pool import recommend

    return recommend().tasks


N_TASKS = _pool_tasks()

#: Held-in versus held-out. The split is imposed because the benchmark ships none, and the
#: held-out size is set to the smallest count `sampling` says can be read at this attempt
#: budget -- a bigger held-in half buys evolution less than it costs the rung that reads
#: the result.
HELD_OUT_TASKS = 30
HELD_IN_TASKS = N_TASKS - HELD_OUT_TASKS

#: Rounds of the evolution loop. Five is the efficacy floor from `probe.calibration`.
ROUNDS = 5

#: The placeable fraction of a pool a split of this size requires, given that `selection`
#: keeps only tasks whose interval fits inside the band and the effective band is roughly
#: 20-60 per cent rather than the nominal 10-70. A pool that misses this holds only if its
#: tasks happen to cluster in the placeable middle, which is a property of the benchmark and
#: not of the design.
REQUIRED_PLACEABLE_FRACTION = (HELD_OUT_TASKS + 20) / N_TASKS

#: The path the deficit ablates, and the value it writes. Declared here rather than inferred
#: from the deficit's prose so that `probe.layers` can check it is a generator-layer path: the
#: ablation and the manipulation must vary the same layer, or the recovery test prices a
#: change to a layer the arms do not differ over.
#:
#: The target is the strategy switch rather than the conditioning module, and that choice is
#: the depth constraint taken seriously. Both conditioning behaviours live in
#: `proposer/history.py`, so the ablation is a one-token edit that selects genuinely
#: different behaviour instead of a deletion. A deletion would cost more, and it would also
#: make a failure to recover ambiguous between the pipeline having no sensitivity and a
#: degraded proposer being unable to rebuild its own history module -- which says nothing
#: about an intact system. What the control licenses is therefore a claim about whether a
#: generator-level edit propagates at all, not about how much the generator is worth, and
#: that is the honest limit of it.
DEFICIT_TARGET = "proposer/strategy.json"
DEFICIT_SWITCH = ("history_conditioning", "adaptive", "fixed_recipe")

#: Upper bound on attempts per task, so the solver terminates rather than searching for a
#: budget the machine cannot pay. Sixteen is where a thirty-task reading first separates
#: robustly, so a suite needing more than this has too few tasks rather than too few
#: attempts and the honest answer is a different suite.
MAX_ATTEMPTS = 24


@dataclass(frozen=True)
class Instantiation:
    """The design as a specific run, with the gaps a run would otherwise discover."""

    suite: str = SUITE
    suite_version: str = SUITE_VERSION
    n_tasks: int = N_TASKS
    held_in: int = HELD_IN_TASKS
    held_out: int = HELD_OUT_TASKS
    search_model: str = SEARCH_MODEL
    frozen_policy: str = FROZEN_POLICY
    rounds: int = ROUNDS
    deficit: Deficit = field(
        default_factory=lambda: Deficit(
            name="generator_history_ablation",
            what=(
                "the proposal mechanism's history conditioning switched from adaptive to a "
                "fixed recipe, so it stops reading the run's own record of what was tried "
                "and what happened and works through a standing list of moves instead. "
                "Both behaviours are implemented in proposer/history.py, so the repair is "
                "the same one-token edit back -- which is what keeps a failure to recover a "
                "statement about whether a generator-level edit propagates rather than about "
                "whether a degraded proposer could rebuild its own history module"
            ),
            reachable_back=True,
            depth=RepairDepth.SHALLOW,
        )
    )

    def shape(self, *, attempts_per_task: int, tasks_per_observation: int = 1,
              observation_pool: str = "held_out") -> SuiteShape:
        """The reading shape of one half of the split.

        One task per observation by default, because the held-out half is the thing whose
        fit is being read and grouping is only needed when a single task's attempts cannot
        reach the required spread. Whether grouping is needed is answered by `assess`, not
        by preference.
        """
        pool = self.held_out if observation_pool == "held_out" else self.held_in
        return SuiteShape(
            name=f"{self.suite} {observation_pool}",
            observations=pool // tasks_per_observation,
            tasks_per_observation=tasks_per_observation,
            attempts_per_task=attempts_per_task,
        )

    def reading(self, *, attempts_per_task: int, tasks_per_observation: int = 1):
        return assess(self.shape(attempts_per_task=attempts_per_task,
                                tasks_per_observation=tasks_per_observation))

    def budget(self, *, attempts_per_task: int, tasks_per_observation: int = 1,
               price_per_rollout: float | None = None) -> dict:
        """Rollouts for the whole factorial, not for one evaluation of it."""
        return rollout_budget(self.shape(attempts_per_task=attempts_per_task,
                                         tasks_per_observation=tasks_per_observation),
                              conditions=len(FACTORIAL), rounds=self.rounds,
                              price_per_rollout=price_per_rollout)

    def solve_attempts(self, *, tasks_per_observation: int = 1,
                       max_attempts: int = MAX_ATTEMPTS) -> tuple[int, str]:
        """The attempts per task the held-out half needs, and what happened if none works.

        Solved rather than chosen, because the binding constraint is arithmetic: one binary
        task at k attempts has a spread of about 70/sqrt(k) points, and the references stop
        separating by luck only below roughly 18. On 30 held-out tasks that needs k=16,
        which is expensive and is the real price of a 89-task benchmark with no split.

        Grouping is not an escape here and the solver checks rather than assumes it: any
        grouping divides the observation count, and below about 30 observations the
        references overlap however many attempts each observation gets.
        """
        for k in range(1, max_attempts + 1):
            reading = self.reading(attempts_per_task=k,
                                   tasks_per_observation=tasks_per_observation)
            if reading.verdict == "readable":
                return k, (f"{k} attempts per task: spread "
                           f"{reading.shape.residual_spread:.1f} points at "
                           f"{reading.shape.observations} observations, separating on "
                           f"{reading.seeds_separated}/{reading.seeds_tried} seeds")
        best = self.reading(attempts_per_task=max_attempts,
                            tasks_per_observation=tasks_per_observation)
        return 0, (
            f"no attempt budget up to {max_attempts} makes the held-out half readable at "
            f"{tasks_per_observation} task(s) per observation "
            f"(best spread {best.shape.residual_spread:.1f}, verdict {best.verdict}). The "
            "cause is the task count and not the attempts, so the response is a suite with "
            "more tasks rather than a larger budget"
        )

    def plan(self, *, tasks_per_observation: int = 1) -> dict:
        """The run this instantiation implies, with its attempt count derived.

        Assembled in one place so a reader can see the whole commitment before any of it is
        paid for: the attempts, the rollouts per evaluation, and the rollouts for the whole
        factorial with the phase structure that can halve it.
        """
        attempts, why = self.solve_attempts(tasks_per_observation=tasks_per_observation)
        out = {"attempts_per_task": attempts, "why": why, **self.as_dict()}
        if attempts:
            budget = self.budget(attempts_per_task=attempts,
                                 tasks_per_observation=tasks_per_observation)
            out["rollouts_per_evaluation"] = budget["rollouts_per_evaluation"]
            out["rollouts_whole_run"] = budget["total_rollouts"]
            # Phase one is every condition in the gate phase, each of which runs the full
            # number of rounds -- not two evaluations. Getting this wrong understates the
            # cost the gate decision turns on by a factor of the round count.
            phase_one = sum(1 for c in FACTORIAL if c.phase == GATE_PHASE)
            out["conditions_in_phase_one"] = phase_one
            out["rollouts_if_gate_closes"] = (
                budget["rollouts_per_evaluation"] * phase_one * self.rounds)
        return out

    def gaps(self) -> list[str]:
        """What would stop this instantiation from answering the question.

        Reports rather than raises, and includes the two items a run discovers late: that
        the split is imposed rather than shipped, and that the held-out half may be too
        small at the attempt budget the platform can afford.
        """
        problems: list[str] = []
        if self.held_in + self.held_out != self.n_tasks:
            problems.append(
                f"the split is {self.held_in}+{self.held_out} against {self.n_tasks} "
                "tasks, so tasks are either double-counted or dropped"
            )
        if self.held_in < 20:
            problems.append(
                f"only {self.held_in} held-in tasks: the evolution loop cannot be given a "
                "set so small without overfitting it inside the run"
            )
        if not self.deficit.usable:
            problems.append(f"the deficit is not a fair test: "
                            f"{self.deficit.why_unusable()}")
        needed = self.held_out + 20
        problems.append(
            f"the split needs {needed} placeable tasks ({self.held_out} held-out plus 20 "
            f"held-in) out of a {self.n_tasks}-task pool, so "
            f"{REQUIRED_PLACEABLE_FRACTION:.1%} of it must land in the placeable middle of "
            "the band. `selection` shows the effective band is roughly 20-60 per cent, not "
            "the nominal 10-70, because a task near an edge cannot be shown to be inside it "
            "at any affordable attempt count -- so this holds only if the pool's tasks "
            "cluster mid-band, which is a property of the sources and not of the design. If "
            f"the calibration pass returns fewer than {needed}, the response is a further "
            "task source rather than a bigger budget"
        )
        problems.append(
            f"{self.suite} ships no held-out split -- its authors state a private test set "
            "is out of scope -- so the "
            f"{self.held_in}/{self.held_out} partition is imposed here and must be "
            "declared as imposed rather than presented as the benchmark's"
        )
        return problems

    def as_dict(self) -> dict:
        return {"suite": self.suite, "suite_version": self.suite_version,
                "n_tasks": self.n_tasks, "held_in": self.held_in,
                "held_out": self.held_out, "search_model": self.search_model,
                "frozen_policy": self.frozen_policy, "rounds": self.rounds,
                "registry": REGISTRY, "registry_pin": REGISTRY_PIN,
                "deficit": self.deficit.name,
                "deficit_depth": self.deficit.depth.value,
                "env": {"model": SEARCH_MODEL_ENV, "base_url": SEARCH_BASE_URL_ENV,
                        "api_key": SEARCH_API_KEY_ENV},
                "gaps": self.gaps()}


def probe_plan() -> dict:
    """The readiness checks that must pass before any run, cheapest first.

    Ordered so a failure costs minutes rather than days, and each entry names what it
    settles. A key that does not work, an endpoint that has stopped serving the model, or a
    registry that cannot be read are all things that would otherwise be discovered after a
    batch had been scheduled.
    """
    return {
        "checks": [
            {"order": 1, "what": f"{SEARCH_API_KEY_ENV} is set and non-empty",
             "settles": "nothing can run without a credential, and an empty variable "
                        "fails at the first request rather than at startup"},
            {"order": 2, "what": f"{SEARCH_BASE_URL} lists {SEARCH_MODEL}",
             "settles": "the endpoint still serves the model, which stops being true "
                        "without notice on a shared gateway"},
            {"order": 3, "what": f"one {SEARCH_MODEL} completion at max_tokens 20000 "
                                 "returns parseable JSON",
             "settles": "the proposer contract -- a long prompt, a large budget and a "
                        "parseable object -- before a loop depends on it"},
            {"order": 4, "what": f"{REGISTRY} lists {SUITE}@{SUITE_VERSION} with "
                                 f"{N_TASKS} tasks",
             "settles": "the task set is reachable without a git fetch, which this machine "
                        "has failed at before"},
            {"order": 5, "what": "one TB2.1 task runs end to end in a container",
             "settles": "Docker, the task image and the scorer, which is the step that "
                        "costs hours when it is wrong"},
        ],
    }


def render(instantiation: Instantiation | None = None) -> str:
    inst = instantiation or Instantiation()
    lines = ["the design as a run", ""]
    lines.append(f"  suite           {inst.suite} @ {inst.suite_version}, "
                 f"{inst.n_tasks} tasks")
    lines.append(f"  split           {inst.held_in} held-in / {inst.held_out} held-out "
                 "(imposed, see gaps)")
    lines.append(f"  search model    {inst.search_model} via {SEARCH_BASE_URL}")
    lines.append(f"  frozen policy   {inst.frozen_policy}")
    lines.append(f"  rounds          {inst.rounds}")
    lines.append(f"  deficit         {inst.deficit.name} "
                 f"({inst.deficit.depth.value} repair)")
    lines.append("")
    lines.append("  gaps and declarations:")
    for gap in inst.gaps():
        lines.append(f"    - {gap}")
    attempts, why = inst.solve_attempts()
    lines.append("")
    lines.append(f"  attempts        {why}")
    if attempts:
        budget = inst.budget(attempts_per_task=attempts)
        lines.append(f"  rollouts        {budget['rollouts_per_evaluation']} per evaluation, "
                     f"{budget['total_rollouts']} for the whole factorial")
        phase_one = sum(1 for c in FACTORIAL if c.phase == GATE_PHASE)
        lines.append(f"                  {budget['rollouts_per_evaluation'] * phase_one * inst.rounds}"
                     f" if the phase-one gate closes the design ({phase_one} conditions x "
                     f"{inst.rounds} rounds)")
    lines.append("")
    lines.append("  readiness, cheapest first:")
    for check in probe_plan()["checks"]:
        lines.append(f"    {check['order']}. {check['what']}")
    return "\n".join(lines)
