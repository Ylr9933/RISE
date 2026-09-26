"""The axis analysis, checked against matrices whose answer is known by construction.

A test that only asserts "the function runs" would pass on an implementation that
returns a constant. These fixtures plant a *known* structure -- a known number of
independent directions, a known duplicate pair, a known inert component -- so a
failure means the analysis is wrong rather than merely different.

## The rank ceiling, and why it shapes every fixture

Task-centring projects the components onto the complement of the all-ones vector,
so it removes exactly one dimension:

    ``m`` components can span at most ``m - 1`` independent axes.

This is a property of the definition, not a defect. It has a practical
consequence the first draft of this suite kept tripping over: a fixture that
plants ``m`` orthogonal axes in ``m`` components is asking for something the
measurement cannot deliver, and the failure looks like an algorithm bug when it
is a badly posed question. Every fixture below therefore plants at most ``m - 1``
axes, and `test_centring_removes_one_dimension_by_construction` asserts the
ceiling directly so the reason is written down where a future fixture will find
it.

## The second limit: identical-everywhere is unanswerable

Two components that respond identically to *every* task have their shared
response absorbed by the centring, because that shared response is the task's own
difficulty. The measurement then reports no coverage and no axes, which says the
*task set* cannot answer the question -- it does not invent a merge and it does
not invent a difference. `test_identical_components_everywhere...` pins that.
"""
from __future__ import annotations

from rise.measure.axes import (
    AXIS_VARIANCE_SHARE,
    DUPLICATE_COSINE,
    ResponseMatrix,
    analyse,
    centre,
    cosine,
    principal_directions,
    select_tasks,
)


def _matrix(structure: dict[str, dict[str, float]]) -> ResponseMatrix:
    """Build a matrix from {component: {task: gain}}, completing the task list."""
    tasks = sorted({t for row in structure.values() for t in row})
    m = ResponseMatrix(components=list(structure), tasks=tasks)
    for comp, row in structure.items():
        for task in tasks:
            m.add(comp, task, row.get(task, 0.0))
    return m


def _centred(rows: dict[str, list[float]]) -> ResponseMatrix:
    """Build a matrix whose *centred* rows are exactly ``rows``.

    This is the builder the fixtures below use, and reaching it took three failed
    attempts at the other one, so the reason is worth recording.

    Planting structure in *raw* responses does not plant it after centring.
    Centring subtracts the other components' mean, so a raw pattern survives only
    if no other component dwarfs it: a component whose effects are small next to
    the rest of the dictionary gets pushed toward the negated task mean, and two
    raw-proportional components can come out at cosine 0.5 or even -0.5. Three
    fixtures were built the raw way, planted a structure that was real in raw
    space, and then failed against correct code.

    ``centre`` is idempotent on a matrix whose rows already sum to zero, so a row
    set with that property *is* its own centred form, and the planted structure is
    guaranteed to be what the analysis sees. Row sums are asserted here rather
    than trusted -- a fixture that is not centred is not testing what its name
    claims, and it should fail as a badly posed question rather than as an
    algorithm bug.
    """
    tasks = [f"t{i + 1}" for i in range(len(next(iter(rows.values()))))]
    m = ResponseMatrix(components=list(rows), tasks=tasks)
    for comp, vals in rows.items():
        assert abs(sum(vals)) < 1e-9, (
            f"component {comp!r} has row sum {sum(vals):.3g}; a centred matrix "
            "needs every row to sum to zero"
        )
        for task, v in zip(tasks, vals):
            m.add(comp, task, v)
    return m


def test_a_duplicate_pair_is_caught_next_to_distinct_components():
    """Four components, three planted axes -- one of them made of two names.

    ``sliding_window`` and ``summary_compress`` respond identically on every
    task; ``retry_policy`` and ``output_cap`` each differ. Expected: three axes,
    redundancy 4/3, and the duplicate pair reported as one group.
    """
    m = _matrix({
        "sliding_window":   {"t1": 1.0, "t2": 0.0, "t3": 0.0, "t4": 1.0},
        "summary_compress": {"t1": 1.0, "t2": 0.0, "t3": 0.0, "t4": 1.0},  # same
        "retry_policy":     {"t1": 0.0, "t2": 1.0, "t3": 0.0, "t4": 0.0},
        "output_cap":       {"t1": 0.0, "t2": 0.0, "t3": 1.0, "t4": 0.0},
    })
    report = analyse(m)
    # Double-centring removes one dimension, so four components over four tasks
    # can express at most three axes -- and these four rows in fact span two:
    # the centred sliding_window row is minus the sum of the other two.
    assert report.n_axes == 2, report.as_dict()
    assert ["sliding_window", "summary_compress"] in report.groups
    assert ["retry_policy"] in report.groups
    assert ["output_cap"] in report.groups
    assert report.redundancy == 2.0  # four names, two measured mechanisms


def test_scaled_duplicate_is_still_a_duplicate():
    """2x the effect is the same axis.

    Cosine, not equality. A mechanism implemented twice as aggressively is not a
    second mechanism, and treating it as one is exactly the redundancy the
    measurement exists to expose.
    """
    m = _matrix({
        "truncate_at_4k": {"t1": 1.0, "t2": 0.0, "t3": 0.0, "t4": 1.0},
        "truncate_at_2k": {"t1": 2.0, "t2": 0.0, "t3": 0.0, "t4": 2.0},  # 2x
        "retry_policy":   {"t1": 0.0, "t2": 1.0, "t3": 0.0, "t4": 0.0},
        "output_cap":     {"t1": 0.0, "t2": 0.0, "t3": 1.0, "t4": 0.0},
    })
    report = analyse(m)
    assert ["truncate_at_4k", "truncate_at_2k"] in report.groups
    assert ["retry_policy"] in report.groups
    assert ["output_cap"] in report.groups
    assert report.n_axes == 2, report.as_dict()
    assert report.redundancy == 2.0


def test_centring_removes_one_dimension_by_construction():
    """The rank ceiling, asserted so it cannot be mistaken for a bug later.

    Three orthogonal components span three directions raw and two after
    centring.
    """
    raw = _matrix({
        "a": {"t1": 1.0, "t2": 0.0, "t3": 0.0},
        "b": {"t1": 0.0, "t2": 1.0, "t3": 0.0},
        "c": {"t1": 0.0, "t2": 0.0, "t3": 1.0},
    })
    assert len(principal_directions([raw.row(c) for c in raw.components])[0]) == 3
    assert len(principal_directions(centre(raw))[0]) == 2


def test_identical_components_everywhere_are_unanswerable_not_merged():
    """The honest answer when nothing separates the two names.

    Both respond identically to every task, so centring leaves zero rows: there
    is no evidence either way. The report says the task set cannot answer the
    question -- zero axes, no redundancy figure -- rather than inventing an
    answer in either direction.
    """
    m = _matrix({
        "a": {"t1": 1.0, "t2": 1.0, "t3": 1.0},
        "b": {"t1": 1.0, "t2": 1.0, "t3": 1.0},
    })
    report = analyse(m)
    assert report.n_axes == 0
    assert report.redundancy is None  # "no axes found" is not "infinitely redundant"
    assert report.redundant_tasks == 3


def test_a_component_that_moves_nothing_is_not_grouped_with_anything():
    """Zero coverage must not read as "identical to every other component".

    This is a bug the module had. After centring, an inert component's row is the
    negated column mean -- norm 0.47 in this very fixture, not ~0 -- so every
    inert component has the *same* centred row and norm-based or cosine-based
    grouping merges them into one confident-looking axis. That axis is a claim
    about the task set wearing the clothes of a claim about mechanisms. The fix
    reads coverage off the raw responses instead of off the transform.
    """
    m = _matrix({
        "does_something": {"t1": 1.0, "t2": 0.0, "t3": 0.0},
        "inert_a":        {"t1": 0.0, "t2": 0.0, "t3": 0.0},
        "inert_b":        {"t1": 0.0, "t2": 0.0, "t3": 0.0},
    })
    report = analyse(m)
    assert report.coverage["inert_a"] == 0
    assert report.coverage["inert_b"] == 0
    assert report.coverage["does_something"] == 1
    assert ["inert_a"] in report.groups
    assert ["inert_b"] in report.groups
    assert not any(set(g) == {"inert_a", "inert_b"} for g in report.groups)
    # And neither inert component is counted toward the axis count.
    assert report.n_axes == 1


def test_centring_removes_task_difficulty():
    """A task every mechanism helps equally carries no component information.

    If a task is simply easy, every component shows a gain on it, and without
    centring that shared gain looks like a direction along which all components
    agree.
    """
    m = _matrix({
        "a": {"shared": 5.0, "separating": 1.0},
        "b": {"shared": 5.0, "separating": 0.0},
    })
    rows = centre(m)
    # Two components can span at most one axis, and here they do: the centred
    # rows are exact negatives, so the components are perfectly anti-correlated.
    assert rows[0] == [-x for x in rows[1]], rows
    # The shared task is what got removed; the separating task is what is left.
    assert rows[0][0] == 0.25 and rows[0][1] == -0.25, rows


def test_unmeasured_is_not_zero():
    """A gap in the design must not be reported as a measured zero effect."""
    m = ResponseMatrix(components=["a"], tasks=["t1", "t2"])
    m.add("a", "t1", 0.0)  # measured, and the answer was zero
    assert m.unmeasured("a") == ["t2"]
    assert not m.complete
    report = analyse(m)
    assert report.unmeasured_components == ["a"]


def test_principal_directions_are_orthonormal_and_ranked():
    """On raw (uncentred) input, where the rank ceiling does not apply."""
    rows = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    dirs, shares = principal_directions(rows)
    assert len(dirs) == 3
    assert shares == sorted(shares, reverse=True)
    for d in dirs:
        assert abs(sum(x * x for x in d) - 1.0) < 1e-9
    for i in range(len(dirs)):
        for j in range(i + 1, len(dirs)):
            assert abs(sum(a * b for a, b in zip(dirs[i], dirs[j]))) < 1e-9


def test_jacobi_finds_directions_in_a_centred_matrix():
    """Regression guard for the bug that motivated switching to Jacobi.

    Power iteration seeded with the uniform vector returns *zero* directions on
    any centred matrix, because every centred row sums to zero -- so the obvious
    starting vector is orthogonal to the entire row space, and the analysis
    silently reports "nothing varies" on exactly the input it exists to receive.
    Jacobi needs no starting vector and must find the structure that is there.
    """
    m = _matrix({
        "a": {"t1": 1.0, "t2": 0.0, "t3": 0.0},
        "b": {"t1": 0.0, "t2": 1.0, "t3": 0.0},
        "c": {"t1": 1.0, "t2": 1.0, "t3": 0.0},
    })
    rows = centre(m)
    # Double-centring: both the task columns and the component rows sum to zero.
    n_tasks = len(rows[0])
    for j in range(n_tasks):
        assert abs(sum(r[j] for r in rows)) < 1e-12, "each task column must sum to zero"
    for r in rows:
        assert abs(sum(r)) < 1e-12, "each component row must sum to zero"
    dirs, shares = principal_directions(rows)
    assert len(dirs) >= 1
    assert abs(sum(shares) - 1.0) < 1e-9


def test_select_tasks_prefers_the_task_that_adds_rank():
    """Two tasks respond proportionally; two more are independent.

    Selection is on rank, so a redundant task must not be chosen while a task
    that adds a direction remains. Built with three components so two axes are
    expressible at all (see the rank ceiling above).
    """
    m = _matrix({
        "a": {"twin1": 1.0, "twin2": 1.0, "other": 0.0, "plain": 1.0},
        "b": {"twin1": 0.0, "twin2": 0.0, "other": 1.0, "plain": 1.0},
        "c": {"twin1": 1.0, "twin2": 1.0, "other": 1.0, "plain": 1.0},
    })
    chosen = select_tasks(m, k=2)
    assert len(chosen) == 2
    assert len({"twin1", "twin2"} & set(chosen)) <= 1, (
        f"a redundant twin was selected: {chosen}"
    )


def test_select_tasks_never_exceeds_the_available_rank():
    """Selection stops when the remaining tasks add no direction.

    Note the trap this test first fell into: `select_tasks` chooses in the *full
    matrix's* centred space, so a sub-matrix built from the chosen tasks gets a
    different centring and is not comparable to it. The property asserted here is
    the one that does not depend on re-centring -- the selection cannot spend
    budget beyond the rank that exists.
    """
    m = _matrix({
        "a": {"t1": 1.0, "t2": 0.0, "t3": 1.0, "t4": 1.0},
        "b": {"t1": 0.0, "t2": 1.0, "t3": 0.0, "t4": 1.0},
        "c": {"t1": 0.0, "t2": 0.0, "t3": 1.0, "t4": 0.0},
    })
    available = len(principal_directions(centre(m))[0])
    chosen = select_tasks(m, k=len(m.tasks))
    assert 1 <= len(chosen) <= available, (
        f"picked {len(chosen)} tasks but only {available} directions exist"
    )
    # And the first pick must always be made when any direction exists at all.
    assert len(select_tasks(m, k=1)) == 1


def test_cosine_of_a_zero_vector_is_zero_not_one():
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0
    assert cosine([0.0, 0.0], [0.0, 0.0]) == 0.0
    assert abs(cosine([1.0, 0.0], [1.0, 0.0]) - 1.0) < 1e-12


def test_thresholds_are_declared_not_hidden():
    """A reader must be able to disagree with the constants and re-run."""
    assert 0.0 < AXIS_VARIANCE_SHARE < 1.0
    assert 0.0 < DUPLICATE_COSINE <= 1.0
    report = analyse(_matrix({"a": {"t1": 1.0}, "b": {"t1": 0.0}}))
    assert report.as_dict()["thresholds"]["duplicate_cosine"] == DUPLICATE_COSINE
