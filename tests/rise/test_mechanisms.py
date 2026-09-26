"""Specification check on the harness the measurement runs against.

The mechanism implementations live in the HarnessGrad checkout, not here: the
platform owns execution, RISE owns the dictionary, and the boundary test in that
repository forbids the reverse dependency for good reason. So this is an
*integration* suite. It skips cleanly when the checkout is absent, and when it is
present it checks the property that actually matters for the decomposition:

    the set of mechanisms the harness implements must line up with the set the
    dictionary says are available.

Two failures are possible and they are not symmetric:

* a mechanism **implemented but absent from the dictionary** manufactures the
  unexplainable residual the decomposition is looking for -- it would look like a
  discovery;
* a mechanism **in the dictionary but not implemented** measures as no effect,
  which reads as "this published mechanism does not help" -- a claim about the
  literature produced by a gap in the wiring.

Both are checked here, and the second is why ``NOT_YET_IMPLEMENTED`` exists as an
explicit list rather than as silence.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest


def _harness_dir() -> "Path | None":
    env = os.environ.get("HARNESSGRAD_ROOT")
    candidates = []
    if env:
        candidates.append(Path(env))
    # Sibling of this checkout, which is where it lives during development.
    candidates.append(Path(__file__).resolve().parents[3] / "HarnessGrad")
    for base in candidates:
        target = base / "harnesses" / "loop"
        if (target / "mechanisms.py").is_file():
            return target
    return None


HARNESS = _harness_dir()
pytestmark = pytest.mark.skipif(
    HARNESS is None,
    reason="the HarnessGrad checkout is not present (set HARNESSGRAD_ROOT)",
)

mechanisms = None
if HARNESS is not None:
    _spec = importlib.util.spec_from_file_location(
        "loop_mechanisms", HARNESS / "mechanisms.py")
    mechanisms = importlib.util.module_from_spec(_spec)
    sys.modules["loop_mechanisms"] = mechanisms
    assert _spec.loader is not None
    _spec.loader.exec_module(mechanisms)


#: The mechanisms the harness is known to provide. Named explicitly so that an
#: addition on the platform side fails this suite rather than silently changing
#: what the dictionary means by "available".
# The platform's REGISTERED tuple is the authority. This is NOT a second
# hand-written list: an earlier version was, and it made both direction checks
# vacuous -- adding an unpublished mechanism to the platform still passed,
# because the test compared a constant against itself. Reading the platform's own
# declaration is what makes the check real.
KNOWN_IMPLEMENTED = frozenset(getattr(mechanisms, "REGISTERED", ()))


def _counter():
    calls = {"n": 0}

    def summarise(text: str) -> str:
        calls["n"] += 1
        return "[S]" + text[:40]

    return summarise, calls


def _history(pairs: int, chunk: int = 400) -> list[dict]:
    msgs = [{"role": "system", "content": "system"}]
    for i in range(pairs):
        msgs.append({"role": "assistant", "content": f"cmd {i} " + "a" * chunk})
        msgs.append({"role": "user", "content": f"out {i} " + "b" * chunk})
    return msgs


def _size(msgs: list[dict]) -> int:
    return sum(len(m.get("content", "")) for m in msgs)


def _cfg(**kw) -> dict:
    base = dict(mechanisms.DEFAULT)
    base.update(kw)
    return base


# ----------------------------------------------------------- the base case ---

def test_absent_config_means_no_mechanisms(tmp_path: Path):
    cfg = mechanisms.load_config(tmp_path)
    assert cfg["enabled"] == []
    msgs = _history(6)
    assert mechanisms.apply_history_mechanisms(msgs, cfg) is msgs, (
        "with nothing enabled the transform must be the identity, or the base "
        "harness is not a determinate baseline"
    )
    assert mechanisms.apply_output_mechanisms("x" * 100, cfg) == "x" * 100


def test_a_disabled_mechanism_is_the_identity():
    msgs = _history(6)
    assert mechanisms.apply_history_mechanisms(msgs, _cfg(enabled=[])) is msgs
    assert mechanisms.apply_output_mechanisms("y" * 9999, _cfg(enabled=[])) == "y" * 9999


# --------------------------------------------------------- history_summary ---

def test_history_summary_shrinks_a_long_history():
    msgs = _history(8)
    summarise, calls = _counter()
    out = mechanisms.apply_history_mechanisms(
        msgs, _cfg(enabled=["history_summary"], max_history_chars=1000), summarise)
    assert _size(out) < _size(msgs), "summarisation must actually shrink the history"
    assert calls["n"] == 1, f"one summariser call per compaction, saw {calls['n']}"


def test_history_summary_is_a_no_op_when_the_history_fits():
    """Summarising unconditionally would spend a model call every step and look
    expensive for a reason that is not a property of summarisation."""
    msgs = _history(1, chunk=10)
    summarise, calls = _counter()
    out = mechanisms.apply_history_mechanisms(
        msgs, _cfg(enabled=["history_summary"], max_history_chars=10**6), summarise)
    assert out is msgs
    assert calls["n"] == 0


def test_history_summary_without_a_summariser_drops_rather_than_invents():
    """With no summariser the mechanism must not fabricate text.

    Dropping is observable in the trace; an invented summary is not, and would
    make the mechanism look both cheaper and more effective than it was.
    """
    msgs = _history(8)
    out = mechanisms.apply_history_mechanisms(
        msgs, _cfg(enabled=["history_summary"], max_history_chars=1000), None)
    assert _size(out) < _size(msgs)
    assert not any("history summary" in m.get("content", "").lower() for m in out), (
        "no summary may appear when no summariser ran"
    )


# ------------------------------------------------------ output_truncation ----

def test_output_truncation_caps_a_long_result_and_marks_the_cut():
    cfg = _cfg(enabled=["output_truncation"], max_output_chars=100)
    out = mechanisms.apply_output_mechanisms("x" * 500, cfg)
    assert len(out) < 500
    assert "elided" in out, "the cut must be visible to the model"


def test_output_truncation_leaves_a_short_result_alone():
    cfg = _cfg(enabled=["output_truncation"], max_output_chars=1000)
    assert mechanisms.apply_output_mechanisms("short", cfg) == "short"


# --------------------------------------------------- dictionary alignment ----

def test_every_implemented_mechanism_is_in_the_dictionary():
    """An implemented mechanism missing from the dictionary would appear as an
    unexplainable residual -- it would look like the discovery being searched for."""
    from rise.moves.catalogue import revision_1
    dictionary_names = {m.name for m in revision_1().moves}
    for name in KNOWN_IMPLEMENTED:
        assert name in dictionary_names, (
            f"{name!r} is implemented in the platform but absent from the move "
            "dictionary; a measured effect from it would be unattributable"
        )


def test_the_dictionary_names_the_mechanisms_that_are_not_implemented_yet():
    """The other direction, and the more dangerous one.

    A dictionary entry with no implementation measures as no effect and reads as
    "this published mechanism does not help". Recording the gap explicitly is what
    keeps that from being reported as a finding about the literature.
    """
    from rise.moves.catalogue import (
        NOT_YET_IMPLEMENTED,
        implemented_names,
        revision_1,
    )
    dictionary_names = {m.name for m in revision_1().moves}
    assert set(NOT_YET_IMPLEMENTED) <= dictionary_names, (
        "a name listed as not-implemented must still be a dictionary entry"
    )
    assert not (set(NOT_YET_IMPLEMENTED) & set(KNOWN_IMPLEMENTED)), (
        "a mechanism is listed as not-yet-implemented but is implemented"
    )
    # The two partitions must cover the dictionary exactly once.
    assert set(implemented_names()) | set(NOT_YET_IMPLEMENTED) == dictionary_names
    assert not (set(implemented_names()) & set(NOT_YET_IMPLEMENTED))
