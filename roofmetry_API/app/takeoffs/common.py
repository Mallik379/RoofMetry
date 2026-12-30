"""What every product shares: the roof it is worked out from and the shape of a result.

Values are in metres, square metres or whole pieces; the UI and the PDF turn them into the
units of the project. A value that is not known is `unavailable` and says what is missing.
It is never zero.
"""

import math
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from shapely.geometry import Polygon

from app.engine import Outline, Result
from app.grid import Grid
from app.shape3d import corner_heights

FT = 0.3048
SQFT = FT**2

Status = Literal["calculated", "proposed", "estimated", "unavailable"]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Line(BaseModel):
    key: str
    label: str
    value: float | None
    unit: Literal["m", "m2", "count", "pct"]
    status: Status
    how: str


class TakeoffIssue(BaseModel):
    level: Literal["blocker", "warning", "info"]
    code: str
    message: str


class TakeoffResult(BaseModel):
    lines: list[Line] = []
    drawing: dict[str, Any] = {}
    issues: list[TakeoffIssue] = []


@dataclass(frozen=True)
class Roof:
    """One confirmed roof. Positions are pixels of the picture; `m` is metres per pixel."""

    outline: Outline
    result: Result
    heights: dict[str, Any] = field(default_factory=dict)  # as in locations.heights
    grid: Grid | None = None  # only for a project from an address, where north is up
    shift_px: tuple[float, float] = (0.0, 0.0)

    @property
    def m(self) -> float:
        return self.result.scale.m_per_px or 0.0

    @cached_property
    def at(self) -> dict[str, tuple[float, float]]:
        return {k: (p.x, p.y) for k, p in self.outline.corners.items()}

    @cached_property
    def shapes(self) -> dict[str, Polygon]:
        return {s.id: Polygon([self.at[c] for c in s.corners]) for s in self.outline.sections}

    @cached_property
    def corner_z(self) -> dict[tuple[str, str], float] | None:
        return corner_heights(self.outline, self.result)

    @cached_property
    def _planes(self) -> dict[str, tuple[float, float, float]]:
        """The laser face each section mostly lies on, with its height above the ground."""
        faces, ground = self.heights.get("faces") or [], self.heights.get("ground_m")
        if not faces or ground is None or self.grid is None:
            return {}
        shapes = [Polygon(f["corners"]) for f in faces]
        out = {}
        for section, shape in self.shapes.items():
            mine = Polygon([self.metres(p) for p in shape.exterior.coords])
            if not mine.is_valid or not mine.area:
                continue
            shared = [mine.intersection(x).area if x.is_valid else 0.0 for x in shapes]
            best = max(range(len(shared)), key=shared.__getitem__)
            if shared[best] >= 0.5 * mine.area:
                a, b, c = faces[best]["plane"]
                out[section] = (a, b, c - ground)
        return out

    def metres(self, spot: tuple[float, float]) -> tuple[float, float]:
        """East and north on the grid of the heights."""
        dx, dy = self.shift_px
        east, north = self.grid.pixel_to_metres(spot[0] - dx, spot[1] - dy)
        return float(east), float(north)

    def above_ground(self, section: str, spot: tuple[float, float]) -> float | None:
        """How high a section lies above the ground there, from the laser heights."""
        if section not in self._planes:
            return None
        a, b, c = self._planes[section]
        east, north = self.metres(spot)
        return a * east + b * north + c

    @cached_property
    def names(self) -> dict[str, str]:
        return {s.id: s.label or s.id for s in self.outline.sections}


def whole(amount: float) -> int:
    """Rounded up; a hair above a whole number is a rounding error, not another piece."""
    return math.ceil(amount - 1e-6)


def warning(code: str, message: str) -> TakeoffIssue:
    return TakeoffIssue(level="warning", code=code, message=message)
