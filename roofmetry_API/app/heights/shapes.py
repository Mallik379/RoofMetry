"""From points on flat faces to shapes that fill the building's outline (API-13).

The outline is cut along the lines where neighbouring faces meet (or where one ends above
the other), and every piece goes to the face that has most points in it. Neighbours
therefore share their border exactly.
"""

import heapq
import math
from itertools import combinations, pairwise

import cv2
import numpy as np
from scipy.spatial import cKDTree
from shapely import STRtree
from shapely import points as as_points
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import polygonize, unary_union

from app.heights.planes import Plane, connected, spacing

MIN_PIECE_M2 = 0.5  # smaller pieces go to a neighbour
MIN_FACE_M2 = 3.0
DOT_M2 = 0.01
JOIN_M = 0.2  # corners closer together than this are one
SAME_GRADIENT = 0.08  # faces that differ less never cross in a usable line
CROSS_WITHIN_M = 1.0  # the crossing line must run this close to where the points change
STEP_M = 0.30  # faces further apart in height than this do not meet
BEND_M = 0.4  # a border is one straight line when its points lie this close to it
SNAP_DEG = 12.0  # a step runs along a side of the building when it nearly does


def polygons(shape) -> list[Polygon]:
    if shape.is_empty:
        return []
    parts = shape.geoms if hasattr(shape, "geoms") else [shape]
    return [p for p in parts if isinstance(p, Polygon) and p.area > 1e-6]


def side_directions(shape) -> list[float]:
    """Directions of the outline's longer sides, 0 to 90 degrees."""
    out = []
    for part in polygons(shape):
        for a, b in pairwise(part.exterior.coords):
            if math.dist(a, b) > 2.0:
                out.append(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 90)
    return out


def cut_lines(xy: np.ndarray, label: np.ndarray, planes: list[Plane], outline) -> list[LineString]:
    """The lines where neighbouring faces meet, long enough to cross the whole outline."""
    west, south, east, north = outline.bounds
    longest = 2 * math.hypot(east - west, north - south) + 10
    sides = side_directions(outline)
    reach = max(1.5, 3 * spacing(xy))
    trees = [cKDTree(xy[label == i]) for i in range(len(planes))]
    lines = []
    for i, j in combinations(range(len(planes)), 2):
        distance, nearest = trees[i].query(trees[j].data, distance_upper_bound=reach)
        near = np.isfinite(distance)
        if np.count_nonzero(near) < 3:
            continue
        # Halfway between the last points of the one and the first of the other.
        between = (trees[j].data[near] + trees[i].data[nearest[near]]) / 2
        back = cKDTree(trees[j].data).query(trees[i].data, distance_upper_bound=reach)
        near_i = np.isfinite(back[0])
        between = np.vstack([between, (trees[i].data[near_i] + trees[j].data[back[1][near_i]]) / 2])
        close = np.concatenate([distance[near], back[0][near_i]])
        between = between[close <= np.percentile(close, 60)]
        line = _crossing(planes[i], planes[j], between)
        found = [line] if line else []
        if line is None:
            line = _step(between, sides)
            if line and _bend(between, line) <= BEND_M:
                found = [line]
            else:  # around a corner, or all around a dormer: every side of the smaller one
                found = _around(min(trees[i].data, trees[j].data, key=len))
        for (x, y), (dx, dy) in found:
            a = (x - dx * longest, y - dy * longest)
            b = (x + dx * longest, y + dy * longest)
            lines.append(LineString([a, b]))
    return lines


def _bend(between: np.ndarray, line) -> float:
    """How far the points usually lie beside the line."""
    (x, y), (dx, dy) = line
    return float(np.sqrt(np.mean(((between[:, 0] - x) * dy - (between[:, 1] - y) * dx) ** 2)))


def _around(xy: np.ndarray) -> list:
    """The sides of a face that has no straight border with its neighbour."""
    apart = spacing(xy)
    grow = max(0.8, 2 * apart)
    shape = _grown(xy, grow, grow - apart / 2)
    if shape is None:
        return []
    shape = _square_up(shape) or shape.minimum_rotated_rectangle
    out = []
    for a, b in pairwise(shape.exterior.coords):
        length = math.dist(a, b)
        if length > 1.0:
            out.append((a, ((b[0] - a[0]) / length, (b[1] - a[1]) / length)))
    return out


def _crossing(p: Plane, q: Plane, between: np.ndarray):
    """Where the two planes have the same height, if that is where the points change."""
    a, b, c = p.a - q.a, p.b - q.b, p.c - q.c
    size = math.hypot(a, b)
    if size < SAME_GRADIENT:
        return None
    off = (a * between[:, 0] + b * between[:, 1] + c) / size
    apart = np.median(np.abs(p.at(between) - q.at(between)))
    if np.median(np.abs(off)) > CROSS_WITHIN_M or apart > STEP_M:
        return None
    middle = between.mean(axis=0)
    away = (a * middle[0] + b * middle[1] + c) / size
    return (middle[0] - away * a / size, middle[1] - away * b / size), (-b / size, a / size)


def _step(between: np.ndarray, sides: list[float]):
    """A straight line through the change, along a side of the building if it nearly is."""
    if len(between) < 3:
        return None
    middle = np.median(between, axis=0)
    _, _, along = np.linalg.svd(between - between.mean(axis=0), full_matrices=False)
    angle = math.degrees(math.atan2(along[0][1], along[0][0]))
    turns = [((s - angle + 45) % 90) - 45 for s in sides]
    turn = min(turns, key=abs, default=90.0)
    if abs(turn) <= SNAP_DEG:
        angle += turn
    direction = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    return (float(middle[0]), float(middle[1])), direction


def fill(xy: np.ndarray, label: np.ndarray, planes: list[Plane], outline) -> dict[int, list]:
    """Shapes for each face, together filling the outline."""
    lines = cut_lines(xy, label, planes, outline)
    borders = [LineString(ring.coords) for part in polygons(outline)
               for ring in (part.exterior, *part.interiors)]  # fmt: skip
    network = unary_union([*borders, *lines])
    inside = outline.buffer(1e-6)
    pieces = [p for p in polygonize(network) if inside.contains(p.representative_point())]
    if not pieces:
        return {}

    votes = np.zeros((len(pieces), len(planes)), int)
    on_face = np.flatnonzero(label >= 0)
    tree = STRtree(pieces)
    which, piece = tree.query(as_points(xy[on_face]), predicate="within")
    np.add.at(votes, (piece, label[on_face][which]), 1)
    owner = np.where(votes.max(axis=1) >= 3, votes.argmax(axis=1), -1)
    owner[[p.area < MIN_PIECE_M2 for p in pieces]] = -1

    # Pieces nobody has points in (a tree, a gap) go to the neighbour they share most with.
    touching = [[] for _ in pieces]
    for i, j in zip(*tree.query(pieces, predicate="intersects"), strict=True):
        if i < j:
            shared = pieces[i].boundary.intersection(pieces[j].boundary).length
            if shared > 1e-6:
                touching[i].append((shared, j))
                touching[j].append((shared, i))
    # The longest shared border first; a piece that got a face passes it on.
    waiting = [
        (-shared, int(i), -int(owner[j])) for i in np.flatnonzero(owner < 0)
        for shared, j in touching[i] if owner[j] >= 0
    ]  # fmt: skip
    heapq.heapify(waiting)
    while waiting:
        _, i, face = heapq.heappop(waiting)
        if owner[i] >= 0:
            continue
        owner[i] = -face
        for shared, j in touching[i]:
            if owner[j] < 0:
                heapq.heappush(waiting, (-shared, j, face))

    shapes: dict[int, list] = {}
    for face in range(len(planes)):
        mine = [p for p, o in zip(pieces, owner, strict=True) if o == face]
        for part in polygons(unary_union(mine)) if mine else []:
            shapes.setdefault(face, []).extend(_without_holes(part, planes[face]))
    return _tidy(shapes, outline)


def _without_holes(shape: Polygon, plane: Plane) -> list[Polygon]:
    """A face around another one (a dormer) is cut downhill through it: a section is one
    ring of corners."""
    # A hole as small as a dot is only rounding, and a cut could miss it for ever.
    shape = Polygon(shape.exterior, [r for r in shape.interiors if Polygon(r).area > DOT_M2])
    if not shape.interiors:
        return [shape]
    hole = max((Polygon(r) for r in shape.interiors), key=lambda h: h.area)
    size = math.hypot(plane.a, plane.b)
    dx, dy = (plane.a / size, plane.b / size) if size > 0.02 else (0.0, 1.0)
    x, y = hole.centroid.x, hole.centroid.y
    far = 2 * math.hypot(shape.bounds[2] - shape.bounds[0], shape.bounds[3] - shape.bounds[1])
    cut = LineString([(x - dx * far, y - dy * far), (x + dx * far, y + dy * far)])
    network = unary_union([shape.boundary, cut])
    parts = [p for p in polygonize(network) if shape.contains(p.representative_point())]
    return [q for p in parts for q in _without_holes(p, plane)]


def _joined(points: list[tuple], outline) -> dict[tuple, tuple]:
    """For each corner the one it is joined with: a building corner close by, or the first
    of several that lie together. Building corners themselves never move."""
    fixed = [
        (round(x, 4), round(y, 4))
        for part in polygons(outline)
        for ring in (part.exterior, *part.interiors)
        for x, y in ring.coords[:-1]
    ]
    stay = set(fixed)
    kept, out = list(fixed), {}
    for p in points:
        near = min(kept, key=lambda q: math.dist(p, q), default=None)
        if p in stay or near is None or math.dist(p, near) > JOIN_M:
            out[p] = p
            kept.append(p)
        else:
            out[p] = near
    return out


def _tidy(shapes: dict[int, list[Polygon]], outline) -> dict[int, list[Polygon]]:
    """Join corners that lie together. Drop corners in the middle of a straight side, unless another face has a corner
    with other neighbours there: faces that touch must keep the same corners."""

    def key(p):
        return round(p[0], 4), round(p[1], 4)

    rings = {
        (face, n): list(dict.fromkeys(key(p) for p in shape.exterior.coords))
        for face, parts in shapes.items()
        for n, shape in enumerate(parts)
    }
    # A border point of one face in the middle of another's side becomes its corner too.
    everywhere = sorted({p for ring in rings.values() for p in ring})
    tree = STRtree([Point(p) for p in everywhere])
    for name, ring in rings.items():
        full = []
        for a, b in pairwise([*ring, ring[0]]):
            side = LineString([a, b])
            on = [everywhere[k] for k in tree.query(side, predicate="dwithin", distance=0.001)]
            on = sorted((p for p in on if p not in (a, b)), key=lambda p: math.dist(a, p))
            full += [a, *on]
        rings[name] = list(dict.fromkeys(full))
    # Every face has the same corners now, so moving one moves it for all its faces.
    joined = _joined(everywhere, outline)
    moved = {
        name: [p for p, before in pairwise([*r, r[0]]) if p != before]
        for name, ring in rings.items()
        if (r := [joined[p] for p in ring])
    }
    if all(len(set(r)) == len(r) and (len(r) < 3 or Polygon(r).is_valid) for r in moved.values()):
        rings = {name: r for name, r in moved.items() if len(r) >= 3}
    neighbours: dict[tuple, set] = {}
    for ring in rings.values():
        for a, b, c in zip([ring[-1], *ring[:-1]], ring, [*ring[1:], ring[0]], strict=True):
            neighbours.setdefault(b, set()).add(frozenset((a, c)))
    out: dict[int, list[Polygon]] = {}
    for (face, _), ring in rings.items():
        kept = []
        for a, b, c in zip([ring[-1], *ring[:-1]], ring, [*ring[1:], ring[0]], strict=True):
            straight = LineString([a, c]).distance(Point(b)) < 0.01
            if not (straight and len(neighbours[b]) == 1):
                kept.append(b)
        if len(kept) >= 3 and Polygon(kept).area > 1e-3:
            out.setdefault(face, []).append(Polygon(kept))
    return out


# --- without a map outline ----------------------------------------------------------------


def trace(xy: np.ndarray, at: tuple[float, float]) -> Polygon | None:
    """The outline of the building at or near a place, from its roof points."""
    if len(xy) < 12:
        return None
    apart = spacing(xy)
    reach = max(0.8, 2 * apart)
    group = connected(xy, reach)
    big = [g for g, n in enumerate(np.bincount(group)) if n >= 12]
    if not big:
        return None
    place = Point(at)
    distance = {g: MultiPoint(xy[group == g]).distance(place) for g in big}
    mine = min(big, key=distance.get)
    if distance[mine] > 5.0:
        return None
    # Grow the points together, then shrink back to half a spacing past the last ones.
    shape = _grown(xy[group == mine], reach, reach - apart / 2)
    if shape is None:
        return None
    return _square_up(shape) or shape.simplify(0.4)


def _grown(xy: np.ndarray, grow: float, shrink: float) -> Polygon | None:
    """The points grown by `grow` and shrunk by `shrink` metres, as one shape. Done on a
    raster of 10 cm: exact circles around thousands of points take minutes."""
    cell = max(0.1, float(np.ptp(xy, axis=0).max()) / 4000)
    corner = xy.min(axis=0) - grow - 2 * cell
    size = np.ceil((xy.max(axis=0) + grow + 2 * cell - corner) / cell).astype(int)
    empty = np.ones((size[1], size[0]), np.uint8)
    at = ((xy - corner) / cell).astype(int)
    empty[at[:, 1], at[:, 0]] = 0
    grown = cv2.distanceTransform(empty, cv2.DIST_L2, 5) * cell <= grow
    kept = cv2.distanceTransform(grown.astype(np.uint8), cv2.DIST_L2, 5) * cell > shrink
    found, _ = cv2.findContours(kept.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    rings = [Polygon((c[:, 0] + 0.5) * cell + corner).buffer(0) for c in found if len(c) >= 4]
    parts = [p for ring in rings for p in polygons(ring)]
    return max(parts, key=lambda p: p.area) if parts else None


def _square_up(shape: Polygon) -> Polygon | None:
    """The same outline with right angles, or None when that does not describe it."""
    rough = shape.simplify(0.5)
    sides = [(a, b) for a, b in pairwise(rough.exterior.coords)]
    lengths = np.array([math.dist(a, b) for a, b in sides])
    angles = np.array([math.atan2(b[1] - a[1], b[0] - a[0]) for a, b in sides])
    turn = np.angle(np.sum(lengths * np.exp(4j * angles))) / 4
    cos, sin = math.cos(turn), math.sin(turn)
    ring = np.array(rough.exterior.coords)[:-1] @ np.array([[cos, -sin], [sin, cos]])
    runs: list[list] = []  # [is level, sum of length * position, sum of length]
    for a, b in pairwise([*ring, ring[0]]):
        length = math.dist(a, b)
        level = abs(b[0] - a[0]) >= abs(b[1] - a[1])
        position = (a[1] + b[1]) / 2 if level else (a[0] + b[0]) / 2
        if runs and runs[-1][0] == level:
            runs[-1][1] += length * position
            runs[-1][2] += length
        else:
            runs.append([level, length * position, length])
    if len(runs) > 2 and runs[0][0] == runs[-1][0]:
        last = runs.pop()
        runs[0][1] += last[1]
        runs[0][2] += last[2]
    if len(runs) < 4 or len(runs) % 2:
        return None
    corners = []
    for (level, total, length), (_, next_total, next_length) in pairwise([*runs, runs[0]]):
        here, there = total / length, next_total / next_length
        corners.append((there, here) if level else (here, there))
    squared = Polygon(np.array(corners) @ np.array([[cos, sin], [-sin, cos]]))
    if not squared.is_valid or squared.area == 0:
        return None
    different = squared.symmetric_difference(shape).area / shape.area
    return squared if different < 0.15 else None
