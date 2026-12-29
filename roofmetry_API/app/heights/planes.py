"""Finding the flat faces of a roof in laser points (API-13). Plain functions on arrays."""

from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

# --- limits. Starting values, tried on few real roofs. ------------------------------------
NEIGHBOURS = 12  # points used for the slope at one point
SMOOTH_M = 0.08  # a point is on a flat face when its neighbours are this flat
OFF_PLANE_M = 0.12  # how far a point may be above or below its face
TURN_COS = np.cos(np.radians(14))  # and how much its own slope may differ
MIN_POINTS = 12
MIN_AREA_M2 = 3.0
SEEDS = 150
SAME_SLOPE = 0.06  # neighbours that differ less than this (0.7 in 12) are one face
SAME_HEIGHT_M = 0.12


@dataclass(frozen=True)
class Plane:
    """z = a * east + b * north + c"""

    a: float
    b: float
    c: float

    def at(self, xy: np.ndarray) -> np.ndarray:
        return self.a * xy[:, 0] + self.b * xy[:, 1] + self.c

    @property
    def normal(self) -> np.ndarray:
        n = np.array([-self.a, -self.b, 1.0])
        return n / np.linalg.norm(n)


def fit(points: np.ndarray) -> Plane:
    """Least squares, worked out around the middle so large coordinates do no harm."""
    middle = points.mean(axis=0)
    p = points - middle
    (a, b), *_ = np.linalg.lstsq(p[:, :2], p[:, 2], rcond=None)
    return Plane(float(a), float(b), float(middle[2] - a * middle[0] - b * middle[1]))


def local_slopes(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each point the direction its neighbourhood faces, and how flat it is (m)."""
    k = min(NEIGHBOURS, len(points))
    _, near = cKDTree(points).query(points, k=k)
    group = points[near]
    group = group - group.mean(axis=1, keepdims=True)
    spread = np.einsum("nki,nkj->nij", group, group) / k
    size, direction = np.linalg.eigh(spread)
    normal = direction[:, :, 0]
    normal = normal * np.where(normal[:, 2:] < 0, -1.0, 1.0)
    return normal, np.sqrt(np.maximum(size[:, 0], 0))


def spacing(xy: np.ndarray) -> float:
    """Usual distance between neighbouring points."""
    if len(xy) < 5:
        return 1.0
    distance, _ = cKDTree(xy).query(xy, k=5)
    return float(np.median(distance[:, 4]))


def connected(xy: np.ndarray, reach: float) -> np.ndarray:
    """A group number for each point; groups are further apart than `reach`."""
    pairs = cKDTree(xy).query_pairs(reach, output_type="ndarray")
    n = len(xy)
    links = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
    return connected_components(links, directed=False)[1]


def find_planes(points: np.ndarray) -> tuple[list[Plane], np.ndarray]:
    """The flat faces, largest first, and for each point the number of its face or -1.
    Always the same answer for the same points: nothing is drawn by chance."""
    label = np.full(len(points), -1)
    if len(points) < MIN_POINTS:
        return [], label
    normal, rough = local_slopes(points)
    xy = points[:, :2]
    apart = spacing(xy)
    reach = max(1.0, 2.5 * apart)
    fewest = max(MIN_POINTS, int(MIN_AREA_M2 / max(apart, 0.1) ** 2 * 0.5))
    smooth = rough < SMOOTH_M
    planes: list[Plane] = []

    while True:
        free = np.flatnonzero((label < 0) & smooth)
        if len(free) < fewest:
            break
        seeds = free[np.linspace(0, len(free) - 1, min(SEEDS, len(free))).astype(int)]
        n, at = normal[seeds], points[seeds]
        steep = np.maximum(n[:, 2], 0.2)
        a, b = -n[:, 0] / steep, -n[:, 1] / steep
        c = at[:, 2] - a * at[:, 0] - b * at[:, 1]
        some = free[:: max(1, len(free) // 4000)]
        off = np.abs(np.outer(points[some, 0], a) + np.outer(points[some, 1], b) + c
                     - points[some, 2][:, None])  # fmt: skip
        votes = ((off < OFF_PLANE_M) & (normal[some] @ n.T > TURN_COS)).sum(axis=0)
        found = None
        for best in np.argsort(-votes, kind="stable")[:8]:
            plane = Plane(float(a[best]), float(b[best]), float(c[best]))
            found = _grow(points, normal, free, seeds[best], plane, reach)
            if found is not None and len(found[1]) >= fewest:
                break
            found = None
        if found is None:
            break
        plane, members = found
        label[members] = len(planes)
        planes.append(plane)

    planes, label = _merge(points, planes, label, reach)
    # Points that were too uneven for the search (near edges) join the face they lie on.
    label = _join_rest(points, planes, label, reach)
    order = np.argsort([-np.count_nonzero(label == i) for i in range(len(planes))], kind="stable")
    renumbered = np.full(len(points), -1)
    for new, old in enumerate(order):
        renumbered[label == old] = new
    return [planes[i] for i in order], renumbered


def _grow(points, normal, free, seed, plane, reach):
    members = None
    for _ in range(4):
        near = np.abs(plane.at(points[free]) - points[free, 2]) < OFF_PLANE_M
        near &= normal[free] @ plane.normal > TURN_COS
        members = free[near]
        if len(members) < MIN_POINTS:
            return None
        group = connected(points[members, :2], reach)
        # The part around the seed, or the largest when the seed itself dropped out.
        mine = group[members == seed]
        keep = mine[0] if len(mine) else np.bincount(group).argmax()
        members = members[group == keep]
        if len(members) < MIN_POINTS:
            return None
        plane = fit(points[members])
    return plane, members


def _merge(points, planes, label, reach):
    """Join neighbours that are the same face, cut in two by noise."""
    planes = list(planes)
    changed = True
    while changed:
        changed = False
        for i in range(len(planes)):
            for j in range(i + 1, len(planes)):
                p, q = planes[i], planes[j]
                if p is None or q is None or np.hypot(p.a - q.a, p.b - q.b) > SAME_SLOPE:
                    continue
                pi, pj = points[label == i], points[label == j]
                near = cKDTree(pi[:, :2]).query(pj[:, :2])[0] < 1.5 * reach
                if not near.any():
                    continue
                border = pj[near]
                if np.abs(p.at(border) - q.at(border)).mean() > SAME_HEIGHT_M:
                    continue
                label[label == j] = i
                planes[i], planes[j] = fit(points[label == i]), None
                changed = True
    kept = [i for i, p in enumerate(planes) if p is not None]
    out = np.full(len(label), -1)
    for new, old in enumerate(kept):
        out[label == old] = new
    return [planes[i] for i in kept], out


def _join_rest(points, planes, label, reach):
    label = label.copy()
    rest = np.flatnonzero(label < 0)
    if not planes or len(rest) == 0:
        return label
    best = np.full(len(rest), OFF_PLANE_M)
    choice = np.full(len(rest), -1)
    for i, plane in enumerate(planes):
        off = np.abs(plane.at(points[rest]) - points[rest, 2])
        near = cKDTree(points[label == i][:, :2]).query(points[rest, :2])[0] < reach
        better = near & (off < best)
        best[better], choice[better] = off[better], i
    label[rest] = choice
    return label
