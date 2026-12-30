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
    def names(self) -> dict[str, str]:
        return {s.id: s.label or s.id for s in self.outline.sections}


def whole(amount: float) -> int:
    """Rounded up; a hair above a whole number is a rounding error, not another piece."""
    return math.ceil(amount - 1e-6)


def warning(code: str, message: str) -> TakeoffIssue:
    return TakeoffIssue(level="warning", code=code, message=message)
