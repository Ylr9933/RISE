"""Point tau2's natural-language-assertion judge at a model the run can actually reach.

tau2 ships a default judge, and on the endpoints this campaign can use that default is not
served: every task carrying an NL assertion then fails to score, which does not fail the run --
it fails *scoring*, silently, on a subset of tasks that depends on the task data.  Retail lost
three episodes that way, each of which had run to completion.

The override therefore has to be applied by every entry point that scores, not only by the one
that runs episodes: a rescoring pass with the default judge would fail on exactly the episodes
it was invoked to recover.  Hence a function here rather than a few lines inside the runner.

The evaluator imports the constant at module import time and takes no model argument, so both
bindings are replaced; there is no supported parameter.
"""

from __future__ import annotations

from typing import Callable

__all__ = ["JudgeModelError", "apply_judge_override"]


class JudgeModelError(ValueError):
    """The requested judge cannot be addressed, so no scoring would succeed."""


def apply_judge_override(
    model: str | None,
    *,
    default: str,
    announce: Callable[[str], None] = print,
) -> str:
    """Return the judge model to use, having pointed tau2 at it.

    ``model=None`` leaves tau2 alone and returns its own default.  A model string without a
    provider prefix raises: litellm needs the provider in the string, and without it every
    judge call comes back ``BadRequestError: LLM Provider NOT provided`` -- which reads like
    an infrastructure blip in a results file and is really a configuration error.
    """

    if model is None:
        return default
    if "/" not in model:
        raise JudgeModelError(
            f"judge model {model!r} has no provider prefix; litellm needs one (for example "
            "'openai/gpt-5.6-terra'), and without it every task with an NL assertion is left "
            "unscored"
        )
    import tau2.config as tau2_config
    import tau2.evaluator.evaluator_nl_assertions as nl_assertions

    tau2_config.DEFAULT_LLM_NL_ASSERTIONS = model
    nl_assertions.DEFAULT_LLM_NL_ASSERTIONS = model
    # The judge gets the same abandonment deadline as every other model call here.  A hung
    # judge does not fail loudly; it leaves the episode unscored after the work is spent.
    for module in (tau2_config, nl_assertions):
        args = dict(getattr(module, "DEFAULT_LLM_NL_ASSERTIONS_ARGS", {}) or {})
        args.setdefault("timeout", float(__import__("os").environ.get("TAU2_JUDGE_TIMEOUT", "180")))
        if hasattr(module, "DEFAULT_LLM_NL_ASSERTIONS_ARGS"):
            module.DEFAULT_LLM_NL_ASSERTIONS_ARGS = args
    announce(
        f"\n*** judge override: NL assertions scored by {model!r} instead of tau2's "
        f"{default!r}.\n"
        "*** Rewards stay comparable between the arms of this run and are NOT comparable\n"
        "*** to published tau2 numbers, which use tau2's own judge.\n"
    )
    return model
