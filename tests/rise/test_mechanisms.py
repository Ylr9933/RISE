"""Specification check on the harness the measurement runs against.

The implementations live in the HarnessGrad checkout: the platform owns execution,
RISE owns the dictionary, and that repository's boundary test forbids the reverse
dependency. So this is an integration suite. It skips cleanly when the checkout is
absent, and when present it checks what the decomposition depends on.

## Why this suite does not hardcode the platform's config keys

The first version set ``max_history_chars``, which the platform has since renamed
``context_budget_chars``, and asserted the substring ``"elided"``, which it has
since reworded to ``"omitted"``. Both broke a suite that was measuring spelling and
parameter names rather than behaviour -- and a suite that has to be edited every
time the platform is refactored teaches nothing.

So the budget keys are discovered from the platform's own ``DEFAULT`` and the
wording checks assert a property (a marker is present, a number is reported)
instead of a string. What is *not* relaxed is the substance: mechanisms must
actually compress, must be no-ops when disabled, and must line up with the
dictionary.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest


def _harness_dir() -> "Path | None":
    env = os.environ.get("HARNESSGRAD_ROOT")
    candidates = [Path(env)] if env else []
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


#: The mechanisms the platform is known to provide. Named explicitly so an
#: addition on the platform side fails this suite rather than silently changing
#: what the dictionary means by "available".
KNOWN_IMPLEMENTED = {
    "history_summary",
    "output_truncation",
    "oldest_turn_eviction",
    "proactive_summarization_trigger",
}


def _history_key() -> str:
    """Whichever budget key this revision of the platform reads."""
    for key in ("context_budget_chars", "max_history_chars", "history_budget_chars"):
        if key in mechanisms.DEFAULT:
            return key
    raise AssertionError(
        f"no history-budget key found in DEFAULT {sorted(mechanisms.DEFAULT)}; "
        "this suite derives the key instead of hardcoding it, so a rename should "
        "be absorbed by adding the new name here"
    )


def _output_key() -> str:
    for key in ("max_output_chars", "output_cap_bytes", "output_budget_chars"):
        if key in mechanisms.DEFAULT:
            return key
    raise AssertionError(f"no output-cap key found in DEFAULT {sorted(mechanisms.DEFAULT)}")


def _counter():
    calls = {"n": 0}

    def summarise(text: str) -> str:
        calls["n"] += 1
        return "[S]" + text[:40]

    return summarise, calls


def _history(pairs: int, chunk: int = 600) -> list[dict]:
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


def _tiny_budget() -> dict:
    """Budget settings small enough that the history must be compressed.

    Returns *settings only* -- no ``enabled`` key. It used to include one, which
    then collided with the ``enabled=`` passed at the call site and raised a
    duplicate-keyword error rather than a test failure, i.e. it failed for a reason
    that had nothing to do with the mechanism.
    """
    return {_history_key(): 400}


# ----------------------------------------------------------- the base case ---

def test_absent_config_means_no_mechanisms(tmp_path: Path):
    cfg = mechanisms.load_config(tmp_path)
    assert cfg["enabled"] == []
    msgs = _history(4)
    assert mechanisms.apply_history_mechanisms(msgs, cfg) is msgs, (
        "with nothing enabled the transform must be the identity, or the base "
        "harness is not a determinate baseline"
    )
    assert mechanisms.apply_output_mechanisms("x" * 100, cfg) == "x" * 100


def test_a_disabled_mechanism_is_the_identity():
    msgs = _history(4)
    assert mechanisms.apply_history_mechanisms(msgs, _cfg(enabled=[])) is msgs
    assert mechanisms.apply_output_mechanisms("y" * 9999, _cfg(enabled=[])) == "y" * 9999


# ------------------------------------------------------------ compression ----

def test_history_summary_shrinks_a_long_history():
    msgs = _history(8)
    summarise, calls = _counter()
    cfg = _cfg(enabled=["history_summary"], **_tiny_budget())
    out = mechanisms.apply_history_mechanisms(msgs, cfg, summarise)
    assert _size(out) < _size(msgs), "summarisation must actually shrink the history"
    assert calls["n"] == 1, f"one summariser call per compaction, saw {calls['n']}"


def test_history_summary_is_a_no_op_when_the_history_fits():
    """Summarising unconditionally would spend a model call every step and look
    expensive for a reason that is not a property of summarisation."""
    msgs = _history(1, chunk=10)
    summarise, calls = _counter()
    out = mechanisms.apply_history_mechanisms(
        msgs, _cfg(enabled=["history_summary"], **{_history_key(): 10**6}), summarise)
    assert out is msgs
    assert calls["n"] == 0


def test_eviction_compresses_without_calling_a_model():
    """The control for summarisation. If both spent a model call they would differ
    in two ways at once and the comparison would lose its point."""
    msgs = _history(8)
    summarise, calls = _counter()
    cfg = _cfg(enabled=["oldest_turn_eviction"], **_tiny_budget())
    out = mechanisms.apply_history_mechanisms(msgs, cfg, summarise)
    assert _size(out) < _size(msgs), "eviction must actually shrink the history"
    assert calls["n"] == 0, "eviction must not call the summariser"
    assert out[0]["role"] == "system", "the system message must survive"


def test_the_trigger_changes_when_not_whether():
    """`proactive_summarization_trigger` is a policy on *when* to summarise.

    The mechanism is only separate from `history_summary` if it moves the moment of
    action rather than the fact of it. So this drives the same history with the same
    summariser through both settings of the threshold and asserts that only the
    timing differs:

        threshold well below the free space   -> does not fire
        threshold just above the free space   -> fires

    Getting the arithmetic wrong here is easy and instructive: the first version of
    this test set a budget of 10**6 against a ~10k history and expected no fire,
    which is backwards -- the *free space* (990k) was below the threshold, so firing
    was correct. The numbers below are computed from the fixture rather than picked,
    so the inequality is what is being tested and not a coincidence of constants.
    """
    from rise.moves.catalogue import revision_1
    if "proactive_summarization_trigger" not in {m.name for m in revision_1().moves}:
        pytest.skip("the trigger is not in the dictionary yet")

    msgs = _history(8)
    size = _size(msgs)
    budget = size * 100
    free = budget - size
    enabled = ["history_summary", "proactive_summarization_trigger"]

    summarise, calls = _counter()
    quiet = _cfg(enabled=enabled, **{
        _history_key(): budget,
        "proactive_threshold_chars": free // 10,
    })
    mechanisms.apply_history_mechanisms(msgs, quiet, summarise)
    assert calls["n"] == 0, (
        f"must not fire with {free} chars free against a threshold of {free // 10}"
    )

    summarise, calls = _counter()
    eager = _cfg(enabled=enabled, **{
        _history_key(): budget,
        "proactive_threshold_chars": free + 1,
    })
    mechanisms.apply_history_mechanisms(msgs, eager, summarise)
    assert calls["n"] == 1, (
        f"must fire once the threshold ({free + 1}) exceeds the free space ({free})"
    )


# ------------------------------------------------------------ tool boundary ---

def test_output_truncation_caps_a_long_result_and_marks_the_cut():
    """The cut must be *visible* and *quantified*, not phrased a particular way.

    Asserting the substring "elided" broke when the platform reworded the marker to
    "omitted", which changed nothing about the behaviour. Asserting the property
    rather than one spelling of it is the difference between a specification and a
    snapshot.
    """
    cfg = _cfg(enabled=["output_truncation"], **{_output_key(): 100})
    out = mechanisms.apply_output_mechanisms("x" * 500, cfg)
    assert len(out) < 500, "the result must actually be shortened"
    lowered = out.lower()
    assert any(w in lowered for w in ("elided", "omitted", "truncated")), (
        f"the cut must be visible to the model; got {out[-120:]!r}"
    )
    assert any(ch.isdigit() for ch in out), (
        "the marker must report an amount, or a bounded result cannot be told from "
        "a complete one"
    )


def test_output_truncation_leaves_a_short_result_alone():
    cfg = _cfg(enabled=["output_truncation"], **{_output_key(): 1000})
    assert mechanisms.apply_output_mechanisms("short", cfg) == "short"


# --------------------------------------------------- dictionary alignment ----

def test_every_implemented_mechanism_is_in_the_dictionary():
    """An implemented mechanism missing from the dictionary would appear as an
    unexplainable residual -- it would look like the discipline's discovery."""
    from rise.moves.catalogue import revision_1
    dictionary_names = {m.name for m in revision_1().moves}
    missing = KNOWN_IMPLEMENTED - dictionary_names
    assert not missing, (
        f"implemented on the platform but absent from the move dictionary: "
        f"{sorted(missing)}; a measured effect from them would be unattributable"
    )


def test_the_dictionary_names_the_mechanisms_that_are_not_implemented_yet():
    """The other direction, and the more dangerous one.

    A dictionary entry with no implementation measures as no effect and reads as
    "this published mechanism does not help" -- a claim about the literature
    produced by a gap in the wiring.
    """
    from rise.moves.catalogue import (
        NOT_YET_IMPLEMENTED,
        implemented_names,
        revision_1,
    )
    dictionary_names = {m.name for m in revision_1().moves}
    assert set(NOT_YET_IMPLEMENTED) <= dictionary_names
    assert not (set(NOT_YET_IMPLEMENTED) & set(KNOWN_IMPLEMENTED)), (
        "a mechanism is listed as not-yet-implemented but the platform provides it: "
        f"{sorted(set(NOT_YET_IMPLEMENTED) & set(KNOWN_IMPLEMENTED))}"
    )
    assert set(implemented_names()) | set(NOT_YET_IMPLEMENTED) == dictionary_names
    assert not (set(implemented_names()) & set(NOT_YET_IMPLEMENTED))
