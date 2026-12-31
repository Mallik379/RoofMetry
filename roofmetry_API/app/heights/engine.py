"""Roof faces from laser heights (API-13).

    roof_from_heights(points, building, place) -> Roof with faces, or with a reason

Plain functions: no web, files or database, and the same input always gives the same
answer. Positions are metres east and north on the project's grid (app/grid.py). The
result is a suggestion for a person to check on the photo, never a measurement.
"""

import logging
import math
from dataclasses import dataclass, field

import numpy as np
from scipy.spatial import cKDTree
from shapely import contains_xy
from shapely.affinity import translate
from shapely.geometry import MultiPoint, MultiPolygon, Polygon

from app.heights.planes import Plane, find_planes, local_slopes
from app.heights.regular import regular_faces
from app.heights.shapes import MIN_FACE_M2, fill, polygons, trace

log = logging.getLogger(__name__)

# --- limits. Starting values, tried on few real roofs. ------------------------------------
GROUND, NOISE, WATER = 2, (7, 18), 9
PLANTS = (3, 4, 5)
ABOVE_GROUND_M = 2.0  # a roof is at least this high
GROUND_WITHIN_M = 15.0
MIN_PER_M2 = 2.0  # fewer points than this cannot show a pitch
MIN_SEEN = 0.60  # share of the outline that must lie on a face that was found
MAX_OFF_M = 2.0  # how far the map outline may be beside the laser points
MAX_PITCH12 = 24.0
BUILDING = 6
POOR_FIT = 0.80  # below this the map outline is not the roof: 1 is a perfect fit
BESIDE_M = 9.0  # further out than this the photo (12 m past the map outline) may end
AS_LARGE = (0.6, 1.5)  # outside this the points show another building, or a whole row
FLAT_PITCH12 = 0.25  # flatter than this has no downhill direction
MOST_POINTS = 250_000
NEAR_FACE_M = 0.20
WELL_FITTED = 0.90  # share of the points that must lie on the lined-up faces

NO_GROUND = "no_ground"
NO_ROOF = "no_roof_points"
TOO_THIN = "too_thin"
NO_FACES = "no_clear_faces"


@dataclass(frozen=True)
class Points:
    """Laser points near the building: metres east, north and up."""

    xyz: np.ndarray
    kind: np.ndarray  # the survey's own class: 2 ground, 6 building, ...
    last: np.ndarray  # the last echo of its pulse (earlier ones are often leaves)


@dataclass(frozen=True)
class Face:
    corners: list[tuple[float, float]]  # metres east and north
    pitch12: float
    downhill_deg: float | None  # 0 is north, 90 is east; None when flat
    points: int  # laser points behind it
    plane: Plane
    exact: bool = False  # borders follow from geometry: nothing is left to straighten

    def as_json(self) -> dict:
        return {
            "corners": [[round(x, 3), round(y, 3)] for x, y in self.corners],
            "pitch12": self.pitch12,
            "downhill_deg": self.downhill_deg,
            "points": self.points,
            "plane": [round(v, 6) for v in (self.plane.a, self.plane.b, self.plane.c)],
        } | ({"exact": True} if self.exact else {})


@dataclass(frozen=True)
class Roof:
    faces: list[Face] = field(default_factory=list)
    reason: str | None = None  # why there are no faces
    traced: bool = False  # the outline came from the points, not from the map
    outline: Polygon | None = None  # the traced outline, when a map outline did not fit
    off_m: tuple[float, float] = (0.0, 0.0)  # how far the points were beside the map outline


def ground_height(points: Points, building, place: tuple[float, float]) -> float | None:
    """Height of the ground around the building, in the units of the points."""
    ground = points.xyz[points.kind == GROUND]
    if building is not None and len(ground):
        near = contains_xy(building.buffer(GROUND_WITHIN_M), ground[:, 0], ground[:, 1])
    else:
        near = np.hypot(ground[:, 0] - place[0], ground[:, 1] - place[1]) < 2 * GROUND_WITHIN_M
    return float(np.median(ground[near, 2])) if np.count_nonzero(near) >= 5 else None


def ground_fall(points: Points, faces: list[Face]) -> float:
    """How much lower the ground is on one side of the house than on another."""
    around = MultiPoint([c for f in faces for c in f.corners]).convex_hull.buffer(5.0)
    ground = points.xyz[points.kind == GROUND]
    near = ground[contains_xy(around, ground[:, 0], ground[:, 1]), 2]
    if len(near) < 5:
        return 0.0
    low, high = np.percentile(near, (5, 95))
    return float(high - low)


def roof_from_heights(
    points: Points,
    building: Polygon | MultiPolygon | None,
    place: tuple[float, float] = (0.0, 0.0),
) -> Roof:
    ground = ground_height(points, building, place)
    if ground is None:
        return Roof(reason=NO_GROUND)
    better = _better_outline(points, building, ground)
    if better is not None:
        building = better
    use = points.last & (points.xyz[:, 2] > ground + ABOVE_GROUND_M)
    use &= ~np.isin(points.kind, (GROUND, WATER, *NOISE, *PLANTS))
    if building is not None:
        around = building.buffer(MAX_OFF_M + 2)
        use &= contains_xy(around, points.xyz[:, 0], points.xyz[:, 1])
    high = points.xyz[use]
    if len(high) < 12:
        return Roof(reason=NO_ROOF)
    high = high[:: math.ceil(len(high) / MOST_POINTS)]
    middle = np.array([*high[:, :2].mean(axis=0), ground])  # small numbers are exact numbers
    _, rough = local_slopes(high - middle)
    flat = rough < 0.10

    off = (0.0, 0.0)
    traced = building is None
    if traced:
        building = trace(high[flat, :2], place)
        if building is None:
            return Roof(reason=NO_ROOF)
    elif better is None:
        off = _beside(high[flat, :2], building)
    # From here on the points lie on the map outline, as the photo's shift expects.
    moved = high - np.array([off[0], off[1], 0.0])
    inside = contains_xy(building.buffer(0.3), moved[:, 0], moved[:, 1])
    roof = moved[inside]
    if len(roof) < 12:
        return Roof(reason=NO_ROOF, off_m=off)
    if len(roof) / building.area < MIN_PER_M2:
        # Few points because they are few everywhere, or because nothing stands here?
        every = contains_xy(building, points.xyz[:, 0] - off[0], points.xyz[:, 1] - off[1])
        thin = np.count_nonzero(every & points.last) / building.area < MIN_PER_M2
        return Roof(reason=TOO_THIN if thin else NO_ROOF, off_m=off)

    planes, label = find_planes(roof - middle)
    keep = [i for i, p in enumerate(planes) if 12 * math.hypot(p.a, p.b) <= MAX_PITCH12]
    label = np.where(np.isin(label, keep), label, -1)
    if not keep or _seen(roof[:, :2], label, building) < MIN_SEEN:
        return Roof(reason=NO_FACES, traced=traced, off_m=off)

    x0, y0, z0 = middle
    planes = [Plane(p.a, p.b, float(p.c + z0 - p.a * x0 - p.b * y0)) for p in planes]
    from_points = traced or better is not None
    exact = _exact(roof, planes, label, building, from_points, ground)
    if exact is not None:
        faces, outline = exact
        return Roof(faces, traced=from_points, outline=outline if from_points else None, off_m=off)
    shapes = fill(roof[:, :2], label, planes, building)
    faces = []
    for i, parts in shapes.items():
        plane = planes[i]
        mine = roof[label == i]
        for shape in parts:
            behind = np.count_nonzero(contains_xy(shape.buffer(0.05), mine[:, 0], mine[:, 1]))
            if behind < 3:
                continue
            pitch = 12 * math.hypot(plane.a, plane.b)
            downhill = math.degrees(math.atan2(-plane.a, -plane.b)) % 360
            faces.append(
                Face(
                    corners=[(float(x), float(y)) for x, y in shape.exterior.coords[:-1]],
                    pitch12=round(pitch, 2),
                    downhill_deg=round(downhill, 1) if pitch >= FLAT_PITCH12 else None,
                    points=int(behind),
                    plane=plane,
                )
            )
    if not faces:
        return Roof(reason=NO_FACES, traced=traced, off_m=off)
    faces.sort(key=lambda f: -f.points)
    return Roof(faces=faces, traced=from_points, outline=better, off_m=off)


def _exact(roof, planes, label, building, traced, ground) -> tuple[list[Face], Polygon] | None:
    """The faces of a house built at right angles. None for any other roof, and when these
    faces leave too many points beside them: then the usual way is taken."""
    try:
        found = regular_faces(roof, planes, label, building, traced, ground)
    except Exception:  # odd geometry: the usual way is still there
        log.exception("the roof could not be lined up")
        return None
    if found is None:
        return None
    shaped, outline = found
    faces, on = [], 0
    for shape, plane in ((s.shape, s.plane) for s in shaped):
        mine = roof[contains_xy(shape, roof[:, 0], roof[:, 1])]
        near = int(np.count_nonzero(np.abs(plane.at(mine[:, :2]) - mine[:, 2]) < NEAR_FACE_M))
        on += near
        pitch = 12 * math.hypot(plane.a, plane.b)
        downhill = math.degrees(math.atan2(-plane.a, -plane.b)) % 360
        faces.append(
            Face(
                corners=[(float(x), float(y)) for x, y in shape.exterior.coords[:-1]],
                pitch12=round(pitch, 2),
                downhill_deg=round(downhill, 1) if pitch >= FLAT_PITCH12 else None,
                points=near,
                plane=plane,
                exact=True,
            )
        )
    known = np.count_nonzero((label >= 0) & contains_xy(outline, roof[:, 0], roof[:, 1]))
    if not faces or on < WELL_FITTED * known:
        return None
    faces.sort(key=lambda f: -f.points)
    return faces, outline


def _better_outline(points: Points, building, ground: float) -> Polygon | None:
    """The outline of the points the survey calls a building, when the map outline clearly
    does not fit them: maps drawn by a computer are sometimes wrong under trees. None keeps
    the map outline, also whenever the points leave a doubt."""
    if not isinstance(building, Polygon):
        return None  # several parts: the points of one part would never fit them all
    xyz = points.xyz
    use = points.last & (points.kind == BUILDING) & (xyz[:, 2] > ground + ABOVE_GROUND_M)
    use &= contains_xy(building.buffer(GROUND_WITHIN_M), xyz[:, 0], xyz[:, 1])
    if np.count_nonzero(use) < MIN_PER_M2 * building.area * AS_LARGE[0]:
        return None
    mine = xyz[use]
    mine = mine[:: math.ceil(len(mine) / MOST_POINTS)]
    _, rough = local_slopes(mine - np.array([*mine[:, :2].mean(axis=0), ground]))
    flat = mine[rough < 0.10, :2]
    traced = trace(flat, (building.centroid.x, building.centroid.y))
    if traced is None or not traced.is_valid:
        return None
    if not AS_LARGE[0] <= traced.area / building.area <= AS_LARGE[1]:
        return None
    if not building.buffer(BESIDE_M).contains(traced):
        return None
    moved = translate(building, *_beside(flat, building))
    fit = traced.intersection(moved).area / traced.union(moved).area
    return traced if fit < POOR_FIT else None


def _seen(xy: np.ndarray, label: np.ndarray, building) -> float:
    """Share of the outline that lies within 0.75 m of a point on a face."""
    west, south, east, north = building.bounds
    step = max(0.5, math.sqrt(building.area) / 60)
    gx, gy = np.meshgrid(np.arange(west, east, step), np.arange(south, north, step))
    grid = np.column_stack([gx.ravel(), gy.ravel()])
    grid = grid[contains_xy(building.buffer(-0.5), grid[:, 0], grid[:, 1])]
    if len(grid) == 0 or not (label >= 0).any():
        return 0.0
    return float(np.mean(cKDTree(xy[label >= 0]).query(grid)[0] < 0.75))


def _beside(xy: np.ndarray, building) -> tuple[float, float]:
    """How far the points lie beside the map outline: the move that puts most of them
    inside it and fewest just outside. A tie goes to the middle, and nothing is gained by
    moving when the points do not say so."""
    step = 0.25
    count = round(MAX_OFF_M / step)
    moves = np.arange(-count, count + 1) * step
    core, band = building, building.buffer(1.0)
    if len(xy) < 12:
        return 0.0, 0.0
    some = xy[:: max(1, len(xy) // 5000)]
    score = np.empty((len(moves), len(moves)))
    for i, dx in enumerate(moves):
        for j, dy in enumerate(moves):
            x, y = some[:, 0] - dx, some[:, 1] - dy
            within = np.count_nonzero(contains_xy(core, x, y))
            near = np.count_nonzero(contains_xy(band, x, y))
            score[i, j] = 2 * within - near  # inside, less those just outside
    score /= len(some)
    here = score[count, count]
    if score.max() - here < 0.02:
        return 0.0, 0.0
    best = np.argwhere(score >= score.max() - 0.005)
    dx, dy = moves[best].mean(axis=0)
    return float(round(dx, 2)), float(round(dy, 2))


def outline_of(rings: list[np.ndarray]) -> Polygon | MultiPolygon | None:
    """A building outline from its rings (metres)."""
    parts = [q for r in rings for q in polygons(Polygon(r).buffer(0))]
    parts = [p for p in parts if p.area >= MIN_FACE_M2]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)
