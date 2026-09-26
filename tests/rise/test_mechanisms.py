"""The mechanism layer: the moves must actually do what the dictionary claims.

A mechanism that is listed but inert would be measured as "no effect" and read as
"this published mechanism does not help", which is the most damaging possible
failure for a dictionary-driven decomposition: it would silently convert a wiring
bug into a finding about the literature. So each mechanism is asserted to have its
*mechanism-shaped* effect -- shorter history, one model call, a capped result --
before any task is run.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

#: The mechanism implementations live in the HarnessGrad checkout, not here: the
#: platform owns execution and RISE owns the dictionary, and the boundary test in
#: that repository forbids the reverse dependency for good reasons. So this suite
#: is an *integration* suite and skips cleanly when the checkout is absent, which
#: is the honest state rather than a hidden import error.
def _harness_dir() -> Path | None:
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
    spec = importlib.util.spec_from_file_location(
        "loop_mechanisms", HARNESS / "mechanisms.py")
    mechanisms = importlib.util.module_from_spec(spec)
    sys.modules["loop_mechanisms"] = mechanisms
    assert spec.loader is not None
    spec.loader.exec_module(mechanisms)


def _counter(start: int = 0):
    calls = {"n": start}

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
    return sum(len(m["content"]) for m in msgs)


# ---------------------------------------------------------------- eviction ---

def test_eviction_drops_whole_turns_and_keeps_the_system_message():
    msgs = _history(6)
    out = mechanisms.apply_history_mechanisms(
        msgs, {"enabled": ["oldest_turn_eviction"], "budget_chars": 1000},
        _counter()[0])
    assert out[0]["role"] == "system", "the system message must survive"
    assert _size(out) < _size(msgs), "eviction must actually shrink the history"
    # Turns are dropped in pairs, so the body length stays even.
    assert (len(out) - 1) % 2 == 0, (
        "a tool result was kept without the request that produced it"
    )


def test_eviction_costs_nothing():
    """The control for summarisation: if this one also called a model, the two
    mechanisms would differ in two ways and the comparison would lose its point."""
    msgs = _history(6)
    summarise, calls = _counter()
    mechanisms.apply_history_mechanisms(
        msgs, {"enabled": ["oldest_turn_eviction"], "budget_chars": 1000}, summarise)
    assert calls["n"] == 0


# ----------------------------------------------------------- summarisation ---

def test_summarization_shrinks_and_calls_the_model_exactly_once():
    msgs = _history(6)
    summarise, calls = _counter()
    out = mechanisms.apply_history_mechanisms(
        msgs, {"enabled": ["conversation_summarization"], "budget_chars": 1000},
        summarise)
    assert calls["n"] == 1, "one summariser call per compaction"
    assert _size(out) < _size(msgs), "summarisation must actually shrink"


def test_summarization_is_a_no_op_when_the_history_already_fits():
    """A mechanism that summarises unconditionally would spend a model call every
    step and look expensive for no reason -- which is a property of the wiring,
    not of summarisation, and would be measured as if it were the latter."""
    msgs = _history(1, chunk=10)
    summarise, calls = _counter()
    out = mechanisms.apply_history_mechanisms(
        msgs, {"enabled": ["conversation_summarization"], "budget_chars": 10**6},
        summarise)
    assert out == msgs
    assert calls["n"] == 0


def test_proactive_trigger_fires_only_below_the_threshold():
    msgs = _history(6)
    summarise, calls = _counter()
    mechanisms.apply_history_mechanisms(
        msgs, {"enabled": ["proactive_summarization_trigger"],
               "budget_chars": 10**6, "summarize_threshold_chars": 10**6},
        summarise)
    assert calls["n"] == 0, "must not fire while there is free space"

    mechanisms.apply_history_mechanisms(
        msgs, {"enabled": ["proactive_summarization_trigger"],
               "budget_chars": 10**6, "summarize_threshold_chars": 100},
        summarise)
    assert calls["n"] == 1, "must fire once the threshold is crossed"


# ------------------------------------------------------------ tool boundary ---

def test_output_truncation_caps_a_long_result():
    cfg = {"enabled": ["terminal_output_truncation"], "output_cap_bytes": 100}
    out = mechanisms.apply_output_mechanisms("x" * 500, cfg)
    assert len(out) < 500
    assert "truncated" in out, "the cut must be visible to the model"


def test_output_truncation_leaves_a_short_result_alone():
    cfg = {"enabled": ["terminal_output_truncation"], "output_cap_bytes": 1000}
    assert mechanisms.apply_output_mechanisms("short", cfg) == "short"


# --------------------------------------------------------------- loading ----

def test_an_unknown_mechanism_name_is_rejected(tmp_path: Path):
    """Enabling a typo must fail loudly. Silently ignoring it would run the base
    harness while the record claimed a mechanism was on -- the worst kind of
    wrong result, because it looks like a measured null."""
    (tmp_path / "mechanisms.json").write_text('{"enabled": ["no_such_move"]}')
    with pytest.raises(ValueError, match="unknown mechanism"):
        mechanisms.load_config(tmp_path)


def test_absent_config_means_the_base_harness(tmp_path: Path):
    cfg = mechanisms.load_config(tmp_path)
    assert cfg["enabled"] == []
    msgs = _history(6)
    out = mechanisms.apply_history_mechanisms(msgs, cfg, _counter()[0])
    assert out == msgs, "the base harness must be the identity on history"


def test_every_registered_mechanism_is_named_in_the_dictionary():
    """The registry and the dictionary must not drift apart.

    A mechanism measurable here but absent from the dictionary would be measured
    as an unexplainable residual -- it would *manufacture* the very finding the
    decomposition is looking for. So the two lists are kept in step by a test.
    """
    from rise.moves.catalogue import revision_1
    dictionary_names = {m.name for m in revision_1().moves}
    for name in mechanisms.REGISTRY:
        assert name in dictionary_names, (
            f"{name!r} is implemented here but not in the move dictionary; a "
            "measured effect from it would appear as an unexplainable residual"
        )
