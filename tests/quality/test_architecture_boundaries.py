from __future__ import annotations

import re

import ast
from pathlib import Path

from _paths import REPOSITORY_ROOT

ROOT = REPOSITORY_ROOT
PACKAGE = ROOT / "src" / "rsimem"
def _module_name(path: Path) -> str:
    relative = path.relative_to(PACKAGE).with_suffix("")
    return ".".join(("rsimem", *relative.parts))


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    package = _module_name(path).rsplit(".", 1)[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")[: len(package.split(".")) - node.level + 1]
                if node.module:
                    parts.extend(node.module.split("."))
                names.add(".".join(parts))
            elif node.module:
                names.add(node.module)
    return names


def test_package_code_does_not_import_repository_experiments() -> None:
    offenders = []
    for path in PACKAGE.rglob("*.py"):
        if any(name in {"__pycache__"} for name in path.parts):
            continue
        if path.parent == PACKAGE / "cli":
            continue
        if any(name == "experiments" or name.startswith("experiments.") for name in _imports(path)):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_stage_one_boundary_packages_exist() -> None:
    for name in ("hosts", "benchmarks", "evaluation", "cli"):
        assert (PACKAGE / name / "__init__.py").is_file()
    assert (ROOT / "experiments" / "README.md").is_file()


def test_memory_systems_are_organised_by_system_not_by_memory_kind() -> None:
    """Memory kind is capability data, never a directory.

    ``semantic``/``episodic``/``procedural`` are exactly two things: keys the
    backend registry routes on, and fields of a ``MemorySystemCapability``.  A
    directory per kind would make kind the organising principle again -- the
    taxonomy the project retired -- so the layout is asserted, not just imports.
    """
    from rsimem.memory.contracts import MemoryKind
    from rsimem.memory_systems.registry import HERMES_NATIVE_CAPABILITY, STATIC_WRITEBACK_CAPABILITY

    for relative in (
        "memory_systems/registry.py",
        "memory_systems/static_writeback/__init__.py",
        "memory_systems/hermes_native/__init__.py",
        "memory_systems/hermes_native/backends.py",
        "memory_systems/adamem/adapter.py",
    ):
        assert (PACKAGE / relative).is_file()
    for kind_directory in ("semantic", "episodic", "procedural"):
        assert not (PACKAGE / "memory_systems" / kind_directory).exists(), (
            f"memory_systems/{kind_directory}/ reintroduces memory kind as an "
            "organising principle; declare it as capability data instead"
        )
    assert STATIC_WRITEBACK_CAPABILITY.memory_kinds == (MemoryKind.SEMANTIC,)
    assert HERMES_NATIVE_CAPABILITY.supports(MemoryKind.SEMANTIC)
    assert HERMES_NATIVE_CAPABILITY.supports(MemoryKind.EPISODIC)
    assert HERMES_NATIVE_CAPABILITY.supports(MemoryKind.PROCEDURAL)


def test_domain_code_does_not_import_integration_or_cli_packages() -> None:
    forbidden_prefixes = (
        "rsimem.hosts",
        "rsimem.benchmarks",
        "rsimem.cli",
    )
    offenders = []
    # memory_systems holds the concrete methods and backends; it must obey the
    # same direction as the domain layer, which is why the channel
    # vocabulary lives in memory/ rather than in the benchmark adapter.
    for scope in ("memory", "lifecycle", "memory_systems"):
        for path in (PACKAGE / scope).rglob("*.py"):
            imports = _imports(path)
            forbidden = sorted(
                name for name in imports
                if name.startswith(forbidden_prefixes)
            )
            if forbidden:
                offenders.append(f"{path.relative_to(ROOT)}: {forbidden}")
    assert offenders == []


def test_active_experiment_modules_are_canonical() -> None:
    from experiments.adamem.adamem_experiment import AdaMemCondition
    from experiments.base_memory.base_memory_experiment import BaseMemoryCondition

    assert AdaMemCondition.__module__ == "experiments.adamem.adamem_experiment"
    assert BaseMemoryCondition.__module__ == "experiments.base_memory.base_memory_experiment"


def test_host_and_benchmark_code_do_not_import_experiment_protocols() -> None:
    offenders = []
    for scope in (PACKAGE / "hosts", PACKAGE / "benchmarks"):
        for path in scope.rglob("*.py"):
            imported = _imports(path)
            if any(name == "experiments" or name.startswith("experiments.") for name in imported):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_evaluation_code_does_not_import_memory_mutation_or_execution() -> None:
    forbidden_prefixes = (
        "rsimem.memory.executor",
        "rsimem.memory.live_writeback",
        "rsimem.memory.runtime",
        "rsimem.memory.semantic_loop",
    )
    offenders = []
    for path in (PACKAGE / "evaluation").rglob("*.py"):
        imported = _imports(path)
        forbidden = sorted(name for name in imported if name.startswith(forbidden_prefixes))
        if forbidden:
            offenders.append(f"{path.relative_to(ROOT)}: {forbidden}")
    assert offenders == []


def test_contract_layers_do_not_import_launch_or_analysis_layers() -> None:
    forbidden_prefixes = (
        "experiments",
        "rsimem.cli",
        "rsimem.evaluation",
        "rsimem.hosts",
        "rsimem.benchmarks",
    )
    contract_paths = (
        PACKAGE / "memory" / "contracts.py",
        PACKAGE / "memory" / "surface_policy.py",
        PACKAGE / "memory" / "hook_contract.py",
        PACKAGE / "lifecycle" / "contracts.py",
    )
    offenders = []
    for path in contract_paths:
        imported = _imports(path)
        forbidden = sorted(name for name in imported if name.startswith(forbidden_prefixes))
        if forbidden:
            offenders.append(f"{path.relative_to(ROOT)}: {forbidden}")
    assert offenders == []


#: Files allowed to import across the host/benchmark boundary, with the reason.
#: A pair bridge is the one place that legitimately knows a concrete host *and* a
#: concrete benchmark; anywhere else the same import inverts the layering.  Adding an
#: entry is exactly the conscious decision this list exists to force.
PAIR_GLUE = {
    "src/rsimem/hosts/hermes/hermes_past_bridge.py": "hermes x PAST run loop",
    "src/rsimem/hosts/hermes/hermes_tau2_toolset.py": "hermes x tau2 tool port",
    "src/rsimem/hosts/hermes/hermes_tau2_agent.py": "hermes x tau2 agent binding",
}


def test_hosts_and_benchmarks_meet_only_in_registered_pair_glue() -> None:
    offenders = []
    for path in (PACKAGE / "hosts").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        relative = str(path.relative_to(ROOT))
        if any(name.startswith("rsimem.benchmarks") for name in _imports(path)):
            if relative not in PAIR_GLUE:
                offenders.append(
                    f"{relative}: a host may reach a benchmark only through a "
                    "registered pair bridge"
                )
    assert offenders == []
    for relative in PAIR_GLUE:
        assert (ROOT / relative).is_file(), f"stale pair-glue entry: {relative}"


def test_benchmarks_never_import_hosts_or_methods() -> None:
    """A benchmark adapter knows tasks and scores; the agent loop and the methods are
    somebody else's business, so swapping either needs no benchmark edit."""

    offenders = []
    for path in (PACKAGE / "benchmarks").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        bad = sorted(
            name for name in _imports(path)
            if name.startswith(("rsimem.hosts", "rsimem.memory_systems"))
        )
        if bad:
            offenders.append(f"{path.relative_to(ROOT)}: {bad}")
    assert offenders == []


#: Known host -> method wiring, with the reason.  Empty, and it stays that way: the host
#: must not know which methods exist, or every new method needs a host edit -- the coupling
#: the benchmark x host x method split exists to remove.  Which memory system a run
#: composes is a *composition* decision, so it belongs to the run layer, and the host
#: receives a ``MemorySystemBinding`` instead of importing one.  The size assertion below
#: makes this a ratchet: it may shrink, never grow -- and it is now at zero.
HOST_METHOD_WIRING: dict[str, str] = {}


def test_hosts_do_not_import_methods_beyond_registered_wiring() -> None:
    offenders = []
    for path in (PACKAGE / "hosts").rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        relative = str(path.relative_to(ROOT))
        bad = sorted(
            name for name in _imports(path) if name.startswith("rsimem.memory_systems")
        )
        if bad and relative not in HOST_METHOD_WIRING:
            offenders.append(f"{relative}: {bad}")
    assert offenders == []
    for relative in HOST_METHOD_WIRING:
        assert (ROOT / relative).is_file(), f"stale host-method wiring entry: {relative}"
    assert len(HOST_METHOD_WIRING) <= 0, (
        "the host -> method wiring ratchet only turns one way: remove an entry by "
        "injecting the dependency from the run layer, never by adding one"
    )


def test_the_three_slot_contract_lives_outside_every_slot() -> None:
    """One contract, implemented by benchmark, host and method -- so no slot owns it.

    It used to live in ``benchmarks/past/``, which made one benchmark the owner of the
    vocabulary every other slot had to import.
    """

    contract = PACKAGE / "run_contract.py"
    assert contract.is_file(), "the shared run contract must sit at the package root"
    for slot in ("benchmarks", "hosts", "memory_systems"):
        assert not (PACKAGE / slot / "adapter_contracts.py").exists(), (
            f"{slot}/ must not own the shared contract again"
        )
    imported = _imports(contract)
    inside_a_slot = sorted(
        name for name in imported
        if name.startswith(("rsimem.benchmarks", "rsimem.hosts", "rsimem.memory_systems"))
    )
    assert inside_a_slot == [], inside_a_slot


def test_the_packaging_list_matches_the_tree() -> None:
    """``pyproject.toml`` must name exactly the packages that exist.

    Both directions are silent.  A listed-but-absent package is only noticed when
    setuptools runs, and a present-but-unlisted one is invisible entirely under an
    editable install -- Python finds the directory anyway -- so the omission appears for
    the first time in a wheel, which is the build nobody exercises until they ship.
    ``rsimem.campaign``, the formal run layer, was in that state.

    The list is also the one place that still knew about the retired
    ``memory_systems/{semantic,episodic,procedural}`` layout, whose absence another test
    in this file already asserts: a stale inventory is a rule enforced against a
    directory that no longer exists.
    """

    import tomllib

    with (ROOT / "pyproject.toml").open("rb") as handle:
        declared = set(tomllib.load(handle)["tool"]["setuptools"]["packages"])

    actual = set()
    # `src/rise` is a second top-level package alongside the frozen `rsimem`
    # line (docs/rise/rise_architecture.md section 4). Both have to be scanned, or a
    # `rise` entry in pyproject.toml looks like a package that does not exist --
    # which is how this assertion first failed after the measurement layer was
    # added.
    for root in (PACKAGE, ROOT / "src" / "rise", ROOT / "experiments", ROOT / "harness", ROOT / "proposer"):
        if not root.is_dir():
            continue
        for path in root.rglob("__init__.py"):
            if "__pycache__" in path.parts:
                continue
            relative = path.parent.relative_to(ROOT)
            parts = list(relative.parts)
            if parts[0] == "src":
                parts = parts[1:]
            actual.add(".".join(parts))

    assert sorted(declared - actual) == [], (
        "pyproject.toml lists packages that do not exist; the packaging inventory is stale"
    )
    assert sorted(actual - declared) == [], (
        "these packages exist but would not be shipped in a wheel"
    )


#: Production modules that no test names -- not even in passing.  Debt, recorded rather
#: than hidden: these are imported by other production modules (so they load and cannot
#: be deleted casually) but nothing exercises them, which means a change to one is felt
#: first by a real run.  The list is a ratchet in both directions: adding an untested
#: module fails, and so does writing a test for one without removing it here, because a
#: stale entry claims coverage is missing where it now exists.
UNTESTED_MODULES = (
    "rsimem.cli.final_report",
    "rsimem.lifecycle.evaluators",
    "rsimem.memory.adaptation_contract",
    "rsimem.memory.adaptive_matched_validation",
    "rsimem.memory.adaptive_policy_validation",
    "rsimem.memory.extraction_matched_activation",
    "rsimem.memory.extraction_offline_validation",
    "rsimem.memory.extraction_optimizer_audit",
    "rsimem.memory.extraction_optimizer_builder",
    "rsimem.memory.extraction_optimizer_contracts",
    "rsimem.memory.extraction_optimizer_corpus",
    "rsimem.memory.extraction_optimizer_provider",
    "rsimem.memory.extraction_optimizer_store",
    "rsimem.memory.extraction_prompt_optimizer",
    "rsimem.memory.extraction_prompt_validation",
    "rsimem.memory.extraction_validation_adapter",
    "rsimem.memory.policy_intervention_path",
    "rsimem.memory.pure_extraction_optimizer",
    "rsimem.memory_systems.hermes_native.backends",
    "rsimem.memory_systems.recuris.ledger_bridge",
    "rsimem.memory_systems.static_writeback.prompt_adapter",
)


def _modules_no_test_names() -> set[str]:
    """Production modules whose name appears nowhere in the test tree.

    The test tree is read as text rather than resolved as imports on purpose: this asks
    the weaker but unambiguous question "does any test even mention this module name?".
    Both errors are therefore possible and both are the safe way round: a module can be
    exercised through a package re-export without ever being named (so it is listed
    although it is covered), and a module named in a comment counts as covered.  The list
    over-reports debt and never hides it, which is what a ratchet needs.
    """

    blobs = [
        path.read_text(encoding="utf-8", errors="ignore")
        for root in (ROOT / "tests", ROOT / "benchmarks" / "past-bench" / "tests")
        for path in root.rglob("*.py")
        if "__pycache__" not in path.parts and path != Path(__file__)
    ]
    # This file is excluded because it *contains* the list: scanning it would find every
    # name in the frozen set and report all of them as covered.  The file that records
    # the debt cannot also be the evidence about it.
    text = "\n".join(blobs)
    missing = set()
    for path in PACKAGE.rglob("*.py"):
        if "__pycache__" in path.parts or path.name == "__init__.py":
            continue
        dotted = "rsimem." + ".".join(path.relative_to(PACKAGE).with_suffix("").parts)
        leaf = dotted.rsplit(".", 1)[1]
        if dotted in text or re.search(rf"\b{re.escape(leaf)}\b", text):
            continue
        missing.add(dotted)
    return missing


def test_no_new_production_module_ships_without_a_test_naming_it() -> None:
    detected = _modules_no_test_names()
    assert detected == set(UNTESTED_MODULES), (
        "the untested-module ratchet moved: "
        f"newly untested={sorted(detected - set(UNTESTED_MODULES))}, "
        f"now covered={sorted(set(UNTESTED_MODULES) - detected)}"
    )
    for dotted in UNTESTED_MODULES:
        path = PACKAGE / (dotted[len("rsimem."):].replace(".", "/") + ".py")
        assert path.is_file(), f"stale untested-module entry: {dotted}"
