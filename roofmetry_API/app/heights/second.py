"""Compares the roof faces with a second, independent survey (API-19).

Only reports how far the two are apart. The first survey's faces are never changed.
"""

import math

import numpy as np
from shapely import contains_xy
from shapely.geometry import Polygon

from app.heights.engine import ABOVE_GROUND_M, GROUND, NOISE, PLANTS, WATER, Face, Points

INSIDE_M = 0.4  # leave out the points at the border of a face
NEAR_M = 0.10
MIN_POINTS = 15
MIN_SHARE = 0.6  # of the points in a face must lie on one plane


def _plane(xyz: np.ndarray, rng: np.random.Generator) -> np.ndarray | None:
    """The plane most points lie on: z = a x + b y + c."""
    design = np.column_stack([xyz[:, :2], np.ones(len(xyz))])
    best = None
    for _ in range(80):
        pick = rng.choice(len(xyz), 3, replace=False)
        try:
            guess = np.linalg.solve(design[pick], xyz[pick, 2])
        except np.linalg.LinAlgError:
            continue
        near = np.abs(design @ guess - xyz[:, 2]) < NEAR_M
        if best is None or near.sum() > best.sum():
            best = near
    if best is None or best.mean() < MIN_SHARE:
        return None
    return np.linalg.lstsq(design[best], xyz[best, 2], rcond=None)[0]


def compare(
    faces: list[Face], ground: float, points: Points, other_ground: float
) -> list[dict | None]:
    """For every face its pitch in the other survey, and how much higher it lies there,
    measured from the ground of each survey. None where the other one does not show it."""
    use = points.last & (points.xyz[:, 2] > other_ground + ABOVE_GROUND_M)
    use &= ~np.isin(points.kind, (GROUND, WATER, *NOISE, *PLANTS))
    high = points.xyz[use]
    rng = np.random.default_rng(1)
    out: list[dict | None] = []
    for face in faces:
        shape = Polygon(face.corners).buffer(-INSIDE_M)
        mine = high[contains_xy(shape, high[:, 0], high[:, 1])] if not shape.is_empty else high[:0]
        if len(mine) < MIN_POINTS:
            out.append(None)
            continue
        middle = mine[:, :2].mean(axis=0)
        near = mine - [*middle, other_ground]
        plane = _plane(near[:: math.ceil(len(near) / 5000)], rng)
        if plane is None:
            out.append(None)
            continue
        p = face.plane
        here = p.a * middle[0] + p.b * middle[1] + p.c - ground
        out.append(
            {
                "pitch12": round(12 * math.hypot(plane[0], plane[1]), 2),
                "higher_m": round(float(plane[2] - here), 2),
            }
        )
    return out
