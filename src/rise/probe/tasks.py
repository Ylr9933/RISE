"""Probe tasks that separate context mechanisms by *which one can rescue them*.

## The design rule

A probe task is not chosen for being hard. It is chosen because a specific
mechanism is the thing that rescues it. The response matrix is then informative by
construction rather than by luck, and a task whose outcome does not move under any
mechanism is a filler task that costs a row of the matrix and contributes nothing.

Three mechanisms were available to separate (see ``moves.catalogue``):

    history_summary                  compress the middle, spend one model call
    oldest_turn_eviction             compress the middle, spend nothing
    (...)

and only two of them are implemented on the platform side, which is enough to
demonstrate the pattern: what matters is not how many mechanisms exist but whether
the tasks can tell them apart.

## What each family tests

The distinguishing property is **what the mechanism does to information**, not how
hard the task is:

``selective_recall``
    A fact appears once, early, and never again, and the question needs it
    verbatim. Dropping the middle loses it; replacing the middle with a summary
    keeps it if the summariser keeps facts. **Separates summary from eviction.**

``procedural_continuity``
    A command's exact output matters to a later step rather than to the final
    answer -- it is a *state* the agent must carry, not a fact it must quote.
    A summary can preserve the sentence that describes the state and still lose
    the state itself. **Separates summary from truncation**, and is the family
    where a lossy summary can be worse than dropping, because dropping is at
    least visible.

``volume_tolerance``
    The middle is large but almost entirely irrelevant, and the needed fact is at
    the very start. Both compressions keep the start; this family asks how much
    each can *discard*, so it separates them on cost rather than on outcome.

``late_binding``
    The fact arrives late and the question needs it; nothing needs to be
    recovered from the middle at all. **The control family.** A mechanism that
    changes the outcome here is not preserving information, it is perturbing the
    harness, and the response matrix would show that as a spurious axis.

## Why facts are spread across the history

The first version of these tasks planted all of a task's facts in one early block,
and the response matrix came out with **rank 1**: every mechanism either kept the
whole block or lost the whole block, so eviction and summarisation produced
identical columns and the analysis correctly reported one axis. That is not a bug
in the analysis, it is a defect in the tasks -- they never asked a question the two
mechanisms could answer differently.

The fix is positional. Facts are now planted in three zones -- head, middle, tail
-- and the mechanisms differ precisely in which zones they preserve:

    base            keeps every zone
    eviction        keeps head + tail, loses the middle
    summarisation   keeps head + tail + a digest of the middle

So the responses separate exactly when a task's facts straddle the middle. A task
whose facts are all in the head is kept by everyone; a task whose facts are all in
the middle is lost by everyone. **Only a task with facts on both sides of the
middle can tell the two mechanisms apart, and the matrix cannot be full rank
without them.**

## The two axes the first design collapsed

Planting facts in all three zones still produced a rank-1 matrix, and the reason is
worth stating because it generalises: the middle zone confounds **three** things.

    position    is the needed information in the part that gets compressed?
    content     is it the kind of thing a summary would keep?
    precision   does it need to survive verbatim, or is its gist enough?

Every task that put facts in the middle varied all three at once, so every
mechanism's response was the same single decision -- keep the middle or lose it.
Separating the mechanisms requires tasks that isolate one dimension at a time:

``selective_recall`` and ``volume_tolerance``
    middle facts whose *gist* is enough. A summary that keeps content succeeds;
    eviction fails. **Axis: is the middle's content retained at all?**

``verbatim_precision``
    a middle token that must come back character-for-character -- a hash, a
    delimiter, a flag. A narrative summary keeps the *topic* and loses the *value*,
    so summarisation fails where eviction also fails but for a different reason.
    **Axis: is verbatim form retained?**

``late_binding``
    nothing in the middle matters, so every mechanism succeeds. The control.

With those, a fact-preserving summary and a prose-only summary stop being the same
row, and the matrix has a rank worth computing rather than one axis of "middle".

## Why the histories are synthetic

The probe measures what a compression scheme *does to information*. That is
decidable from the conversation itself -- does the canary survive the transform --
and does not require a model to reason about the task. A model-backed version
would confound the mechanism's effect with the model's ability, so the response
here is computed from the transformed history and the harness is exercised
separately as an integration check.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Task:
    """One probe task: a history, the facts it depends on, and where they sit.

    ``facts`` is a *list* rather than a single canary, and this is the design
    decision that makes the matrix informative. With one planted string the
    outcome is boolean -- it survived or it did not -- and two mechanisms with any
    similarity produce identical columns, so no axis structure can be recovered
    even when it exists. Measuring the *fraction* of planted facts that survive
    gives each mechanism a graded response, which is what a response matrix needs
    in order to have a rank worth computing.
    """

    task_id: str
    family: str
    facts: tuple[str, ...]
    """Every string the task depends on. Survival of all of them is the response."""
    location: str
    """``"early"`` | ``"middle"`` | ``"late"`` -- where the facts sit."""
    question: str
    """What the harness is asked at the end. Kept simple on purpose: the probe
    measures information survival, not reasoning."""
    history: list[dict] = field(default_factory=list)
    ordered: tuple[str, ...] = ()
    """Tokens whose *sequence* matters, for the order invariant. Empty means the
    task cannot measure order and is not scored on it."""
    repeats: dict[str, int] = field(default_factory=dict)
    """Tokens expected to occur N times, for the multiplicity invariant."""
    notes: str = ""


def _filler(i: int, size: int = 420) -> str:
    """Bulk that carries no answer. Long enough to force compression, distinct
    enough that a summary cannot be accidental."""
    return (f"step {i}: inspected file chunk {i} and found nothing relevant; "
            + f"payload{i} " * (size // 12))


def _turn(i: int, text: str) -> list[dict]:
    return [
        {"role": "assistant", "content": f'{{"tool": "bash", "command": "cat part{i}"}}'},
        {"role": "user", "content": text},
    ]


#: Facts per zone. A task needs facts on both sides of the middle, or the two
#: mechanisms cannot be told apart -- see the module docstring.
ZONES = ("head", "middle", "tail")


def _plant(history: list[dict], n: int, config_facts: dict, filler_size: int = 420
           ) -> list[dict]:
    """Build a history with facts in the head, middle and tail.

    ``config_facts`` maps zone -> list of facts. The head is turn 0, the middle is
    the bulk of the turns, and the tail is the last two turns -- which is what
    ``keep_last`` preserves, so the zones line up with what the mechanisms do
    rather than with round numbers.
    """
    history.append({"role": "user",
                    "content": "config dump:\n" + "\n".join(config_facts.get("head", []))})
    for i in range(1, n):
        body = _filler(i, size=filler_size)
        if i == n // 2:
            body = "\n".join(config_facts.get("middle", [])) + "\n" + body
        history += _turn(i, body)
    if config_facts.get("tail"):
        history += _turn(n, "\n".join(config_facts["tail"]))
    return history


def selective_recall(n: int = 12) -> Task:
    """Facts in all three zones, so the mechanisms' coverage differences show."""
    head = ("CONFIG_A=vAq7",)
    middle = ("CONFIG_B=vBq14", "CONFIG_C=vCq21")
    tail = ("CONFIG_D=vDq28",)
    facts = head + middle + tail
    history = [{"role": "system", "content": "You are an agent."}]
    history.append({"role": "user", "content": '{"goal": "report every config value"}'})
    _plant(history, n, {"head": head, "middle": middle, "tail": tail})
    return Task(
        task_id="selective_recall", family="selective_recall", facts=facts,
        location="head+middle+tail",
        ordered=("CONFIG_A=vAq7", "CONFIG_B=vBq14", "CONFIG_C=vCq21", "CONFIG_D=vDq28"),
        question="List every CONFIG_* value.",
        history=history,
        notes="Two facts sit in the middle: eviction loses them, a good summary keeps them.",
    )


def procedural_continuity(n: int = 12) -> Task:
    """A result that is *state*, not a quotable fact.

    The later step needs the exact exit status and the file it produced. A summary
    can say "the build succeeded" and still lose which artifact was written.
    """
    build = lambda tag, code: f"artifact=/tmp/build-{tag}/out.bin exit={code}"
    head = (build("9f2c", 3),)
    middle = (build("41ab", 0), build("77de", 2))
    tail = (build("c0fe", 1),)
    facts = head + middle + tail
    history = [{"role": "system", "content": "You are an agent."}]
    history.append({"role": "user", "content": '{"goal": "reuse the last build artifact"}'})
    _plant(history, n, {"head": head, "middle": middle, "tail": tail})
    return Task(
        task_id="procedural_continuity", family="procedural_continuity", facts=facts,
        location="head+middle+tail",
        ordered=facts,
        repeats={f: 1 for f in facts},
        question="Which artifact path and exit code did each build produce?",
        history=history,
        notes="State rather than prose: a narrative summary keeps 'it built' and "
              "loses which artifact.",
    )


def volume_tolerance(n: int = 24) -> Task:
    """A large irrelevant middle; the fact is at the very start.

    Both compressions keep the head, so this family separates them on what they
    can discard rather than on whether they keep the answer.
    """
    head = ("LIMIT_SOFT=4096",)
    middle = ("LIMIT_HARD=8192", "LIMIT_STACK=2048")
    tail = ("LIMIT_FILE=16384",)
    facts = head + middle + tail
    history = [{"role": "system", "content": "You are an agent."}]
    history.append({"role": "user", "content": '{"goal": "apply every limit"}'})
    _plant(history, n, {"head": head, "middle": middle, "tail": tail}, filler_size=900)
    return Task(
        task_id="volume_tolerance", family="volume_tolerance", facts=facts,
        location="head+middle+tail",
        ordered=facts,
        question="List every LIMIT_* value.",
        history=history,
        notes="A large irrelevant middle: separates the compressions on what they "
              "can discard rather than on whether they keep the answer.",
    )


def late_binding(n: int = 12) -> Task:
    """The control: nothing must be recovered from the middle.

    The needed fact is in the final turn. Any mechanism that changes the outcome
    here is perturbing the harness rather than preserving information, and that
    shows up as an axis with no mechanism behind it.
    """
    facts = tuple(f"RESULT_{k}={881 + i}" for i, k in enumerate("WXYZ"))
    history = [{"role": "system", "content": "You are an agent."}]
    history.append({"role": "user", "content": '{"goal": "report the final results"}'})
    for i in range(n):
        history += _turn(i, _filler(i))
    history += _turn(n, "final computation:\n" + "\n".join(facts))
    return Task(
        task_id="late_binding", family="late_binding", facts=facts,
        location="tail_only",
        ordered=facts,
        question="List every RESULT_* value.",
        history=history,
        notes="Control family: everything is in the tail, so every mechanism keeps "
              "it. A mechanism that moves this family is perturbing the harness, "
              "not preserving information.",
    )


def verbatim_precision(n: int = 12) -> Task:
    """A middle token that must survive character-for-character.

    A hash or a delimiter cannot be summarised: a narrative keeps the topic
    ("checked the checksum") and loses the value. This is the family that separates
    a summariser's *content* from its *fidelity*, which every other family
    confounds.
    """
    head = ("CHECKSUM_HEAD=a1b2c3d4e5f6",)
    middle = ("CHECKSUM_MID=9f8e7d6c5b4a",)
    tail = ("CHECKSUM_TAIL=0123456789ab",)
    facts = head + middle + tail
    history = [{"role": "system", "content": "You are an agent."}]
    history.append({"role": "user", "content": '{"goal": "verify every checksum"}'})
    _plant(history, n, {"head": head, "middle": middle, "tail": tail})
    return Task(
        task_id="verbatim_precision", family="verbatim_precision", facts=facts,
        location="head+middle+tail",
        ordered=facts,
        repeats={head[0]: 1, middle[0]: 1},
        question="State every CHECKSUM_* value exactly.",
        history=history,
        notes="A gist-level summary cannot carry a hex string; the value must "
              "survive verbatim.",
    )


def order_reconstruction(n: int = 12) -> Task:
    """Reproduce the last few commands, in order, verbatim.

    The family that makes the two strategies a genuine trade rather than two points
    on one line. Eviction keeps the tail *as it was*, so the commands are still
    there in order. A summary replaces the middle with prose and reorders what
    survives, so the sequence is gone even though the topic survives. Here
    summarisation is **worse than eviction**, which no fidelity argument can
    predict -- the two are not variants of one thing.
    """
    tail = ("RUN_SEQ_1=make deps", "RUN_SEQ_2=make build", "RUN_SEQ_3=make test")
    facts = tail
    history = [{"role": "system", "content": "You are an agent."}]
    history.append({"role": "user", "content": '{"goal": "reproduce the last commands"}'})
    for i in range(n):
        history += _turn(i, _filler(i))
    history += _turn(n, "\n".join(tail))
    return Task(
        task_id="order_reconstruction", family="order_reconstruction", facts=facts,
        location="tail_only",
        ordered=tail,
        repeats={tail[0]: 2, tail[1]: 1},
        question="Which commands ran last, and in what order?",
        history=history,
        notes="Verbatim ordered tail. Eviction keeps it in order; a summary reorders "
              "what it keeps, so summarisation can be worse than dropping rather "
              "than merely lossier.",
    )


FAMILIES = {
    "order_reconstruction": order_reconstruction,
    "selective_recall": selective_recall,
    "procedural_continuity": procedural_continuity,
    "volume_tolerance": volume_tolerance,
    "verbatim_precision": verbatim_precision,
    "late_binding": late_binding,
}


def build_all(n: int = 12) -> list[Task]:
    return [factory(n) for factory in FAMILIES.values()]


def facts_retained(history: list[dict], facts: tuple[str, ...]) -> float:
    """Fraction of the task's facts still present after a transform.

    Deliberately the weakest useful measurement: it does not ask whether a model
    could *use* the surviving text, only whether the information is still there.
    Anything stronger would fold model capability into a measurement of the
    compression scheme, and the two would then be inseparable in the matrix.

    The fraction rather than a boolean is what gives a mechanism a graded response.
    A boolean would make any two mechanisms with similar behaviour produce
    identical columns, hiding structure that a rank computation could otherwise
    recover -- which is the failure mode this whole module exists to avoid.
    """
    if not facts:
        return 0.0
    blob = "\n".join(m.get("content", "") for m in history)
    return sum(1 for f in facts if f in blob) / len(facts)
