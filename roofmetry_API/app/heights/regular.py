"""Roof faces for a house built at right angles.

On most houses every face looks one of four ways and the main faces share one pitch. Laser
points show both well, but not exactly where a face ends. So the faces are first lined up
with the house. Their borders then follow from geometry: a hip or valley is where two faces
have the same height, and a gable wall runs along the house. Each piece of roof goes to the
face that its points lie on, with as little border as the points allow.

`regular_faces` gives None for any other roof; app/heights/engine.py then keeps its own way.
Plain functions, and the same points always give the same faces.
"""

import math
from dataclasses import dataclass
from itertools import combinations

import numpy as np
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import breadth_first_order, connected_components, maximum_flow
from scipy.spatial import cKDTree
from shapely import STRtree
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from app.heights.planes import Plane, connected, local_slopes, spacing
from app.heights.shapes import DOT_M2, polygons, trace

# --- limits. Starting values, tried on few real roofs. ------------------------------------
STEEP = 1.5 / 12  # flatter faces do not tell which way the house stands
TURNED_DEG = 5.0  # a face this close to the direction of the house is meant to follow it
IN_LINE = 0.85  # share of the steep points that must follow the house
SAME_PITCH = 0.7 / 12  # pitches closer together than this are meant to be one
BLUR_M = 1.3  # a face of another direction narrower than this is only a blurred hip or ridge
LOW_FLAT_M = 2.7  # a flat face lower than this above the ground,
UNDER_EAVE_M = 0.7  # and this far below the eaves of the house, is a hedge or a fence
ON_FACE_M = 0.15
FLAT_M = 0.10
OFF_M = 0.25  # a point further from a face than this speaks against it fully
SMALL_STEP_M = 0.10
CLEAR_STEP_M = 0.35
STEP_M = 0.30  # faces further apart in height than this do not meet
FACE_NEAR_M = 1.5  # a face reaches at most this far past its last point
SAME_LINE_M = 0.35
GUESSED_LINE_M = 0.6  # a border nobody saw is used only this far from any other
BORDER_COST = 0.03  # m2 of wrong roof that a metre of border must save
STEP_COST = 0.30  # and more for a metre of border with a step of one metre
MIN_FACE_M2 = 1.5
SMALL_M2 = 25.0  # the sides of faces up to this size are possible borders too
SAME_M = 0.10
STRIP_M = 0.40
TOUCH_M = 0.35  # a corner this close to another corner or border lies on it
KINK_M = 0.35  # smaller bends in a border come from the way the roof was cut
MIN_POINTS = 10
MOST_PIECES = 6000


@dataclass(frozen=True)
class Shaped:
    shape: Polygon
    plane: Plane


def regular_faces(
    xyz: np.ndarray, planes: list[Plane], label: np.ndarray, outline, traced: bool, ground: float
) -> tuple[list[Shaped], Polygon] | None:
    """The faces and the outline they fill, or None when the house is not built that way.
    `traced`: the outline came from the points, so it may be traced again without hedges."""
    turn = _direction(planes, label)
    if turn is None:
        return None
    cos, sin = math.cos(turn), math.sin(turn)
    into = np.array([[cos, -sin], [sin, cos]])  # row vectors: metres to the house's own axes
    middle = xyz[:, :2].mean(axis=0)
    p = np.column_stack([(xyz[:, :2] - middle) @ into, xyz[:, 2]])
    hedges, planes, label = _lined_up(
        p, planes, label, into, middle, ground if traced else -math.inf
    )
    if not planes:
        return None
    p, label = p[~hedges], label[~hedges]

    own = shapely.transform(outline, lambda c: (c - middle) @ into)
    if traced:
        # Also points on no face, where they lie flat: near trees a small roof has few others.
        flat = (label >= 0) | (local_slopes(p - p.mean(axis=0))[1] < FLAT_M)
        again = trace(p[flat, :2], (own.centroid.x, own.centroid.y))
        if again is None or not again.is_valid:
            return None
        own = again
    inside = shapely.contains_xy(own.buffer(0.3), p[:, 0], p[:, 1])
    p, label = p[inside], label[inside]

    pieces = _pieces(p, planes, label, own)
    if not pieces or len(pieces) > MOST_PIECES:
        return None
    owner = _share_out(p, planes, label, pieces, own.area / len(p))
    whose, shapes = _fitting(planes, pieces, owner)
    whose, plain = _settled(whose, shapes, planes)

    def back(coords):
        return coords @ into.T + middle

    out = []
    for f, shape in zip(whose, plain, strict=True):
        slope = np.array([planes[f].a, planes[f].b]) @ into.T
        height = float(planes[f].c - slope @ middle)
        plane = Plane(float(slope[0]), float(slope[1]), height)
        out.append(Shaped(shapely.transform(shape, back), plane))
    return (out, shapely.transform(own, back)) if out else None


def _fitting(planes, pieces, owner) -> tuple[list[int], list[Polygon]]:
    """The pieces of each face put together. All borders come from one network of lines, so
    neighbours share them exactly, also where a face around a dormer had to be cut."""
    whose, shapes = [], []
    for f, plane in enumerate(planes):
        mine = [q for q, o in zip(pieces, owner, strict=True) if o == f]
        for part in polygons(unary_union(mine)) if mine else []:
            for whole in _cut_open(part, plane):
                whose.append(f)
                shapes.append(whole)
    network = shapely.union_all([s.boundary for s in shapes], grid_size=0.001)
    fitting = [q for q in polygonize(network) if q.area > DOT_M2]
    tree = STRtree(shapes)
    out = []
    for q in fitting:
        at = q.representative_point()
        near = tree.query(at, predicate="within")
        out.append(whose[near[0]] if len(near) else whose[tree.nearest(at)])
    return out, fitting


def _settled(whose, shapes, planes) -> tuple[list[int], list[Polygon]]:
    """The same faces without corners that nearly touch each other or a border: the end of
    a dormer just below the ridge ends on the ridge. Ridges and hips themselves stay
    straight. Afterwards the faces are built again from the shared lines."""
    whole = unary_union(shapes)
    outer = unary_union([LineString(r.coords) for q in polygons(whole)
                         for r in (q.exterior, *q.interiors)])  # fmt: skip
    corners = {
        (round(x, 3), round(y, 3))
        for q in polygons(whole.simplify(0.05))
        for r in (q.exterior, *q.interiors)
        for x, y in r.coords
    }
    # First only corners in nearly the same place, then straight borders, then the rest.
    for reach in (SAME_M, TOUCH_M):
        rings = [[(round(x, 3), round(y, 3)) for x, y in s.exterior.coords[:-1]] for s in shapes]
        for _ in range(4):
            before = rings
            rings = _onto_borders(_onto_corners(rings, outer, corners, reach), outer, reach)
            if rings == before:
                break
        whose, shapes = _rebuilt(rings, whose, shapes, planes)
        if reach < TOUCH_M:
            plain = list(shapely.coverage_simplify(shapes, KINK_M))
            if all(isinstance(q, Polygon) and q.is_valid and not q.is_empty for q in plain):
                shapes = plain
    return whose, shapes


def _rebuilt(rings, whose, shapes, planes) -> tuple[list[int], list[Polygon]]:
    lines = [LineString([*r, r[0]]) for r in rings if len(r) >= 2]
    made = [q for q in polygonize(shapely.union_all(lines, grid_size=0.001)) if q.area > DOT_M2]
    mine: dict[int, list[Polygon]] = {}
    for q in made:
        best = max(range(len(shapes)), key=lambda n: shapes[n].intersection(q).area)
        mine.setdefault(best, []).append(q)
    parts = [(whose[n], q) for n, own in mine.items() for q in polygons(unary_union(own))]
    faces, out = [], []
    for f, part in _without_strips(parts):
        for whole in _cut_open(part, planes[f]):
            faces.append(f)
            out.append(whole)
    return faces, out


def _without_strips(parts):
    """A strip too narrow for a face goes to the neighbour it shares most border with, so
    that nothing of the roof is lost."""
    parts = list(parts)
    stuck = 0
    while stuck < len(parts):
        parts.sort(key=lambda fq: 2 * fq[1].area / fq[1].length)
        q = parts[stuck][1]
        if 2 * q.area / q.length >= STRIP_M:
            break
        shared = [
            q.boundary.intersection(o.boundary).length if o is not q else 0.0 for _, o in parts
        ]
        k = int(np.argmax(shared))
        whole = unary_union([q, parts[k][1]])
        if shared[k] < 0.01 or not isinstance(whole, Polygon):
            stuck += 1
            continue
        parts[k] = (parts[k][0], whole)
        parts.pop(stuck)
        stuck = 0
    return parts


def _onto_corners(rings, outer, corners, reach):
    """Corners close together become one: a corner of the building, or else the one where
    most faces meet."""
    meet: dict[tuple, int] = {}
    for p in (p for ring in rings for p in ring):
        meet[p] = meet.get(p, 0) + 1
    edge = {p for p in meet if outer.distance(shapely.Point(p)) < 0.01}
    corner = edge & corners
    order = sorted(meet, key=lambda p: (p not in corner, p not in edge, -meet[p], p))
    new: dict[tuple, tuple] = {}
    kept: list[tuple] = []
    for p in order:
        near = min(kept, key=lambda q: math.dist(p, q), default=None)
        free = p not in corner and (p not in edge or near in edge)
        if near is not None and free and math.dist(p, near) < reach:
            new[p] = near
        else:
            new[p] = p
            kept.append(p)
    return _changed(rings, new)


def _onto_borders(rings, outer, reach):
    """A corner inside the roof that lies just beside a border of other faces moves onto it."""
    sides = sorted({tuple(sorted((a, b))) for r in rings
                    for a, b in zip(r, [*r[1:], r[0]], strict=True) if a != b})  # fmt: skip
    if not sides:
        return rings
    lines = [LineString(s) for s in sides]
    tree = STRtree(lines)
    new = {}
    for p in sorted({p for r in rings for p in r}):
        at = shapely.Point(p)
        if outer.distance(at) < 0.01:
            continue
        near = [k for k in tree.query(at, predicate="dwithin", distance=reach)
                if p not in sides[k]]  # fmt: skip
        if not near:
            continue
        line = max((lines[k] for k in near), key=lambda s: s.length)
        if line.distance(at) < 0.002:
            continue
        x, y = line.interpolate(line.project(at)).coords[0]
        new[p] = (round(x, 3), round(y, 3))
    return _changed(rings, new)


def _changed(rings, new):
    out = []
    for ring in rings:
        moved = [new.get(p, p) for p in ring]
        out.append([p for p, q in zip(moved, [moved[-1], *moved[:-1]], strict=True) if p != q])
    return out


def _cut_open(shape: Polygon, plane: Plane) -> list[Polygon]:
    """A section is one ring of corners, so a face around a dormer is cut downhill through
    a corner of the dormer, near its middle: often the end of its ridge."""
    shape = Polygon(shape.exterior, [r for r in shape.interiors if Polygon(r).area > DOT_M2])
    if not shape.interiors:
        return [shape]
    hole = max((Polygon(r) for r in shape.interiors), key=lambda h: h.area)
    size = math.hypot(plane.a, plane.b)
    dx, dy = (plane.a / size, plane.b / size) if size > 0.02 else (0.0, 1.0)
    middle = hole.centroid
    x, y = min(
        hole.exterior.coords, key=lambda c: abs((c[0] - middle.x) * dy - (c[1] - middle.y) * dx)
    )
    far = 2 * math.hypot(shape.bounds[2] - shape.bounds[0], shape.bounds[3] - shape.bounds[1])
    cut = LineString([(x - dx * far, y - dy * far), (x + dx * far, y + dy * far)])
    parts = [
        p for p in polygonize(unary_union([shape.boundary, cut]))
        if shape.contains(p.representative_point())
    ]  # fmt: skip
    return [q for p in parts for q in _cut_open(p, plane)] if len(parts) > 1 else [shape]


# --- lining up ----------------------------------------------------------------------------


def _direction(planes: list[Plane], label: np.ndarray) -> float | None:
    """How far the house is turned (radians, within 45 degrees), or None when its faces do
    not look four ways only."""
    slope = np.array([math.hypot(p.a, p.b) for p in planes])
    angle = np.array([math.atan2(p.b, p.a) for p in planes])
    size = np.array([np.count_nonzero(label == i) for i in range(len(planes))], float)
    size[slope < STEEP] = 0
    if size.sum() == 0:
        return None
    turn = float(np.angle(np.sum(size * np.exp(4j * angle))) / 4)
    for _ in range(3):  # again without the faces that look another way
        good = size * (np.abs(_beside(angle, turn)) < math.radians(TURNED_DEG))
        if good.sum() < IN_LINE * size.sum():
            return None
        turn = float(np.angle(np.sum(good * np.exp(4j * angle))) / 4)
    return turn


def _beside(angle, turn: float):
    """How far a direction is from the nearest of the four of the house (radians)."""
    return (angle - turn + math.pi / 4) % (math.pi / 2) - math.pi / 4


def _lined_up(p, planes, label, into, middle, ground):
    """The planes on the house's own axes, looking exactly four ways and with shared
    pitches, without blurred borders and hedges (none when the ground is not given); and each point's face again. First which
    points are hedges."""
    hedges = np.zeros(len(p), bool)
    size = [np.count_nonzero(label == i) for i in range(len(planes))]
    slopes = [np.array([q.a, q.b]) @ into for q in planes]
    follows = []
    for s in slopes:
        off = abs(_beside(math.atan2(s[1], s[0]), 0.0))
        follows.append(math.hypot(*s) >= STEEP and off < math.radians(2 * TURNED_DEG))

    steep = [math.hypot(*s) for s in slopes]
    shared: list[float] = []  # pitches of the house, the one with most points first
    left = [i for i in range(len(planes)) if follows[i]]
    while left:
        best = max(left, key=lambda i: sum(size[j] for j in left if _same(steep, i, j)))
        mine = [j for j in left if _same(steep, best, j)]
        shared.append(float(np.average([steep[j] for j in mine], weights=[size[j] for j in mine])))
        left = [j for j in left if j not in mine]

    eaves = [np.percentile(p[label == i, 2], 2) for i in range(len(planes)) if follows[i]]
    house = float(np.median(eaves)) if eaves else math.inf
    new: list[Plane] = []
    source: list[int] = []
    for i, s in enumerate(slopes):
        mine = p[label == i]
        a, b = float(s[0]), float(s[1])
        if _is_blur(i, p, label, slopes, size):
            continue
        if follows[i]:
            pitch = min(shared, key=lambda v: abs(v - steep[i]))
            a, b = (
                (math.copysign(pitch, a), 0.0)
                if abs(a) > abs(b)
                else (0.0, math.copysign(pitch, b))
            )
        elif steep[i] >= STEEP and _width(mine[:, :2]) < BLUR_M:
            continue
        elif steep[i] < STEEP:
            high = float(np.median(mine[:, 2]))
            if high < ground + LOW_FLAT_M and high < house - UNDER_EAVE_M:
                hedges |= label == i
                continue
        c = float(np.median(mine[:, 2] - a * mine[:, 0] - b * mine[:, 1]))
        new.append(Plane(a, b, c))
        source.append(i)

    # Points of what was left out, and those on no face, go to the nearest face they lie on.
    out = np.full(len(p), -1)
    for n, i in enumerate(source):
        out[label == i] = n
    reach = max(1.0, 3 * spacing(p[:, :2]))
    for _ in range(2):
        off = np.full((len(p), len(new)), np.inf)
        for n, plane in enumerate(new):
            if not (out == n).any():
                continue
            near = cKDTree(p[out == n, :2]).query(p[:, :2], distance_upper_bound=reach)[0]
            ok = np.isfinite(near)
            off[ok, n] = np.abs(plane.at(p[ok, :2]) - p[ok, 2])
        if not new:
            break
        best = off.argmin(axis=1)
        out = np.where(off[np.arange(len(p)), best] < ON_FACE_M, best, -1)
    out[hedges] = -1
    return hedges, *_one_each(new, out)


def _is_blur(i: int, p, label, slopes, size) -> bool:
    """A narrow strip along a ridge whose points lie almost on the two large faces beside
    it: the laser rounds a ridge off. It may follow the house like a real face."""
    mine = p[label == i]
    if len(mine) < 3 or _width(mine[:, :2]) >= BLUR_M:
        return False
    near = np.zeros(len(mine), bool)
    for j, (a, b) in enumerate(slopes):
        if size[j] < 3 * size[i]:
            continue
        other = p[label == j]
        c = np.median(other[:, 2] - a * other[:, 0] - b * other[:, 1])
        near |= np.abs(a * mine[:, 0] + b * mine[:, 1] + c - mine[:, 2]) < OFF_M
    return bool(near.mean() > 0.8)


def _same(steep, i, j) -> bool:
    return abs(steep[i] - steep[j]) < SAME_PITCH


def _width(xy: np.ndarray) -> float:
    """Usual width of a strip of points, across its long direction."""
    away = xy - xy.mean(axis=0)
    across = np.linalg.svd(away, full_matrices=False)[2][1]
    return float(math.sqrt(12) * np.std(away @ across))


def _one_each(planes: list[Plane], label: np.ndarray) -> tuple[list[Plane], np.ndarray]:
    """Planes that became the same one are one face. Those without points are dropped."""
    kept: list[Plane] = []
    out = np.full(len(label), -1)
    order = sorted(range(len(planes)), key=lambda i: -np.count_nonzero(label == i))
    for i in order:
        mine = label == i
        if np.count_nonzero(mine) < MIN_POINTS:
            continue
        q = planes[i]
        same = next(
            (n for n, k in enumerate(kept)
             if (k.a, k.b) == (q.a, q.b) and abs(k.c - q.c) < ON_FACE_M), None,
        )  # fmt: skip
        if same is None:
            same = len(kept)
            kept.append(q)
        out[mine] = same
    return kept, out


# --- cutting ------------------------------------------------------------------------------


def _pieces(p, planes, label, outline) -> list[Polygon]:
    """The outline cut along every line that may be a border."""
    west, south, east, north = outline.bounds
    far = 2 * math.hypot(east - west, north - south) + 10
    reach = max(1.0, 3 * spacing(p[:, :2]))
    trees = [cKDTree(p[label == i, :2]) for i in range(len(planes))]
    meets: list[tuple] = []  # (x, y, dx, dy)
    level: list[tuple] = []  # (points on it, 0 for x or 1 for y, position)
    for i, j in combinations(range(len(planes)), 2):
        gap, near = trees[i].query(trees[j].data, distance_upper_bound=reach)
        ok = np.isfinite(gap)
        if np.count_nonzero(ok) < 3:
            continue
        between = (trees[j].data[ok] + trees[i].data[near[ok]]) / 2
        q, r = planes[i], planes[j]
        apart = np.abs(q.at(between) - r.at(between))
        a, b = q.a - r.a, q.b - r.b
        size = math.hypot(a, b)
        if size > 0.05 and np.count_nonzero(apart / size < 0.6) >= 3:
            on = between[apart / size < 0.6].mean(axis=0)
            away = (a * on[0] + b * on[1] + q.c - r.c) / size
            meets.append((on[0] - away * a / size, on[1] - away * b / size, -b / size, a / size))
        steps = between[apart > STEP_M]
        for axis in (0, 1):
            level += [(n, axis, at) for n, at in _rows(steps[:, axis], steps[:, 1 - axis])]

    # A small face ends about half a spacing past its last points on each side. Its walls
    # are often too short to be seen as a row of steps.
    apart = spacing(p[:, :2])
    doubt = _on_two(p, planes, label, trees, reach)
    for i in range(len(planes)):
        mine = p[label == i, :2]
        for g in np.unique(group := connected(mine, reach)):
            part = mine[group == g]
            if len(part) < MIN_POINTS or np.prod(np.ptp(part, axis=0)) > SMALL_M2:
                continue
            low, high = np.percentile(part, 2, axis=0), np.percentile(part, 98, axis=0)
            sure = part[~doubt[label == i][group == g]]
            if len(sure) < MIN_POINTS // 2:
                continue
            first, last = np.percentile(sure, 2, axis=0), np.percentile(sure, 98, axis=0)
            for axis in (0, 1):
                for at, seen, beyond in (
                    (low[axis], first[axis], -1),
                    (high[axis], last[axis], 1),
                ):
                    end = part[np.abs(part[:, axis] - at) < 2 * apart]
                    clear = sure[np.abs(sure[:, axis] - seen) < apart]
                    if (
                        _step_at(end, i, p, planes, label, reach) > SMALL_STEP_M
                        or _step_at(clear, i, p, planes, label, reach) > CLEAR_STEP_M
                    ):
                        level.append((0, axis, float(seen + beyond * apart / 2)))

    # The sides of the building and the places where faces meet come first. A wall beside
    # one of them is that same line.
    taken: list[list[float]] = [[], []]
    borders = []
    for part in polygons(outline):
        for ring in (part.exterior, *part.interiors):
            borders.append(LineString(ring.coords))
            for (x1, y1), (x2, y2) in zip(ring.coords[:-1], ring.coords[1:], strict=True):
                if abs(x1 - x2) < 0.02:
                    taken[0].append(x1)
                elif abs(y1 - y2) < 0.02:
                    taken[1].append(y1)
    lines, slanted = [], []
    for x, y, dx, dy in meets:
        axis = 0 if abs(dx) < 1e-6 else 1 if abs(dy) < 1e-6 else None
        if axis is not None:
            at = x if axis == 0 else y
            if any(abs(at - t) < 0.02 for t in taken[axis]):
                continue
            taken[axis].append(at)
        else:
            offset = x * dy - y * dx
            if any(abs(dx * v - dy * u) < 0.01 and abs(offset - o) < 0.05 for u, v, o in slanted):
                continue
            slanted.append((dx, dy, offset))
        lines.append(LineString([(x - dx * far, y - dy * far), (x + dx * far, y + dy * far)]))
    for seen, axis, at in sorted(level, reverse=True):
        beside = SAME_LINE_M if seen else GUESSED_LINE_M
        if any(abs(at - t) < beside for t in taken[axis]):
            continue
        taken[axis].append(at)
        ends = [(at, -far), (at, far)] if axis == 0 else [(-far, at), (far, at)]
        lines.append(LineString(ends))

    inside = outline.buffer(1e-6)
    network = unary_union([*borders, *lines])
    return [q for q in polygonize(network) if inside.contains(q.representative_point())]


def _on_two(p, planes, label, trees, reach: float) -> np.ndarray:
    """Points beside a valley or ridge that lie on two faces, as good as can be told."""
    out = np.zeros(len(p), bool)
    for i, plane in enumerate(planes):
        close = (label != i) & (np.abs(plane.at(p[:, :2]) - p[:, 2]) < ON_FACE_M)
        k = np.flatnonzero(close)
        if len(k):
            gap = trees[i].query(p[k, :2], distance_upper_bound=reach)[0]
            out[k[np.isfinite(gap)]] = True
    return out


def _step_at(end: np.ndarray, i: int, p, planes, label, reach: float) -> float:
    """How far the neighbours of these last points of face i lie above or below it. Where
    a valley runs out it is next to nothing, and there is no wall."""
    others = np.flatnonzero((label >= 0) & (label != i))
    if len(end) < 3 or len(others) == 0:
        return 0.0
    gap, near = cKDTree(p[others, :2]).query(end, distance_upper_bound=reach)
    ok = np.isfinite(gap)
    if np.count_nonzero(ok) < 3:
        return 0.0
    beside = others[near[ok]]
    at = (end[ok] + p[beside, :2]) / 2
    there = np.array([planes[f].at(at[k : k + 1])[0] for k, f in enumerate(label[beside])])
    return float(np.median(np.abs(planes[i].at(at) - there)))


def _rows(at: np.ndarray, along: np.ndarray) -> list[tuple[int, float]]:
    """Positions where many points of a step stand in one row: there is a wall."""
    out = []
    at, along = at.copy(), along.copy()
    while len(at) >= 3:
        near = np.abs(at[:, None] - at) < 0.3
        count = near.sum(axis=1)
        k = int(count.argmax())
        mine = near[k]
        if count[k] < 3 or np.ptp(along[mine]) < 0.8:
            break
        out.append((int(count[k]), float(np.median(at[mine]))))
        rest = np.abs(at - out[-1][1]) > 0.5
        if rest.all():
            break
        at, along = at[rest], along[rest]
    return out


# --- giving each piece to a face ----------------------------------------------------------


def _share_out(p, planes, label, pieces, point_m2: float) -> np.ndarray:
    """The face of each piece: the one its points lie on, with little border and few steps."""
    tree = STRtree(pieces)
    who, piece = tree.query(shapely.points(p[:, :2]), predicate="within")
    cost = np.zeros((len(pieces), len(planes)))
    middles = np.array([q.representative_point().coords[0] for q in pieces])
    never = 1e4
    for f, plane in enumerate(planes):
        off = np.minimum(np.abs(plane.at(p[who, :2]) - p[who, 2]) / OFF_M, 1.0)
        np.add.at(cost[:, f], piece, off * point_m2)
        gap = cKDTree(p[label == f, :2]).query(middles)[0]
        cost[gap > FACE_NEAR_M, f] += never
    # A piece far from every face goes to the nearest.
    lost = cost.min(axis=1) >= never
    cost[lost] -= never

    left, right = tree.query(pieces, predicate="intersects")
    keep = left < right
    left, right = left[keep], right[keep]
    edges = [q.boundary for q in pieces]
    shared = [edges[i].intersection(edges[j]) for i, j in zip(left, right, strict=True)]
    length = np.array([s.length for s in shared])
    real = length > 1e-6
    left, right, length = left[real], right[real], length[real]
    at = np.array([shared[k].interpolate(0.5, normalized=True).coords[0] if shared[k].geom_type
                   == "LineString" else shared[k].centroid.coords[0] for k in np.flatnonzero(real)])  # fmt: skip
    height = np.column_stack([q.at(at) for q in planes]) if len(at) else np.zeros((0, len(planes)))

    def border(a, b):  # what each border costs between faces a and b
        rows = np.arange(len(length))
        step = np.minimum(np.abs(height[rows, a] - height[rows, b]), 1.0)
        return np.where(a == b, 0.0, length * (BORDER_COST + STEP_COST * step))

    area = np.array([q.area for q in pieces])
    support = np.zeros((len(pieces), len(planes)))
    for f, plane in enumerate(planes):
        on = np.abs(plane.at(p[who, :2]) - p[who, 2]) < ON_FACE_M
        np.add.at(support[:, f], piece[on], 1)

    owner = cost.argmin(axis=1)
    for _ in range(12):
        owner = _expand(owner, cost, left, right, border)
        again = False  # faces that came out too small are given up, the smallest first
        same = owner[left] == owner[right]
        links = coo_matrix(
            (np.ones(same.sum()), (left[same], right[same])), shape=(len(pieces),) * 2
        )
        part = connected_components(links, directed=False)[1]
        size = np.bincount(part, area)
        for g in np.argsort(size, kind="stable"):
            mine = np.flatnonzero(part == g)
            f = owner[mine[0]]
            few = support[mine, f].sum() < MIN_POINTS
            if (size[g] < MIN_FACE_M2 or few) and (cost[mine] < never).sum(axis=1).max() > 1:
                cost[mine, f] += never
                again = True
        if not again:
            break
    return owner


def _expand(owner, cost, left, right, border) -> np.ndarray:
    """Lets each face in turn take the pieces that make the whole cheaper, all at once,
    until none can (alpha expansion with minimum cuts)."""

    def total(o):
        return cost[np.arange(len(o)), o].sum() + border(o[left], o[right]).sum()

    now = total(owner)
    for _ in range(8):
        before = now
        for f in range(cost.shape[1]):
            new = _take(owner, f, cost, left, right, border)
            worth = total(new)
            if worth < now - 1e-6:
                owner, now = new, worth
        if now > before - 1e-6:
            break
    return owner


def _take(owner, f, cost, left, right, border) -> np.ndarray:
    n = len(owner)
    mine = np.full(len(left), f)
    keep = cost[np.arange(n), owner].copy()  # when a piece stays as it is
    take = cost[:, f].copy()  # when it goes to f
    # What a border costs when both stay, when only the right one goes, or only the left.
    # As single costs plus one link, which is never negative (Kolmogorov and Zabih, 2004).
    both = border(owner[left], owner[right])
    only_right = border(owner[left], mine)
    only_left = border(mine, owner[right])
    np.add.at(take, left, only_left - both)
    np.add.at(take, right, -only_left)
    link = np.maximum(only_right + only_left - both, 0.0)
    low = np.minimum(keep, take)
    keep, take = keep - low, take - low
    scale = 2e4
    source, sink = n, n + 1
    every = np.arange(n)
    rows = np.concatenate([np.full(n, source), every, left])
    cols = np.concatenate([every, np.full(n, sink), right])
    caps = np.concatenate([take, keep, link])
    caps = np.round(np.minimum(caps, 5e4) * scale).astype(np.int64).clip(0, 10**9).astype(np.int32)
    graph = coo_matrix((caps, (rows, cols)), shape=(n + 2, n + 2)).tocsr()
    graph.sum_duplicates()
    flow = maximum_flow(graph, source, sink).flow
    rest = (graph - flow).tocsr()
    rest.data = np.maximum(rest.data, 0)
    rest.eliminate_zeros()
    stays = np.zeros(n + 2, bool)
    stays[breadth_first_order(rest, source, return_predecessors=False)] = True
    return np.where(stays[:n], owner, f)
