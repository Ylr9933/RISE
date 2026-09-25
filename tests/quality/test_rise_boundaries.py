"""Architectural boundaries for ``src/rise`` -- the RISE measurement layer.

RISE exists to measure whether harness self-evolution discovers anything, and
its measurements are only credible if the measuring code is independent of the
thing it measures. That independence is not a style preference; it is the whole
claim. These tests make it mechanical, so it cannot erode by a convenient import
added under deadline pressure.

Three rules:

**R1 -- ``rise`` must not import ``rsimem``.**
``src/rsimem`` is the frozen legacy memory-experiment line (163 files, ~75k
lines). It is history, kept because the negative results in it are evidence for
why the project changed direction -- not a library. The moment ``rise`` imports
it, the freeze is fiction and the legacy package becomes a dependency that has
to keep working.

**R2 -- ``rise`` must not import ``rrsi``.**
RRSI is the *subject* of the measurement. If the measuring code imported it, the
measurement would be defined in terms of the subject's own data structures --
which is precisely the defect RISE names: RRSI's own ``novelty`` term
(``rrsi/components.py``) counts structural component types its search has not
tried yet, i.e. novelty *relative to the searcher*, and reports it in the
language of novelty relative to the literature. Reusing that code would make
RISE repeat the mistake it is documenting.

**R3 -- ``rise`` must not import any method implementation.**
Subject harnesses and evolution methods are data sources. They run in their own
processes (see ``tools/rrsi/SETUP.md``) and communicate through files. Sharing a
process would let a method's state leak into its own measurement.

Together: **RISE reads files and nothing else.** That is what lets the subject
change without invalidating the instrument, and what makes "we read their record
format, not their decision logic" a checkable statement rather than a promise.

Note what these rules do *not* constrain: ``baselines/``, ``benchmarks/`` and
``experiments/`` may import, vendor or port whatever they need. Those are
*subjects*, not dependencies. The rule is about who imports whom.
"""

from __future__ import annotations

import ast
from pathlib import Path

from _paths import REPOSITORY_ROOT

ROOT = REPOSITORY_ROOT
PACKAGE = ROOT / "src" / "rise"

#: ``src`` sibling packages that ``rise`` must never reach into. Each entry is
#: (prefix, rule, why). A prefix matches the module itself and anything under it.
FORBIDDEN_IMPORTS: tuple[tuple[str, str, str], ...] = (
    ("rsimem", "R1", "frozen legacy package: history, not a dependency"),
    ("rrsi", "R2", "the subject system: importing it defines the measurement in "
                    "terms of what is being measured"),
    ("experiments", "R3", "run scripts for retired experiment lines"),
)


def _module_name(path: Path) -> str:
    """Dotted name of a file inside ``src/rise``, anchored at ``rise``."""
    relative = path.relative_to(PACKAGE).with_suffix("")
    parts = list(relative.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(("rise", *parts))


def _imports(path: Path) -> set[str]:
    """Every module name ``path`` imports, with relative imports resolved.

    Resolution matters: ``from ..memory import x`` inside ``rise.measure`` is an
    import of ``rise.memory``, and a check that only looked at ``node.module``
    would miss it. The walk is purely syntactic -- no module is executed.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    package = _module_name(path).rsplit(".", 1)[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                # level 1 is the current package, level 2 its parent, ...
                parts = parts[: len(parts) - node.level + 1]
                if node.module:
                    parts.extend(node.module.split("."))
                names.add(".".join(parts))
            elif node.module:
                names.add(node.module)
    return names


def _rise_modules() -> list[Path]:
    return sorted(p for p in PACKAGE.rglob("*.py")
                  if "__pycache__" not in p.parts)


def _violations() -> list[str]:
    offenders: list[str] = []
    for path in _rise_modules():
        for imported in _imports(path):
            for prefix, rule, why in FORBIDDEN_IMPORTS:
                if imported == prefix or imported.startswith(prefix + "."):
                    offenders.append(
                        f"{path.relative_to(ROOT)}: {rule} violation -- imports "
                        f"{imported!r} ({why})")
    return offenders


def test_rise_imports_nothing_it_measures() -> None:
    """R1 + R2 + R3, reported together so one run shows every offender."""
    assert _violations() == []


def test_the_boundary_rules_are_not_vacuous() -> None:
    """The checks above are only meaningful if ``rise`` actually has code.

    An empty package trivially satisfies every import rule. This fails loudly if
    the package is emptied or the walk silently stops finding files -- the
    failure mode that would let R1-R3 pass while checking nothing.
    """
    modules = _rise_modules()
    assert len(modules) >= 6, (
        f"only {len(modules)} modules found under {PACKAGE}; the import checks "
        "would pass vacuously")
    assert (PACKAGE / "__init__.py").is_file()


def test_the_subject_artifacts_are_not_inside_the_rise_package() -> None:
    """Artifacts are inputs, never package data.

    If a run's output were importable it could be imported, and then the
    measurement would depend on a Python object rather than on a file -- exactly
    the coupling R2 forbids, arriving through the back door.
    """
    strays = [p.relative_to(ROOT) for p in _rise_modules()
              if any(part in {"runs", "artifacts_data", "traces"} for part in p.parts)]
    assert strays == []


def test_rise_does_not_write_into_the_subject_checkout() -> None:
    """No module may name a write target inside an RRSI checkout.

    Reading another project's output is the design (``artifacts``). Writing into
    it would perturb the run being measured -- RISE would change the thing it is
    scoring -- and would also tie the instrument to a subject path just to be
    importable.

    This checks literal paths only. A path assembled at runtime cannot be judged
    statically, so the rule is enforced where it is decidable and stated here so
    the intent is on record: RISE's own records go under its own output root.
    """
    offenders: list[str] = []
    for path in _rise_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = getattr(func, "attr", None) or getattr(func, "id", None)
            if name not in {"write_text", "write_bytes", "open"}:
                continue
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    lowered = arg.value.lower()
                    if "rrsi" in lowered or "third_party" in lowered:
                        offenders.append(
                            f"{path.relative_to(ROOT)}: {name}({arg.value!r})")
    assert offenders == [], (
        "a RISE module names a write target inside the subject checkout: "
        + ", ".join(offenders))
