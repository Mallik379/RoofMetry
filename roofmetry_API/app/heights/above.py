"""What stands on a roof: walls along its border and objects such as air conditioners
(API-22). Only proposals: a person confirms, removes or draws them on the photo.

Written new, with starting values of its own, tried on made-up points only.
"""

import math

import numpy as np
from scipy import ndimage
from shapely import contains_xy, distance
from shapely import points as as_points
from shapely.geometry import MultiPoint, Polygon
from shapely.ops import unary_union

from app.heights.engine import GROUND, NOISE, PLANTS, WATER, Face, Points

WALL_M = (0.2, 2.5)
OBJECT_M = (0.35, 8.0)
RIM_M = 0.6  # this near the border it is a wall, not an object
CELL_M = 0.5
FEWEST_POINTS = 5
SMALLEST_M2 = 0.3
LARGEST_BOX_M2 = 40.0
MOST_OBJECTS, MOST_RIM = 300, 6000


def above_roof(points: Points, faces: list[Face], off: tuple[float, float]) -> dict:
    """`rim` are places along the border with the height of the wall there, `objects` are
    boxes with their height above the roof. Metres on the grid, like the faces."""
    use = points.last & ~np.isin(points.kind, (GROUND, WATER, *NOISE, *PLANTS))
    xyz = points.xyz[use] - np.array([*off, 0.0])
    roof = unary_union([Polygon(f.corners).buffer(0.02) for f in faces])
    faces = _without_boxes(faces, roof)
    shapes = [Polygon(f.corners) for f in faces]
    near = contains_xy(roof.buffer(0.3), xyz[:, 0], xyz[:, 1])
    xyz = xyz[near]
    if not len(xyz):
        return {"rim": [], "objects": []}
    spots = as_points(xyz[:, :2])
    apart = np.array([distance(s, spots) for s in shapes])
    nearest = apart.argmin(axis=0)
    planes = np.array([(f.plane.a, f.plane.b, f.plane.c) for f in faces])[nearest]
    over = xyz[:, 2] - (planes[:, 0] * xyz[:, 0] + planes[:, 1] * xyz[:, 1] + planes[:, 2])
    to_border = distance(roof.boundary, spots)

    wall = (to_border < RIM_M) & (over >= WALL_M[0]) & (over <= WALL_M[1])
    cells: dict[tuple[int, int], list] = {}
    for x, y, h in zip(xyz[wall, 0], xyz[wall, 1], over[wall], strict=True):
        cells.setdefault((math.floor(x / CELL_M), math.floor(y / CELL_M)), []).append((x, y, h))
    rim = [np.median(c, axis=0) for c in cells.values()]
    rim = [[round(float(v), 2) for v in r] for r in rim][:MOST_RIM]

    thing = (to_border >= RIM_M) & (over >= OBJECT_M[0]) & (over <= OBJECT_M[1])
    return {"rim": rim, "objects": _objects(xyz[thing, :2], over[thing])}


def _without_boxes(faces: list[Face], roof) -> list[Face]:
    """The top of a large machine is flat and looks like a roof face of its own. A small flat
    face in the middle of the roof that lies higher than all round it is an object."""
    out = []
    for face in faces:
        shape = Polygon(face.corners)
        middle = shape.representative_point()
        small = shape.area < LARGEST_BOX_M2 and face.pitch12 < 2
        if small and roof.boundary.distance(shape) >= RIM_M:
            others = [f for f in faces if f is not face]
            under = min(others, key=lambda f: Polygon(f.corners).distance(shape), default=None)
            if under is not None and _height(face, middle) - _height(under, middle) >= OBJECT_M[0]:
                continue
        out.append(face)
    return out


def _height(face: Face, spot) -> float:
    return face.plane.a * spot.x + face.plane.b * spot.y + face.plane.c


def _objects(xy: np.ndarray, over: np.ndarray) -> list[dict]:
    if len(xy) < FEWEST_POINTS:
        return []
    start = xy.min(axis=0)
    cell = np.floor((xy - start) / CELL_M).astype(int)
    grid = np.zeros(cell.max(axis=0) + 1, dtype=bool)
    grid[cell[:, 0], cell[:, 1]] = True
    label, _ = ndimage.label(grid, structure=np.ones((3, 3)))
    mine = label[cell[:, 0], cell[:, 1]]
    out = []
    for i in np.unique(mine):
        group = mine == i
        if np.count_nonzero(group) < FEWEST_POINTS:
            continue
        box = MultiPoint(xy[group]).minimum_rotated_rectangle
        if box.geom_type != "Polygon" or box.area < SMALLEST_M2:
            continue
        out.append(
            {
                "corners": [[round(x, 2), round(y, 2)] for x, y in box.exterior.coords[:-1]],
                "height_m": round(float(np.percentile(over[group], 90)), 2),
                "area": box.area,
            }
        )
    out.sort(key=lambda o: -o.pop("area"))
    return out[:MOST_OBJECTS]
