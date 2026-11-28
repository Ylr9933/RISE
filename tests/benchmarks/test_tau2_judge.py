"""Choosing the judge, which is a configuration decision that silently costs a run's scores.

Retail lost three completed episodes to a judge model string without a provider prefix:
``BadRequestError: LLM Provider NOT provided``, recorded per episode as an ordinary unscored
row.  The refusal is the part worth pinning, and it needs no tau2 to test.
"""

from __future__ import annotations

import pytest

from rsimem.benchmarks.tau2.judge import JudgeModelError, apply_judge_override


def test_no_override_leaves_tau2_alone() -> None:
    assert apply_judge_override(None, default="tau2's own") == "tau2's own"


def test_a_judge_without_a_provider_prefix_is_refused_by_name() -> None:
    """The message has to carry the fix, because the failure it prevents is invisible."""

    with pytest.raises(JudgeModelError, match="provider prefix") as error:
        apply_judge_override("gpt-5.6-terra", default="tau2's own")
    assert "openai/gpt-5.6-terra" in str(error.value)


def test_a_prefixed_judge_is_installed_in_both_places_tau2_reads() -> None:
    """The evaluator binds the constant at import time, so a single assignment misses."""

    tau2_config = pytest.importorskip("tau2.config")
    nl_assertions = pytest.importorskip("tau2.evaluator.evaluator_nl_assertions")

    said: list[str] = []
    original = tau2_config.DEFAULT_LLM_NL_ASSERTIONS
    try:
        chosen = apply_judge_override("openai/judge-x", default="tau2's own", announce=said.append)
        assert chosen == "openai/judge-x"
        assert tau2_config.DEFAULT_LLM_NL_ASSERTIONS == "openai/judge-x"
        assert nl_assertions.DEFAULT_LLM_NL_ASSERTIONS == "openai/judge-x"
        assert said and "NOT comparable" in said[0]
    finally:
        tau2_config.DEFAULT_LLM_NL_ASSERTIONS = original
        nl_assertions.DEFAULT_LLM_NL_ASSERTIONS = original


def test_the_judge_gets_an_abandonment_deadline() -> None:
    """A hung judge is not a loud failure: the episode simply goes unscored after the work."""

    tau2_config = pytest.importorskip("tau2.config")

    original = tau2_config.DEFAULT_LLM_NL_ASSERTIONS_ARGS
    try:
        apply_judge_override("openai/judge-x", default="tau2's own", announce=lambda _: None)
        assert tau2_config.DEFAULT_LLM_NL_ASSERTIONS_ARGS["timeout"] > 0
    finally:
        tau2_config.DEFAULT_LLM_NL_ASSERTIONS_ARGS = original
