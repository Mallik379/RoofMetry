"""The shapes the UI and the backend share ("Shared contract" in 02-backend-api.md).

Lengths are metres, areas square metres, pitch is rise per 12. Corner positions are
pixels of the working image, x to the right and y down.
"""

import math
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainValidator, WithJsonSchema, model_validator

EdgeType = Literal[
    "ridge",
    "hip",
    "valley",
    "eave",
    "rake",
    "high_edge",
    "flat_edge",
    "pitch_break",
    "wall_flashing",
    "step_flashing",
]


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Outline (sent by the UI) -----------------------------------------------------


# A position is a real number: whole numbers stay whole, text, true/false, NaN and
# infinity are refused. Corners are stored exactly as sent.
def _position(value: object) -> int | float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("Position must be a number")  # noqa: TRY004 - Pydantic needs ValueError
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Position must be a finite number")
    return value


# Declared as int | float so a whole number is written back as a whole number.
Coordinate = Annotated[int | float, PlainValidator(_position), WithJsonSchema({"type": "number"})]


class Point(_Shape):
    x: Coordinate
    y: Coordinate


class Reference(_Shape):
    """A level line whose real length is known."""

    id: str
    a: Point
    b: Point
    length_m: float = Field(gt=0)


class Section(_Shape):
    id: str
    label: str = ""
    corners: list[str]
    pitch12: float | None = Field(default=None, ge=0)
    low_edge: list[str] | None = Field(default=None, min_length=2, max_length=2)
    downhill_deg: float | None = None
    pitch_source: Literal["person", "heights"] | None = None

    @model_validator(mode="after")
    def _one_direction(self) -> "Section":
        if self.low_edge is not None and self.downhill_deg is not None:
            raise ValueError(f"section {self.id} has both low_edge and downhill_deg; set only one")
        return self


class EdgeNote(_Shape):
    type: EdgeType | None = None
    review: Literal["confirmed", "estimated"] | None = None


class Outline(_Shape):
    references: list[Reference] = []
    corners: dict[str, Point] = {}
    sections: list[Section] = []
    edge_notes: dict[str, EdgeNote] = {}
    waste_pct: float = Field(default=0, ge=0, le=100)
    draft: Literal["unchecked", "checked"] | None = None


@dataclass(frozen=True)
class PhotoScale:
    """The scale of an aerial photo (API-12). `source_m_per_px` is the original photo's
    pixel, which limits the detail; the working image may be finer."""

    m_per_px: float
    source_m_per_px: float | None = None


@dataclass(frozen=True)
class Facts:
    """What is known about the sources of an address project (API-14). Days are text such
    as "2025-03-10": first and last day, or None when not known."""

    photo: tuple[str, str] | None = None
    heights: tuple[str, str] | None = None
    aligned: bool = True  # the map outline has a clear fit on the photo
    # Lengths a person measured on site, in metres per edge key (API-19).
    checked: dict[str, float] = field(default_factory=dict)
    # Section id to the pitch in a second survey, and how much higher it lies there.
    second: dict[str, tuple[float, float]] = field(default_factory=dict)


# --- Result (sent by the server) --------------------------------------------------


class ReferenceResult(_Shape):
    id: str
    given_m: float
    measured_m: float | None
    error_pct: float | None


class Scale(_Shape):
    source: Literal["lengths", "map"] | None
    m_per_px: float | None
    references: list[ReferenceResult]


class SectionResult(_Shape):
    id: str
    label: str
    pitch12: float | None
    plan_area_m2: float | None
    area_m2: float | None


class EdgeResult(_Shape):
    key: str
    a: Point
    b: Point
    sections: list[str]
    type: EdgeType | None
    suggested_type: EdgeType | None
    plan_length_m: float | None
    length_m: float | None
    unclear: Literal["shadow", "no_clear_line"] | None = None
    review: Literal["confirmed", "estimated"] | None = None


class LengthTotal(_Shape):
    count: int
    length_m: float
    estimated_m: float


class PitchArea(_Shape):
    pitch12: float
    area_m2: float


class Totals(_Shape):
    plan_area_m2: float | None
    area_m2: float | None
    waste_pct: float
    area_with_waste_m2: float | None
    lengths: dict[str, LengthTotal]
    by_pitch: list[PitchArea]
    estimated_share: float | None


class Issue(_Shape):
    level: Literal["blocker", "warning"]
    code: str
    message: str
    section_id: str | None = None
    edge_key: str | None = None


class RoofQuality(_Shape):
    """The image quality check repeated on the roof area only (API-7)."""

    blur: float | None
    dark_share: float | None
    notes: list[str]


class PhotoQuality(_Shape):
    """How good the photo is for the roof as it is drawn now (app/photo_quality.py)."""

    level: Literal["good", "fair", "poor"]
    score: int  # 0 to 100, as in the photo's rating
    border_visible: float | None  # share of the outer border that shows a clear line
    dark_share: float
    blur: float | None
    reasons: list[str]  # the same codes as in the photo's rating
    checked_on: Literal["map", "drawing"]  # along which borders


class Result(_Shape):
    engine_version: str
    scale: Scale
    sections: list[SectionResult]
    edges: list[EdgeResult]
    totals: Totals
    issues: list[Issue]
    can_confirm: bool
    roof_quality: RoofQuality | None = None
    photo_quality: PhotoQuality | None = None  # only of an address project
