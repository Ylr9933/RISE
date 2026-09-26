"""Which components are actually different axes?

The dictionary of published harness components is built by extracting individual
mechanisms from published work at fine granularity. Fine granularity is the right
place to *start* -- collapsing early would hide whether two mechanisms are really
one -- but it cannot be where the dictionary ends, because nothing guarantees
that "sliding-window truncation" and "summary compression" are two mechanisms
rather than one mechanism with two names.

So the granularity is not decided by taste. It is measured:

    measure every component on the same probe tasks
        -> a response matrix R[component][task]
        -> components whose response vectors are proportional are ONE axis
        -> the number of independent axes is the rank of R, not len(R)

Two consequences worth stating before the code, because they are the reason this
module exists rather than a paragraph of prose in a paper:

1. **The output is a claim about the field, not only a preprocessing step.** The
   ratio ``len(components) / n_axes`` says how much of the vocabulary used to
   describe harness improvements is redundant. If thirty published mechanisms
   span five directions, that is a finding, and it is one nobody has reported --
   existing taxonomies (RRSI's nine component tags, HarnessX's nine dimensions,
   AHE's seven component types) are *asserted partitions*, never measured ones.

2. **It also de-risks the decomposition.** The sparse residual in
   ``measure.sparse_residual`` regresses a gain on the dictionary. Regressing on a
   basis whose members are proportional to each other is ill-posed: the
   coefficients are unidentifiable even when the fit is fine. Merging same-axis
   components is what makes the residual a number rather than an artifact of
   collinearity.

Method, in one line: centre each task across components (that removes the task's
own difficulty, which is a property of the task, not of any mechanism), then find
the directions the centred matrix actually varies along, and read the effective
rank from how much variance those directions carry.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

#: Components whose cosine similarity exceeds this are provisionally one axis.
#: 0.9 rather than 1.0 because two implementations of the same mechanism measured
#: on a finite task set will not produce byte-identical vectors -- the question is
#: whether they are distinguishable, and a 0.9 threshold is the point at which
#: they are not. It is a declared constant so a reader can disagree with it and
#: re-run, rather than a hidden one.
DUPLICATE_COSINE = 0.9

#: A principal direction counts as an axis when it carries at least this share of
#: the centred variance. Below this the direction is what is left after the real
#: axes -- sampling noise and per-task idiosyncrasy -- and treating it as an axis
#: would inflate the rank of a dictionary that is really lower-dimensional.
AXIS_VARIANCE_SHARE = 0.05


@dataclass
class ResponseMatrix:
    """``responses[component][task]`` -- measured gains, one component at a time.

    Every entry must come from a paired comparison (same task, harness with and
    without the component). Absolute scores are not admissible: they are dominated
    by task difficulty, which is exactly the quantity the centring step below
    exists to remove, and subtracting a per-task baseline afterwards is not the
    same measurement as pairing it in the first place.

    ``measured[component][task]`` distinguishes "measured, and the gain was zero"
    from "not measured". Collapsing those two into ``0.0`` is how a gap in the
    design turns into an apparent finding of no effect.
    """

    components: list[str]
    tasks: list[str]
    responses: dict[str, dict[str, float]] = field(default_factory=dict)
    measured: dict[str, dict[str, bool]] = field(default_factory=dict)

    def add(self, component: str, task: str, gain: float) -> None:
        self.responses.setdefault(component, {})[task] = float(gain)
        self.measured.setdefault(component, {})[task] = True

    def row(self, component: str) -> list[float]:
        return [self.responses.get(component, {}).get(t, 0.0) for t in self.tasks]

    def coverage(self, component: str) -> int:
        """How many tasks the component moved at all.

        A component that moves nothing is not evidence of a useless mechanism;
        it is evidence that this task set cannot see it. The distinction is kept
        because it decides whether to widen the probe set or drop the component.
        """
        row = self.responses.get(component, {})
        return sum(1 for t in self.tasks if row.get(t, 0.0) != 0.0)

    def unmeasured(self, component: str) -> list[str]:
        got = self.measured.get(component, {})
        return [t for t in self.tasks if not got.get(t, False)]

    @property
    def complete(self) -> bool:
        return all(not self.unmeasured(c) for c in self.components)


def centre(matrix: ResponseMatrix) -> list[list[float]]:
    """Double-centre: remove each task's responsiveness and each component's scale.

    Two distinct quantities have to go, and an earlier version of this function
    removed only the first -- which broke the property the rest of the analysis
    depends on.

    **Task mean.** A task every mechanism helps equally says nothing about which
    mechanism did the helping. That shared part is a property of the task -- how
    responsive it is to harness changes at all -- not of any mechanism, so it is
    subtracted. This is *not* baseline difficulty: the entries are paired gains
    (score with the component minus score without it, same task), so the task's
    own difficulty has already cancelled.

    **Component mean.** A mechanism whose effects are larger everywhere would
    otherwise dominate simply by being loud. This module locates directions, not
    magnitudes, so each component's average effect goes too and only its *pattern
    across tasks* remains.

    The second subtraction is what makes the first safe. Removing only the task
    mean does not preserve proportionality: ``[1,1,-1,-1]`` and ``[2,2,-2,-2]``
    are the same direction, but alongside two other components their
    task-centred forms came out at cosine 0.51, so two names for one mechanism
    would have been reported as two axes. Double-centring is invariant under
    scaling: if two rows are proportional and have equal row sums, subtracting
    the row mean leaves them proportional.

    Rows with no measured tasks are returned as zeros and are reported as
    unmeasured rather than silently treated as inert.
    """
    rows = [matrix.row(c) for c in matrix.components]
    n = len(rows)
    if n == 0:
        return []
    n_tasks = len(matrix.tasks)

    # 1. Each task's mean across the components measured on it.
    for j in range(n_tasks):
        task = matrix.tasks[j]
        present = [rows[i][j] for i in range(n)
                   if matrix.measured.get(matrix.components[i], {}).get(task, False)]
        if not present:
            continue
        mean = sum(present) / len(present)
        for i in range(n):
            if matrix.measured.get(matrix.components[i], {}).get(task, False):
                rows[i][j] -= mean

    # 2. Each component's mean across the tasks it was measured on.
    for i, comp in enumerate(matrix.components):
        idx = [j for j in range(n_tasks)
               if matrix.measured.get(comp, {}).get(matrix.tasks[j], False)]
        if not idx:
            continue
        mean = sum(rows[i][j] for j in idx) / len(idx)
        for j in idx:
            rows[i][j] -= mean

    return rows


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _norm(a: list[float]) -> float:
    return math.sqrt(_dot(a, a))


def cosine(a: list[float], b: list[float]) -> float:
    na, nb = _norm(a), _norm(b)
    if na == 0.0 or nb == 0.0:
        # A component that moved nothing has no direction. It is not similar to
        # anything and not dissimilar to anything; returning 0.0 keeps it out of
        # every duplicate group, where `coverage` will report it separately.
        return 0.0
    return _dot(a, b) / (na * nb)


def principal_directions(rows: list[list[float]], n_directions: int | None = None,
                         sweeps: int = 100, tol: float = 1e-12
                         ) -> tuple[list[list[float]], list[float]]:
    """Leading directions of the row space, by Jacobi eigendecomposition.

    Deliberately not numpy: ``rise`` reads files and computes, and carries no
    runtime dependency so that it can be pointed at someone else's checkout. The
    matrices here are tens by tens, so a cyclic Jacobi sweep converges in
    milliseconds and the whole analysis is instantaneous.

    Jacobi rather than power iteration, and the reason is a bug this code had:
    power iteration needs a starting vector, the obvious choice is the uniform
    vector, and after task-centring every row sums to zero -- so the uniform
    vector is *orthogonal to the entire row space* and the iteration exits
    immediately reporting zero axes. A method that silently returns "nothing
    varies" on exactly the input it is built to receive is worse than a slow one.

    Returns ``(directions, variance_shares)``, sorted by decreasing variance.
    """
    if not rows:
        return [], []
    m, n = len(rows), len(rows[0])
    if m == 0 or n == 0:
        return [], []

    # Gram matrix A A^T: m x m, and its eigenvectors give the principal
    # directions in row space as combinations of the rows.
    gram = [[_dot(rows[i], rows[j]) for j in range(m)] for i in range(m)]
    total_var = sum(gram[i][i] for i in range(m))
    if total_var == 0.0:
        return [], []

    # Cyclic Jacobi.
    vectors = [[1.0 if i == j else 0.0 for j in range(m)] for i in range(m)]
    for _ in range(sweeps):
        off = sum(gram[i][j] ** 2 for i in range(m) for j in range(i + 1, m))
        if off <= tol:
            break
        for p in range(m - 1):
            for q in range(p + 1, m):
                if abs(gram[p][q]) <= tol:
                    continue
                theta = (gram[q][q] - gram[p][p]) / (2.0 * gram[p][q])
                t = (1.0 if theta >= 0 else -1.0) / (
                    abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                for k in range(m):
                    gkp, gkq = gram[k][p], gram[k][q]
                    gram[k][p] = c * gkp - s * gkq
                    gram[k][q] = s * gkp + c * gkq
                for k in range(m):
                    gpk, gqk = gram[p][k], gram[q][k]
                    gram[p][k] = c * gpk - s * gqk
                    gram[q][k] = s * gpk + c * gqk
                for k in range(m):
                    vkp, vkq = vectors[k][p], vectors[k][q]
                    vectors[k][p] = c * vkp - s * vkq
                    vectors[k][q] = s * vkp + c * vkq

    eigenvalues = [gram[i][i] for i in range(m)]
    order = sorted(range(m), key=lambda i: (-eigenvalues[i], i))

    directions: list[list[float]] = []
    shares: list[float] = []
    for i in order:
        lam = eigenvalues[i]
        if lam <= 1e-15:
            continue
        # Direction in task space: sum_j vectors[j][i] * rows[j], normalised.
        vec = [0.0] * n
        for j in range(m):
            w = vectors[j][i]
            if w:
                rj = rows[j]
                for k in range(n):
                    vec[k] += w * rj[k]
        nrm = _norm(vec)
        if nrm <= 1e-15:
            continue
        directions.append([x / nrm for x in vec])
        shares.append(lam / total_var)
        if n_directions is not None and len(directions) >= n_directions:
            break

    return directions, shares


def _group_by_cosine(components: list[str], rows: list[list[float]],
                     coverage: dict[str, int], threshold: float) -> list[list[int]]:
    """Union-find over "these two respond the same way".

    Transitive closure rather than a partition by best match: if A~B and B~C,
    reporting A and C as different axes while both match B would be an artifact
    of the ordering, not a finding.

    Components with zero coverage are excluded and each reported as its own
    group. The exclusion is keyed on ``coverage`` -- the *raw* response -- rather
    than on the norm of the centred row, and the distinction cost a bug: after
    centring, an inert component's row is the negated column mean, whose norm is
    generally nowhere near zero (0.47 in the fixture that caught this). Every
    inert component shares that same centred row, so a naive cosine grouping
    merges them all into one confident-looking axis -- a claim about mechanisms
    that is really a claim about the task set.

    Reading the untransformed data is the general lesson: a predicate answering
    "did this component do anything?" must not be evaluated on a transformed
    matrix, because the transform is what makes the answer unreadable.
    """
    active = [i for i in range(len(components)) if coverage.get(components[i], 0) > 0]
    inert = [i for i in range(len(components)) if i not in set(active)]

    parent = {i: i for i in active}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a in range(len(active)):
        for b in range(a + 1, len(active)):
            i, j = active[a], active[b]
            if cosine(rows[i], rows[j]) >= threshold:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[max(ri, rj)] = min(ri, rj)

    groups: dict[int, list[int]] = {}
    for i in active:
        groups.setdefault(find(i), []).append(i)
    ordered = [groups[k] for k in sorted(groups)]
    ordered.extend([i] for i in sorted(inert))
    return ordered


def select_tasks(matrix: ResponseMatrix, k: int) -> list[str]:
    """Choose ``k`` tasks that separate the components best.

    Greedy on leverage: repeatedly take the task that most increases the rank of
    the chosen block, breaking ties on the variance it contributes. The point of
    selecting rather than using everything is that a task set is only as good as
    its most redundant member -- a hundred tasks that all respond identically
    carry the information of one.

    Note what this optimises: the *rank* of the response block, without reference
    to any hypothesis about what the components are. A task set selected to
    maximise rank is the set on which the decomposition is least able to hide
    collinearity, so a residual computed on it is a harder test than one computed
    on a set chosen to look favourable.
    """
    if k <= 0 or not matrix.components:
        return []
    rows = centre(matrix)
    chosen: list[int] = []
    basis: list[list[float]] = []

    def rank_increase(col: list[float], basis: list[list[float]]) -> float:
        resid = list(col)
        for b in basis:
            proj = _dot(resid, b)
            resid = [x - proj * y for x, y in zip(resid, b)]
        return _norm(resid)

    remaining = list(range(len(matrix.tasks)))
    while remaining and len(chosen) < k:
        scored = [(rank_increase([rows[i][j] for i in range(len(rows))], basis), j)
                  for j in remaining]
        score, j = max(scored, key=lambda p: (round(p[0], 12), -p[1]))
        if score <= 1e-12:
            break  # every remaining task is a combination of the chosen ones
        chosen.append(j)
        col = [rows[i][j] for i in range(len(rows))]
        resid = list(col)
        for b in basis:
            proj = _dot(resid, b)
            resid = [x - proj * y for x, y in zip(resid, b)]
        nrm = _norm(resid)
        if nrm > 0:
            basis.append([x / nrm for x in resid])
        remaining.remove(j)

    return [matrix.tasks[j] for j in chosen]


@dataclass
class AxisReport:
    """What the response matrix says about the component vocabulary."""

    n_components: int = 0
    n_tasks: int = 0
    n_axes: int = 0
    variance_shares: list[float] = field(default_factory=list)
    groups: list[list[str]] = field(default_factory=list)
    loadings: dict[str, list[float]] = field(default_factory=dict)
    coverage: dict[str, int] = field(default_factory=dict)
    redundant_tasks: int = 0
    unmeasured_components: list[str] = field(default_factory=list)
    duplicate_cosine: float = DUPLICATE_COSINE
    axis_variance_share: float = AXIS_VARIANCE_SHARE

    @property
    def redundancy(self) -> float | None:
        """Components per independent axis.

        The headline number, and the one a reader should be able to disagree
        with: 1.0 means every name in the vocabulary is a distinct mechanism,
        2.0 means half the vocabulary is duplicate naming. ``None`` when no axes
        were found, which is a statement about the measurement (nothing varied)
        and not a claim that the vocabulary is infinitely redundant.
        """
        if not self.n_axes:
            return None
        return self.n_components / self.n_axes

    def as_dict(self) -> dict:
        return {
            "n_components": self.n_components,
            "n_tasks": self.n_tasks,
            "n_axes": self.n_axes,
            "components_per_axis": self.redundancy,
            "variance_shares": self.variance_shares,
            "groups": self.groups,
            "loadings": self.loadings,
            "coverage": self.coverage,
            "redundant_tasks": self.redundant_tasks,
            "unmeasured_components": self.unmeasured_components,
            "thresholds": {
                "duplicate_cosine": self.duplicate_cosine,
                "axis_variance_share": self.axis_variance_share,
            },
        }


def analyse(matrix: ResponseMatrix) -> AxisReport:
    """Same-axis detection, effective rank, and per-component diagnostics."""
    unmeasured = [c for c in matrix.components if matrix.unmeasured(c)]
    report = AxisReport(
        n_components=len(matrix.components),
        n_tasks=len(matrix.tasks),
        coverage={c: matrix.coverage(c) for c in matrix.components},
        unmeasured_components=unmeasured,
    )
    if not matrix.components or not matrix.tasks:
        return report

    rows = centre(matrix)
    directions, shares = principal_directions(rows)
    report.variance_shares = [round(s, 6) for s in shares]
    report.n_axes = sum(1 for s in shares if s >= AXIS_VARIANCE_SHARE)

    counts = [0] * len(matrix.tasks)
    groups = _group_by_cosine(matrix.components, rows, report.coverage,
                              DUPLICATE_COSINE)
    report.groups = [[matrix.components[i] for i in g] for g in groups]

    # Loadings: how strongly each component projects onto each axis, signed.
    for i, comp in enumerate(matrix.components):
        report.loadings[comp] = [round(_dot(rows[i], d), 6)
                                 for d in directions[:max(report.n_axes, 1)]]

    # A task is redundant when its centred column is (near) zero: no component
    # behaviour distinguishes it. Reported rather than dropped silently, because
    # a large count means the probe set is mostly filler.
    for j in range(len(matrix.tasks)):
        col = [rows[i][j] for i in range(len(rows))]
        if _norm(col) < 1e-9:
            counts[j] += 1
    report.redundant_tasks = sum(counts)

    return report
