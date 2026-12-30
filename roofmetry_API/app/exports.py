"""A confirmed measurement as a file for other programs: JSON, CSV, GeoJSON or DXF."""

import csv
import io
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import ezdxf
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import Polygon

from app.engine import Outline, Result
from app.grid import Grid
from app.materials import M_PER_FT, SQFT
from app.shape3d import corner_heights


@dataclass(frozen=True)
class Exported:
    name: str
    address: str
    units: str  # "ft" or "m", for people; JSON and GeoJSON stay in metres
    version: int
    confirmed_at: datetime
    outline: Outline
    result: Result
    source: dict[str, Any]


def as_json(e: Exported) -> bytes:
    body = {
        "name": e.name,
        "address": e.address,
        "measurement_version": e.version,
        "confirmed_at": e.confirmed_at.isoformat(),
        "units": {"length": "m", "area": "m2", "pitch": "rise per 12", "position": "px"},
        "source": e.source,
        "result": e.result.model_dump(mode="json"),
        "outline": e.outline.model_dump(mode="json"),
    }
    return json.dumps(body, ensure_ascii=False, indent=2).encode()


def _safe(cell: Any) -> Any:
    """Excel runs text that begins like a formula. A label is only ever text."""
    if isinstance(cell, str) and cell.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + cell
    return cell


def as_csv(e: Exported) -> bytes:
    foot = e.units == "ft"
    length, area = ("ft", "sq ft") if foot else ("m", "m2")
    per_length, per_area = (M_PER_FT, SQFT) if foot else (1, 1)

    def number(value: float | None, per: float) -> float | str:
        return "" if value is None else round(value / per, 2)

    out = io.StringIO()
    write = csv.writer(out, lineterminator="\r\n")

    def line(*cells: Any) -> None:
        write.writerow([_safe(c) for c in cells])

    line("Address", e.address or e.name)
    line("Measurement version", e.version, "Confirmed", f"{e.confirmed_at:%Y-%m-%d}")
    line()
    line("Section", "Pitch (rise per 12)", f"Flat area ({area})", f"Roof area ({area})")
    for s in e.result.sections:
        flat, sloped = number(s.plan_area_m2, per_area), number(s.area_m2, per_area)
        line(s.label or s.id, "" if s.pitch12 is None else round(s.pitch12, 2), flat, sloped)
    totals = e.result.totals
    line("Total", "", number(totals.plan_area_m2, per_area), number(totals.area_m2, per_area))
    line()
    line("Edge type", "Count", f"Length ({length})", f"Of that estimated ({length})")
    for kind, total in totals.lengths.items():
        if total.count:
            line(
                kind.replace("_", " "),
                total.count,
                number(total.length_m, per_length),
                number(total.estimated_m, per_length),
            )
    line()
    line("Edge", "Type", f"Length ({length})", "Estimated")
    for i, edge in enumerate(e.result.edges, 1):
        kind = (edge.type or "unknown").replace("_", " ")
        guessed = "yes" if edge.review == "estimated" else ""
        line(i, kind, number(edge.length_m, per_length), guessed)
    return b"\xef\xbb\xbf" + out.getvalue().encode()  # so Excel knows it is UTF-8


def as_geojson(e: Exported, grid: Grid) -> bytes:
    """Longitude and latitude, as the standard asks. Only for a project from an address."""

    def place(x: float, y: float) -> list[float]:
        lon, lat = grid.to_lonlat(x, y)
        return [round(float(lon), 8), round(float(lat), 8)]

    given = {s.id: s for s in e.result.sections}
    features = []
    for s in e.outline.sections:
        ring = [place(e.outline.corners[c].x, e.outline.corners[c].y) for c in s.corners]
        # The standard wants outer rings against the clock.
        if Polygon(ring).exterior.is_ccw is False:
            ring.reverse()
        r = given[s.id]
        facts = {
            "kind": "section",
            "id": s.id,
            "label": s.label,
            "pitch12": r.pitch12,
            "area_m2": r.area_m2,
            "plan_area_m2": r.plan_area_m2,
        }
        shape = {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}
        features.append({"type": "Feature", "properties": facts, "geometry": shape})
    for edge in e.result.edges:
        facts = {
            "kind": "edge",
            "type": edge.type,
            "length_m": edge.length_m,
            "estimated": edge.review == "estimated",
        }
        ends = [place(edge.a.x, edge.a.y), place(edge.b.x, edge.b.y)]
        shape = {"type": "LineString", "coordinates": ends}
        features.append({"type": "Feature", "properties": facts, "geometry": shape})
    body = {"type": "FeatureCollection", "features": features}
    return json.dumps(body, ensure_ascii=False).encode()


# A colour number of the format for every edge type, on a layer of its own.
COLOURS = {"ridge": 6, "hip": 5, "valley": 3, "eave": 8, "rake": 30}


def as_dxf(e: Exported) -> bytes:
    """Lines in feet or metres, one layer per edge type, with heights when they are known."""
    per = M_PER_FT if e.units == "ft" else 1.0
    scale = (e.result.scale.m_per_px or 1.0) / per
    bottom = max((p.y for p in e.outline.corners.values()), default=0)
    left = min((p.x for p in e.outline.corners.values()), default=0)
    heights = corner_heights(e.outline, e.result) or {}
    drawing = ezdxf.new("R2010", setup=False)
    drawing.header["$INSUNITS"] = 2 if e.units == "ft" else 6
    space = drawing.modelspace()

    def spot(point, key=None) -> tuple[float, float, float]:
        z = heights.get(key, 0.0) / per
        return (point.x - left) * scale, (bottom - point.y) * scale, z

    for edge in e.result.edges:
        layer = (edge.type or "unknown").upper()
        if layer not in drawing.layers:
            drawing.layers.add(layer, color=COLOURS.get(edge.type or "", 7))
        one, two = edge.key.split("|")
        section = edge.sections[0]
        corners = e.outline.corners
        space.add_line(
            spot(corners[one], (section, one)),
            spot(corners[two], (section, two)),
            dxfattribs={"layer": layer},
        )
    drawing.layers.add("LABELS", color=7)
    given = {s.id: s for s in e.result.sections}
    for s in e.outline.sections:
        shape = Polygon([(e.outline.corners[c].x, e.outline.corners[c].y) for c in s.corners])
        r, middle = given[s.id], shape.representative_point()
        area = "" if r.area_m2 is None else f" {r.area_m2 / per**2:,.0f}"
        area += "" if not area else (" sq ft" if e.units == "ft" else " m2")
        pitch = "" if r.pitch12 is None else f" {r.pitch12:g}/12"
        words = "".join(c for c in s.label or s.id if c.isprintable())
        space.add_text(
            f"{words}{pitch}{area}",
            height=1.0 if e.units == "ft" else 0.3,
            dxfattribs={"layer": "LABELS"},
        ).set_placement(spot(middle), align=TextEntityAlignment.MIDDLE_CENTER)
    out = io.StringIO()
    drawing.write(out)
    return out.getvalue().encode(drawing.output_encoding, "dxfreplace")
