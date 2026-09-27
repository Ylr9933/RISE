"""The convergence prediction: does the field's completion source run out?

The prediction is the framework's cheapest testable consequence -- later systems gain
less, and gain tracks headroom more tightly -- and it is checkable against printed
numbers. These tests pin the estimator and, more importantly, pin that a flat or falling
trend is *not* reported as support.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rise.measure.convergence import DatedObservation, Trend, analyse, load, render


def _obs(year: int, baseline: float, gain: float, suite: str = "S",
         system: str = "X", model: str = "m") -> DatedObservation:
    return DatedObservation(system=system, suite=suite, model=model,
                            baseline=baseline, evolved=baseline + gain,
                            source="fixture", year=year)


def test_a_converging_field_is_detected():
    """The predicted world: early gains are large and unrelated to headroom, later gains
    are small and are exactly the headroom.

    Built with the arithmetic checked rather than assumed -- the first version of this
    fixture used ``100 - baseline`` for the late era over baselines (20, 50, 80), which
    gives a mean gain of 50 against the early era's 20, i.e. gains *growing*. It then
    failed against correct code.
    """
    # Arithmetic worked out rather than eyeballed: early mean gain 30 with r2 0.045,
    # late mean gain 15 with r2 1.0.
    early = [_obs(2024, b, g, suite=f"E{i}")
             for i, (b, g) in enumerate(zip((20.0, 50.0, 80.0), (28.0, 30.0, 32.0)))]
    late = [_obs(2025, b, 100.0 - b, suite=f"L{i}")
            for i, b in enumerate((80.0, 85.0, 90.0))]
    t = analyse(early + late)
    assert sum(o.delta for o in early) / 3 > sum(o.delta for o in late) / 3, (
        "the fixture must actually have shrinking gains"
    )
    assert t.gains_shrink, t.as_dict()
    assert t.headroom_tightens, t.as_dict()
    # And the r-squared is deliberately NOT the statistic: both eras fit perfectly.
    by_year = dict(t.by_era)
    assert by_year[2024].r_squared == pytest.approx(1.0)
    assert by_year[2025].r_squared == pytest.approx(1.0)
    assert by_year[2024].slope > -0.5 and by_year[2025].slope < -0.5


def test_a_flat_field_is_not_reported_as_support():
    """The falsification, asserted so a flat result cannot be rounded into agreement."""
    obs = [_obs(2024, b, 20.0 + i, suite=f"E{i}")
           for i, b in enumerate((20.0, 50.0, 80.0))]
    obs += [_obs(2025, b, 20.0 + i, suite=f"L{i}")
            for i, b in enumerate((20.0, 50.0, 80.0))]
    t = analyse(obs)
    assert not t.gains_shrink, "constant gains must not read as shrinking"


def test_one_year_is_reported_as_untestable_not_as_agreement():
    obs = [_obs(2025, b, 10.0, suite=f"S{i}") for i, b in enumerate((20.0, 50.0, 80.0))]
    t = analyse(obs)
    assert not t.headroom_tightens
    assert any("at least three" in c for c in t.caveats)


def test_the_benchmark_confound_is_stated():
    """Composition changes between years and cannot be corrected from printed numbers,
    so the caveat and the within-suite control are mandatory rather than optional."""
    obs = [_obs(2024, b, 10.0 * i, suite=f"A{i}") for i, b in enumerate((20.0, 50.0, 80.0))]
    obs += [_obs(2025, b, 5.0 * i, suite=f"B{i}") for i, b in enumerate((20.0, 50.0, 80.0))]
    t = analyse(obs)
    assert any("composition changes" in c for c in t.caveats)
    assert t.within_suite, "the control must be computed when suites differ"


def test_a_small_sample_is_flagged_rather_than_reported_bare():
    obs = [_obs(2024, 20.0, 10.0), _obs(2025, 50.0, 5.0), _obs(2026, 80.0, 2.0)]
    t = analyse(obs)
    assert any("indicative slope" in c for c in t.caveats)


def test_undated_pairs_are_excluded_from_the_trend_but_reported():
    """The prediction is about time, so a pair without a year cannot test it -- and
    dropping it silently would make the sample unreconstructible."""
    path = Path(__file__).parent / "_tmp_pairs.json"
    path.write_text(json.dumps({
        "pairs": [
            {"system": "A", "benchmark": "B", "model": "m", "baseline": 20, "evolved": 40,
             "year": 2025, "source": "s"},
            {"system": "C", "benchmark": "B", "model": "m", "baseline": 20, "evolved": 40,
             "source": "s"},
        ],
        "unusable_delta_only": [{"system": "D", "delta": 3.4, "source": "s"}],
    }))
    try:
        dated, unusable, _ = load(path)
    finally:
        path.unlink()
    assert len(dated) == 1
    assert len(unusable) == 2
    assert any(u.get("why_unusable") == "no year recorded" for u in unusable)
    assert any(u.get("system") == "D" for u in unusable)


def test_the_render_states_the_prediction_next_to_the_number():
    """A flat trend and a falling one mean different things, and only a reader who knows
    which was predicted can tell -- so the prediction is printed with the fit."""
    t = analyse([_obs(2024, 20.0, 10.0, suite="A"), _obs(2025, 50.0, 10.0, suite="B"),
                 _obs(2026, 80.0, 10.0, suite="C")])
    text = render(t)
    assert "predicted" in text
    assert "RISES" in text and "FALLS" in text


def test_an_empty_sample_is_not_a_trend():
    t = analyse([])
    assert t.n == 0
    assert not t.headroom_tightens
    assert not t.gains_shrink
    assert t.caveats
