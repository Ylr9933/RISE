"""The four measurements, in increasing cost.

``rule_locus``
    Does an edit touch the *search space* (the harness) or the *search rules*
    (how the next edit is chosen)? Zero cost: the answer follows from the
    subject's code structure, not from an experiment.

``completion_ceiling``
    Apply every published move in ``M`` to ``H0`` and measure the result. This
    is the ceiling self-completion can reach.

``heldout_move``
    Withhold one published move while the harness evolves, then measure its
    value on the evolved harness. If the value is unchanged, the problem it
    solves was never solved -- self-completion. If the value collapses, the
    problem was solved by some other route. Needs only a direction, not an
    effect size, which is what makes it usable where per-family resolution is
    too coarse to see small gains.

``sparse_residual``
    Fit each proposal's measured gain vector against the gain vectors of the
    moves in ``M``. A large residual means the proposal is not a recombination
    of what is already published.

All four read artifacts. None of them runs the subject.
"""

__all__: list[str] = []
