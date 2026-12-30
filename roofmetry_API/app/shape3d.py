"""How high every corner of a roof lies, worked out from its borders and pitches.

Each section is a flat face that rises with its pitch. Sections that share a border meet
there, unless a person or the laser heights say there is a step. Only the shape is known,
not the height above the ground: the lowest corner of every separate roof is 0.
"""

import math

import numpy as np
from shapely.geometry import Polygon

from app.engine import Outline, Result
from app.engine.edges import downhill

STEPS = ("wall_flashing", "step_flashing")
MOST_GAP_M = 0.6  # faces that miss each other by more do not form a roof one could draw


def roof_parts(outline: Outline, result: Result) -> list[set[str]]:
    """Sections that meet at one height. Another part begins at a step or a gap."""
    near = {s.id: set() for s in outline.sections}
    for edge in result.edges:
        if len(edge.sections) == 2 and edge.type not in STEPS:
            one, two = edge.sections
            near[one].add(two)
            near[two].add(one)
    out, left = [], list(near)
    while left:
        group, open_ = set(), [left[0]]
        while open_:
            here = open_.pop()
            if here not in group:
                group.add(here)
                open_ += near[here]
        left = [i for i in left if i not in group]
        out.append(group)
    return out


def corner_heights(outline: Outline, result: Result) -> dict[tuple[str, str], float] | None:
    """Metres for every (section, corner). None when a pitch or a direction is missing, or
    when the faces do not fit together."""
    scale = result.scale.m_per_px
    if scale is None or not outline.sections:
        return None
    at = {k: np.array([p.x, p.y], dtype=float) * scale for k, p in outline.corners.items()}
    order = {s.id: i for i, s in enumerate(outline.sections)}
    slope: dict[str, np.ndarray] = {}
    for s in outline.sections:
        if s.pitch12 is None:
            return None
        if s.pitch12 == 0:
            slope[s.id] = np.zeros(2)
            continue
        polygon = Polygon([(outline.corners[c].x, outline.corners[c].y) for c in s.corners])
        down = downhill(outline, s, polygon)
        if down is None:
            return None
        slope[s.id] = -np.asarray(down, dtype=float) * s.pitch12 / 12

    # One unknown per section: its height at the origin. Two sections agree at both ends of
    # a border they share.
    rows, values = [], []
    near = {s.id: {s.id} for s in outline.sections}
    for edge in result.edges:
        if len(edge.sections) != 2 or edge.type in STEPS:
            continue
        one, two = edge.sections
        near[one].add(two)
        near[two].add(one)
        for corner in edge.key.split("|"):
            row = np.zeros(len(order))
            row[order[one]], row[order[two]] = 1, -1
            rows.append(row)
            values.append(float((slope[two] - slope[one]) @ at[corner]))
    base = np.zeros(len(order))
    if rows:
        matrix, wanted = np.array(rows), np.array(values)
        base = np.linalg.lstsq(matrix, wanted, rcond=None)[0]
        if np.abs(matrix @ base - wanted).max() > MOST_GAP_M:
            return None
    raw = {
        (s.id, c): float(base[order[s.id]] + slope[s.id] @ at[c])
        for s in outline.sections
        for c in s.corners
    }

    # Close the small gaps, then let every separate roof begin at 0.
    out = {}
    for section, corner in raw:
        there = [raw[t, corner] for t in near[section] if (t, corner) in raw]
        out[section, corner] = sum(there) / len(there)
    for group in roof_parts(outline, result):
        lowest = min(z for (s, _), z in out.items() if s in group)
        out |= {k: z - lowest for k, z in out.items() if k[0] in group}
    return out if all(math.isfinite(z) for z in out.values()) else None
