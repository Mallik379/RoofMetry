"""Wall areas for siding (API-21).

A wall stands under every outer border of the roof. Real walls stand a little further in,
under the overhang, so every number here is an estimate.
"""

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from pydantic import Field
from shapely.geometry import Polygon

from app.engine.contract import EdgeResult
from app.shape3d import STEPS, roof_parts
from app.takeoffs.common import FT, Line, Options, Roof, TakeoffIssue, TakeoffResult, warning

COMPASS = ("north", "east", "south", "west")
LETTERS = ("A", "B", "C", "D")
MOST_OPEN = 0.80
MOST_FALL_M = 2.0


class Opening(Options):
    side: Literal["north", "east", "south", "west", "A", "B", "C", "D"]
    width_m: float = Field(gt=0, le=50)
    height_m: float = Field(gt=0, le=20)
    count: int = Field(default=1, ge=1, le=500)


class SidingOptions(Options):
    # One height for all eaves. Without it the laser heights are used.
    eave_height_m: float | None = Field(default=None, gt=0, le=60)
    # Where north is on an uploaded picture: 0 is up, 90 is right.
    north_deg: float | None = Field(default=None, ge=0, lt=360)
    openings: list[Opening] = Field(default=[], max_length=200)


@dataclass(frozen=True)
class Wall:
    edge: str
    side: str
    x0: float  # metres from the left, for somebody who stands outside and looks at it
    x1: float
    bottom: float  # above the ground; not 0 for a wall that stands on a lower roof
    left: float  # the top at both ends
    right: float

    @property
    def area(self) -> float:
        return (self.x1 - self.x0) * ((self.left + self.right) / 2 - self.bottom)


def _outward(roof: Roof, edge: EdgeResult, section: str) -> tuple[float, float]:
    ux, uy = edge.b.x - edge.a.x, edge.b.y - edge.a.y
    size = math.hypot(ux, uy)
    nx, ny = -uy / size, ux / size
    middle = ((edge.a.x + edge.b.x) / 2, (edge.a.y + edge.b.y) / 2)
    step = min(1.0, size / 100)
    probe = Polygon(
        [
            (edge.a.x, edge.a.y),
            (edge.b.x, edge.b.y),
            (middle[0] + nx * step, middle[1] + ny * step),
        ]
    )
    # The thin triangle on this side of the border lies inside the section or outside it.
    inside = roof.shapes[section].intersection(probe).area > probe.area / 2
    return (-nx, -ny) if inside else (nx, ny)


def _bearing(direction: tuple[float, float]) -> float:
    """0 is up on the picture, 90 is right."""
    return math.degrees(math.atan2(direction[0], -direction[1])) % 360


def _part_heights(roof: Roof, parts: list[set[str]]) -> list[float | None]:
    """How high the lowest corner of each part lies above the ground, from laser heights."""
    out = []
    for part in parts:
        found = [
            (high - roof.corner_z[s.id, corner], roof.shapes[s.id].area / len(s.corners))
            for s in roof.outline.sections
            if s.id in part
            for corner in s.corners
            if (high := roof.above_ground(s.id, roof.at[corner])) is not None
        ]
        size = sum(w for _, w in found)
        out.append(sum(h * w for h, w in found) / size if size else None)
    return out


def siding_takeoff(roof: Roof, options: SidingOptions) -> TakeoffResult:
    issues: list[TakeoffIssue] = []
    if roof.corner_z is None:
        return _nothing(
            "The sections of this roof do not fit together in height, so the walls are not "
            "known. Check the pitches and low sides."
        )
    parts = roof_parts(roof.outline, roof.result)
    if options.eave_height_m is not None:
        base = [options.eave_height_m] * len(parts)
        source = f"one eave height of {options.eave_height_m:.4g} m ({options.eave_height_m / FT:.1f} ft)"
        if any(e.type in STEPS and len(e.sections) == 2 for e in roof.result.edges):
            issues.append(
                warning(
                    "one_height_for_all",
                    "This roof has parts at different heights, but one eave height was entered. "
                    "It is used for all of them.",
                )
            )
    else:
        base = _part_heights(roof, parts)
        source = "the laser heights"
        if any(h is None or h <= 0 for h in base):
            return _nothing("Enter the height of the eaves above the ground to get this.")
    fall = roof.heights.get("ground_fall_m")
    if fall is not None and fall > MOST_FALL_M:
        issues.append(
            warning(
                "ground_falls",
                f"The ground falls about {fall:.1f} m around the house, so the walls are not "
                "equally high. Check them on site.",
            )
        )

    lift = {s: h for part, h in zip(parts, base, strict=True) for s in part}

    def top(section: str, corner: str) -> float:
        return lift[section] + roof.corner_z[section, corner]

    # Every piece of wall: its border, the section above it, and what it stands on.
    pieces = []
    for e in roof.result.edges:
        if len(e.sections) == 1:
            pieces.append((e, e.sections[0], None))
        elif e.type in STEPS and options.eave_height_m is None:
            one, two = e.sections
            corners = e.key.split("|")
            rise = sum(top(one, c) - top(two, c) for c in corners)
            pieces.append((e, one, two) if rise > 0 else (e, two, one))
    if roof.grid is not None:
        zero, names = 0.0, COMPASS
    elif options.north_deg is not None:
        zero, names = options.north_deg, COMPASS
    else:
        longest = max((p for p in pieces if p[2] is None), key=lambda p: p[0].plan_length_m or 0)
        zero, names = _bearing(_outward(roof, longest[0], longest[1])) % 90, LETTERS
        zero = zero - 90 if zero > 45 else zero  # A is the side towards the top
        issues.append(
            TakeoffIssue(
                level="info",
                code="no_north",
                message="Which way is north on the picture? Until then the sides are called A "
                "(top), B, C and D, clockwise.",
            )
        )

    walls: list[Wall] = []
    starts: dict[str, float] = defaultdict(lambda: math.inf)
    for e, section, below in pieces:
        out = _outward(roof, e, section)
        side = names[round(((_bearing(out) - zero) % 360) / 90) % 4]
        # From outside, left is clockwise from the way the wall looks on a map with y down.
        right = (out[1], -out[0])
        ends = []
        for corner in e.key.split("|"):
            x, y = roof.at[corner]
            stands = top(below, corner) if below else 0.0
            ends.append(((x * right[0] + y * right[1]) * roof.m, top(section, corner), stands))
        ends.sort()
        (x0, z0, b0), (x1, z1, b1) = ends
        walls.append(Wall(e.key, side, x0, x1, (b0 + b1) / 2, z0, z1))
        starts[side] = min(starts[side], x0)

    gross: dict[str, float] = defaultdict(float)
    under = 0.0
    for wall, (_, section, below) in zip(walls, pieces, strict=True):
        gross[wall.side] += max(wall.area, 0.0)
        if below is None:
            under += (wall.x1 - wall.x0) * min(wall.left, wall.right, lift[section])
    open_: dict[str, float] = defaultdict(float)
    for o in options.openings:
        open_[o.side] += o.width_m * o.height_m * o.count
    for side, area in open_.items():
        if side not in gross:
            issues.append(
                _blocker(
                    "no_such_side",
                    f"There is no wall on side {side}. Choose another side for its openings.",
                )
            )
        elif area > MOST_OPEN * gross[side]:
            issues.append(
                _blocker(
                    "too_many_openings",
                    f"The openings on side {side} take "
                    f"{area / gross[side]:.0%} of the wall. Check their sizes.",
                )
            )

    def line(key, label, value, how) -> Line:
        value = round(value, 3)
        return Line(key=key, label=label, value=value, unit="m2", status="estimated", how=how)

    total, holes = sum(gross.values()), sum(open_.values())
    how = f"Walls under the edge of the roof, with {source}."
    lines = [line("net", "Siding", max(total - holes, 0), "All walls less the openings.")]
    lines.append(line("gross", "All walls", total, how))
    lines.append(line("below_eaves", "Below the eaves", under, "The even part of all walls."))
    lines.append(
        line("above_eaves", "Above the eaves", total - under, "Gable triangles and higher walls.")
    )
    lines.append(line("openings", "Openings", holes, "Windows and doors that were entered."))
    for side in [n for n in names if n in gross]:
        name = side.capitalize() if len(side) > 1 else f"Side {side}"
        net = max(gross[side] - open_[side], 0)
        lines.append(line(f"net_{side}", name, net, "The wall on this side less its openings."))
    drawing = {
        "sides": [
            {
                "side": side,
                "gross_m2": round(gross[side], 3),
                "openings_m2": round(open_[side], 3),
                "walls": [
                    {
                        "edge": w.edge,
                        "x0": round(w.x0 - starts[side], 3),
                        "x1": round(w.x1 - starts[side], 3),
                        "bottom": round(w.bottom, 3),
                        "left": round(w.left, 3),
                        "right": round(w.right, 3),
                    }
                    for w in sorted(walls, key=lambda w: w.x0)
                    if w.side == side
                ],
            }
            for side in names
            if side in gross
        ],
        "eave_height_m": round(min(base), 3),
        "height_from": "person" if options.eave_height_m is not None else "heights",
    }
    return TakeoffResult(lines=lines, drawing=drawing, issues=issues)


def _blocker(code: str, message: str) -> TakeoffIssue:
    return TakeoffIssue(level="blocker", code=code, message=message)


def _nothing(how: str) -> TakeoffResult:
    return TakeoffResult(
        lines=[
            Line(key=k, label=n, value=None, unit="m2", status="unavailable", how=how)
            for k, n in (("net", "Siding"), ("gross", "All walls"))
        ],
        issues=[TakeoffIssue(level="info", code="height_missing", message=how)],
    )
