"""Fascia boards and soffit along the outer borders of the roof (API-21)."""

from pydantic import Field

from app.shape3d import STEPS
from app.takeoffs.common import FT, Line, Options, Roof, TakeoffResult, warning, whole


class FasciaOptions(Options):
    board_length_m: float = Field(default=16 * FT, ge=0.5, le=12)
    waste_pct: float = Field(default=10, ge=0, le=100)
    board_height_m: float | None = Field(default=None, gt=0, le=1)
    overhang_eave_m: float | None = Field(default=None, ge=0, le=3)
    overhang_rake_m: float | None = Field(default=None, ge=0, le=3)


def fascia_takeoff(roof: Roof, options: FasciaOptions) -> TakeoffResult:
    outer = [e for e in roof.result.edges if len(e.sections) == 1 and e.type not in STEPS]
    level = [e for e in outer if e.type != "rake"]
    rakes = [e for e in outer if e.type == "rake"]
    along = sum(e.length_m or 0 for e in level)
    slope = sum(e.length_m or 0 for e in rakes)
    total = along + slope
    if not outer:
        words = "The roof has no outer borders."
        return TakeoffResult(
            lines=[
                Line(
                    key="length",
                    label="Fascia",
                    value=None,
                    unit="m",
                    status="unavailable",
                    how=words,
                )
            ],
            issues=[warning("no_borders", words)],
        )
    guessed = any(e.review == "estimated" for e in outer)
    status = "estimated" if guessed else "calculated"

    def line(key, label, value, unit, how) -> Line:
        if value is None:
            return Line(key=key, label=label, value=None, unit=unit, status="unavailable", how=how)
        value = round(value, 3)
        return Line(key=key, label=label, value=value, unit=unit, status=status, how=how)

    def times(length: float, by: float | None) -> float | None:
        return None if by is None else length * by

    face = times(total, options.board_height_m)
    eaves = times(along, options.overhang_eave_m)
    gables = times(slope, options.overhang_rake_m)
    boards = whole(total * (1 + options.waste_pct / 100) / options.board_length_m)
    lines = [
        line("length", "Fascia", total, "m", "Level borders and rakes, rakes along the slope."),
        line("level", "Level borders", along, "m", "All outer borders that are not rakes."),
        line("rakes", "Rakes", slope, "m", "Measured along the slope."),
        line(
            "boards",
            "Boards",
            boards,
            "count",
            f"Boards of {options.board_length_m / FT:.3g} ft ({options.board_length_m:.2f} m), with "
            f"{options.waste_pct:g}% waste.",
        ),
        line(
            "face_area",
            "Face of the boards",
            face,
            "m2",
            "Enter the height of the board to get this."
            if face is None
            else "Length times the height of the board.",
        ),
        line(
            "soffit_eaves",
            "Soffit at the eaves",
            eaves,
            "m2",
            "Enter the overhang at the eaves to get this."
            if eaves is None
            else "Level borders times the overhang.",
        ),
        line(
            "soffit_rakes",
            "Soffit at the rakes",
            gables,
            "m2",
            "Enter the overhang at the rakes to get this."
            if gables is None
            else "Rakes times the overhang.",
        ),
    ]
    drawing = {
        "edges": [
            {
                "key": e.key,
                "kind": "rake" if e.type == "rake" else "level",
                "a": [e.a.x, e.a.y],
                "b": [e.b.x, e.b.y],
                "length_m": e.length_m,
            }
            for e in outer
        ]
    }
    return TakeoffResult(lines=lines, drawing=drawing)
