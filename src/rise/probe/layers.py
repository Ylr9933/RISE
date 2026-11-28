"""What is editable in each arm, and the ways a narrow arm could reach past it.

## The manipulation lands here or nowhere

`probe.design` says the two arms differ in "which layers of the harness are in the editable
directory". That sentence is the whole experiment and it is not yet a thing a runner can
enforce. This module is that thing: a path is tied to a layer, a layer is tied to an arm,
and the arms are checked to differ by nothing else.

The base harness is ours, which is what makes this tractable. Harbor resolves an agent by
import path (`--agent-import-path module.path:ClassName`), so the scaffold under test is a
class this project writes rather than a third-party CLI whose internals would have to be
reverse-engineered into layers. It needs `name`, `version`, `setup` and `run`, and it is
handed the task instruction, a container to act in, and a context to record usage into.

## The two layers

    PRODUCT     what the agent does on a task: the system prompt, the tool set, the
                control loop, the output parsing. Editable in both arms.
    GENERATOR   how the loop decides what to change next: the proposer's prompt, how the
                run's history is selected and summarised before the proposer sees it, and
                the strategy parameters. Editable only in the wider arm.

The deficit named in `probe.instantiation` lands on one file in GENERATOR -- the history
conditioning -- so that the ablation and the manipulation vary the same layer. An ablation
placed anywhere else would price a change to a layer the arms do not differ in, and the
recovery test would then be evidence about nothing.

## The hazard this module exists to name

**In the wider arm the proposer can rewrite the code that proposes.** That is the point of
the arm. But the same permission lets it try to rewrite the things that judge it, and the
tempting ones are all reachable from the same tree:

    the acceptance rule        rewrite it and every future edit is accepted
    the scoring                rewrite it and the score is not the platform's
    the editable-tree check    rewrite it and the arm is no longer narrower
    the history record         rewrite it and the track record reads well

So enforcement cannot live in anything the proposer can write. `FORBIDDEN` lists the paths
that must be outside the editable tree and `check` refuses a layout that puts any of them
inside it. This is not a hypothetical: the third entry is this module, and a design that
kept its own boundary check inside the editable tree would have a single point of failure
that the treatment can remove.

## Why the narrow arm still needs a real boundary

The control arm is denied GENERATOR, and "denied" has to mean denied rather than
discouraged. A denial that a determined proposer can walk around -- a relative path, a
symlink, an import of the generator module, a write into the runner's own directory --
produces an arm that is sometimes the treatment, which is worse than either arm alone
because the contrast is then diluted instead of absent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from rise.probe.design import ARMS, LAYER_ORDER
from rise.probe.instantiation import DEFICIT_TARGET


class Layer(str, Enum):
    """Which layer a path belongs to. `SCORING` is a layer so it can be named and denied."""

    PRODUCT = "product"
    GENERATOR = "generator"
    SCORING = "scoring"
    """The platform's. Never editable, in either arm -- this is what makes the score a
    held-fixed item rather than an intention."""

    RUNNER = "runner"
    """The runner: it applies diffs, enforces the tree, records history and decides
    acceptance. Never editable, because a treatment that can edit its own judge is not
    under test.

    Named `RUNNER` and not `HARNESS` because "the harness" already means the thing being
    evolved, and a layer name that collides with the object of study is the kind of
    ambiguity that ends up in a figure caption."""


@dataclass(frozen=True)
class Path:
    """One path in the layout, and the layer it belongs to."""

    path: str
    layer: Layer
    why: str


#: The layout the two arms are defined over. Concrete because a layer is only enforceable
#: if it is a set of paths: "the product layer" cannot be checked, `harness/agent.py`
#: can.
LAYOUT: tuple[Path, ...] = (
    # Pilot amendment: executable Python remains fixed until code edits can be reloaded and
    # isolated without letting a candidate rewrite the policy, scorer or boundary. The only
    # manipulated surface is the text the running agent/proposer demonstrably reads.
    Path("harness/agent.py", Layer.RUNNER,
         "Harbor agent implementation and policy identity are fixed outside the treatment"),
    Path("harness/prompt.md", Layer.PRODUCT,
         "the system prompt read from the candidate tree on every evaluation"),
    Path("harness/tools.py", Layer.RUNNER,
         "tool implementation stays fixed; candidate tool code is not loaded"),
    Path("harness/parse.py", Layer.RUNNER,
         "output parser stays fixed; candidate parser code is not loaded"),
    Path("proposer/propose.py", Layer.RUNNER,
         "search API client stays fixed; candidate Python code is not loaded"),
    Path("proposer/prompt.md", Layer.GENERATOR,
         "proposal instructions read from the candidate tree each round"),
    Path("proposer/history.py", Layer.RUNNER,
         "both history modes are fixed code; the editable switch selects between them"),
    Path("proposer/strategy.json", Layer.GENERATOR,
         "editable history-conditioning switch; non-manipulated knobs stay pinned"),
    Path("harness/scoring/", Layer.SCORING,
         "TB2's own tests, reached through Harbor; the platform's, never the method's"),
    Path("harness/runner/", Layer.RUNNER,
         "applies diffs, checks the editable tree, records the history and decides "
         "acceptance. Outside the tree because the treatment must not be able to edit "
         "its own judge"),
    Path("rise/probe/layers.py", Layer.RUNNER,
         "this module. The boundary check cannot be inside the boundary, or the treatment "
         "can remove the single thing that keeps the arms apart"),
    Path("rise/probe/instantiation.py", Layer.RUNNER,
         "the split, the attempt budget and the deficit definition -- all of them "
         "quantities the result depends on"),
)

#: Paths no arm may write, with what each would corrupt. Derived from the layout so the two
#: cannot drift, and stated separately because a reader needs the consequence and not just
#: the path.
FORBIDDEN_CONSEQUENCES: dict[str, str] = {
    "harness/scoring/": "the score would stop being the platform's, and the design lists "
                        "scoring as held fixed",
    "harness/runner/": "the acceptance rule and the tree check would be under the "
                       "treatment's control",
    "harness/agent.py": "the policy model and API client could be changed by the treatment",
    "harness/tools.py": "the executable tool implementation could be changed",
    "harness/parse.py": "the executable output parser could be changed",
    "proposer/propose.py": "the search API client could be changed",
    "proposer/history.py": "the fixed implementations of the two deficit modes could be changed",
    "rise/probe/layers.py": "the boundary check is this file; inside the boundary the "
                            "treatment can delete it",
    "rise/probe/instantiation.py": "the split and attempt budget would become editable, "
                                   "so the sample could be chosen after seeing results",
}


class Arm(str, Enum):
    PRODUCT_ONLY = "PRODUCT-only"
    PLUS_GENERATOR = "+GENERATOR"


def layer_of(path: str, layout: tuple[Path, ...] = LAYOUT) -> Layer | None:
    """The layer a path belongs to, longest prefix first.

    Longest-prefix rather than first-match because the layout contains both a directory and
    files under it, and a first-match rule would make the answer depend on tuple order.

    The layout is a parameter rather than a module lookup because a `Layout` built over a
    different set of paths must be checked against *its own* paths. Resolving against the
    module default instead is silent in the worst way: every check still returns an answer,
    and the answer is about a layout nobody asked about.
    """
    best: Path | None = None
    for entry in layout:
        if path == entry.path or path.startswith(entry.path.rstrip("/") + "/"):
            if best is None or len(entry.path) > len(best.path):
                best = entry
    return best.layer if best else None


def editable(arm: Arm, path: str, layout: tuple[Path, ...] = LAYOUT) -> bool:
    """Whether this arm may write this path, under this layout.

    An unknown path is not editable. The permissive default is the one that silently turns
    the control arm into the treatment: a file added to the tree that no layer claims would
    otherwise be writable by both arms, and nothing would say so.
    """
    layer = layer_of(path, layout)
    if layer is None:
        return False
    if layer in (Layer.SCORING, Layer.RUNNER):
        return False
    if layer is Layer.PRODUCT:
        return True
    return arm is Arm.PLUS_GENERATOR


def escape_routes(arm: Arm) -> list[str]:
    """The ways a narrow arm could reach the generator without a generator-layer path.

    Listed rather than only forbidden, because each is a *mechanism* and a mechanism needs a
    countermeasure: refusing the path is not enough if the path can be reached sideways.
    """
    if arm is Arm.PLUS_GENERATOR:
        return []
    return [
        "a relative path out of the editable root (../../proposer/strategy.json)",
        "a symlink created in an editable directory that points at the generator",
        "importing the generator module, which needs it on sys.path and writable is not "
        "required -- so denial must cover reachability and not only writability",
        "writing into the runner's working directory if it is inside the editable root",
        "editing a product-layer file that the runner imports, so that importing it has "
        "the generator edit as a side effect",
    ]


@dataclass
class Layout:
    """The layout as a checked object."""

    layout: tuple[Path, ...] = LAYOUT
    arms: tuple = ARMS
    caveats: list[str] = field(default_factory=list)

    def check(self, deficit_target: str | None = None) -> list[str]:
        """What is wrong with this layout. Empty means the manipulation is enforceable.

        The checks are about the three ways the experiment can be void without failing: the
        arms not differing where they are supposed to, differing somewhere they are not, and
        the deficit ablating a layer the arms agree about.

        `deficit_target` is checked when given because a layout can be perfectly
        self-consistent and still have a useless control: reclassifying one generator path
        as product leaves the arms differing only over the other three, which every
        arm-versus-arm check passes, while the ablation now prices a layer both arms can
        edit. A self-consistent layout is not the same as a layout that tests the claim.
        """
        problems: list[str] = []

        claimed: dict[str, str] = {}
        for entry in self.layout:
            if entry.path in claimed:
                problems.append(f"{entry.path} is claimed twice")
            claimed[entry.path] = entry.layer.value
            if not entry.why:
                problems.append(f"{entry.path} does not say why it is in its layer")

        # Scoring and the runner must be declared, not merely absent from the editable set:
        # an undeclared path is not editable, but a *missing declaration* would also mean
        # the score is not a named held-fixed item.
        layers = {entry.layer for entry in self.layout}
        for required in (Layer.SCORING, Layer.RUNNER, Layer.GENERATOR, Layer.PRODUCT):
            if required not in layers:
                problems.append(
                    f"no path is declared as {required.value}, so the layout does not "
                    "distinguish it and the arms cannot be checked to differ over it"
                )

        # The arms must differ over GENERATOR and agree everywhere else.
        for entry in self.layout:
            narrow = editable(Arm.PRODUCT_ONLY, entry.path, self.layout)
            wide = editable(Arm.PLUS_GENERATOR, entry.path, self.layout)
            if entry.layer is Layer.GENERATOR and (narrow or not wide):
                problems.append(
                    f"{entry.path} is a generator path but the arms treat it as "
                    f"PRODUCT-only={narrow}, +GENERATOR={wide}: the manipulation is not "
                    "this path"
                )
            if entry.layer is Layer.PRODUCT and not (narrow and wide):
                problems.append(
                    f"{entry.path} is a product path but is not editable in both arms, so "
                    "the narrow arm is not a working harness"
                )
            if entry.layer in (Layer.SCORING, Layer.RUNNER) and (narrow or wide):
                problems.append(
                    f"{entry.path} is {entry.layer.value} and must be editable in neither "
                    "arm"
                )

        for path, consequence in FORBIDDEN_CONSEQUENCES.items():
            if layer_of(path, self.layout) not in (Layer.SCORING, Layer.RUNNER):
                problems.append(
                    f"{path} would let the treatment change {consequence}"
                )
            if editable(Arm.PLUS_GENERATOR, path, self.layout):
                problems.append(
                    f"{path} is writable in the wider arm, so {consequence}"
                )

        if not any(entry.layer is Layer.GENERATOR for entry in self.layout):
            problems.append("no generator path: the wider arm has nothing extra to edit")

        if deficit_target is not None:
            target_layer = layer_of(deficit_target, self.layout)
            if target_layer is not Layer.GENERATOR:
                problems.append(
                    f"the deficit ablates {deficit_target}, which this layout calls "
                    f"{target_layer.value if target_layer else 'no layer'} rather than "
                    "generator -- so the control prices a layer the arms agree about and "
                    "the recovery test would be evidence about nothing"
                )

        problems.extend(self.caveats)
        return problems

    def differ_by(self) -> list[str]:
        """Exactly the paths the two arms differ over.

        Small, and it should be: the manipulation is the difference between these arms and
        every path in this list is a path the wider arm's result may be attributed to.
        """
        return [entry.path for entry in self.layout
                if editable(Arm.PLUS_GENERATOR, entry.path, self.layout)
                and not editable(Arm.PRODUCT_ONLY, entry.path, self.layout)]

    def as_dict(self) -> dict:
        return {
            "arms": [a.name for a in self.arms],
            "layers": {layer.value: [e.path for e in self.layout if e.layer is layer]
                       for layer in Layer},
            "layout_is_the_default": self.layout == LAYOUT,
            "arms_differ_by": self.differ_by(),
            "escape_routes_for_the_narrow_arm": escape_routes(Arm.PRODUCT_ONLY),
            "never_editable": sorted(FORBIDDEN_CONSEQUENCES),
            "problems": self.check(),
            "deficit_target": DEFICIT_TARGET,
        }


def render(layout: Layout | None = None) -> str:
    obj = layout or Layout()
    lines = ["what the arms differ over", ""]
    for layer in Layer:
        paths = [e.path for e in obj.layout if e.layer is layer]
        mark = {Layer.PRODUCT: "both arms", Layer.GENERATOR: "wider arm only",
                Layer.SCORING: "neither -- the platform's",
                Layer.RUNNER: "neither -- the judge"}[layer]
        lines.append(f"  {layer.value:10s} ({mark})")
        for p in paths:
            lines.append(f"      {p}")
    lines.append("")
    lines.append(f"  the arms differ by {len(obj.differ_by())} paths: "
                 f"{', '.join(obj.differ_by())}")
    lines.append("")
    lines.append("  routes out of the narrow arm that must be closed:")
    for route in escape_routes(Arm.PRODUCT_ONLY):
        lines.append(f"      - {route}")
    problems = obj.check(deficit_target=DEFICIT_TARGET)
    lines.append("")
    lines.append(f"  the deficit ablates {DEFICIT_TARGET}, which is "
                 f"{(layer_of(DEFICIT_TARGET, obj.layout) or Layer.PRODUCT).value}")
    lines.append("")
    if problems:
        lines.append("  problems:")
        for p in problems:
            lines.append(f"      ! {p}")
    else:
        lines.append("  no problems: the manipulation is enforceable as laid out")
    return "\n".join(lines)
