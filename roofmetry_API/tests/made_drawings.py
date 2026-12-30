"""Drawings whose right answer is known: PDF pages and DXF files (API-24)."""

import io
import math

import ezdxf
import pypdfium2
from ezdxf.enums import TextEntityAlignment
from reportlab.pdfgen.canvas import Canvas
from shapely import maximum_inscribed_circle
from shapely.geometry import Polygon

FT = 0.3048
PAGE = (1224, 792)  # 17 by 11 inches


def edges_of(roof) -> list[tuple]:
    out = {}
    for ring in roof["sections"].values():
        for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
            out[tuple(sorted((a, b)))] = (roof["corners"][a], roof["corners"][b])
    return list(out.values())


def inside(roof, ring) -> tuple[float, float]:
    circle = maximum_inscribed_circle(Polygon([roof["corners"][k] for k in ring]))
    return circle.coords[0]


def pdf_roof(
    roof, ratio=96, words='SCALE: 1/8" = 1\'-0"', pitch=None, note=None, dims=True, frame=True,
    turn=0, printed=1.0, gap=0.0, rotate=0, separate=False,
) -> bytes:  # fmt: skip
    """`ratio` 96 is 1/8 inch for a foot. `printed` is a page printed smaller or larger."""
    file = io.BytesIO()
    c = Canvas(file, pagesize=PAGE)
    c.scale(printed, printed)
    if frame:
        c.rect(20, 20, PAGE[0] - 40, PAGE[1] - 40)
        c.rect(PAGE[0] - 220, 20, 200, 90)  # the title block, with lines of its own
        c.line(PAGE[0] - 220, 50, PAGE[0] - 20, 50)
    per_m = 72 / 0.0254 / ratio
    xs, ys = zip(*roof["corners"].values(), strict=True)
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    a = math.radians(turn)

    def at(p):
        x, y = (p[0] - mx) * per_m, (p[1] - my) * per_m
        return 480 + x * math.cos(a) - y * math.sin(a), 420 - x * math.sin(a) - y * math.cos(a)

    for one, two in edges_of(roof):
        (x0, y0), (x1, y1) = at(one), at(two)
        size = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / size * gap, (y1 - y0) / size * gap
        c.line(x0 + ux, y0 + uy, x1 - ux, y1 - uy)
        if separate:  # as some programs do: every line twice, in two halves
            c.line(x0, y0, (x0 + x1) / 2, (y0 + y1) / 2)
    c.setFont("Helvetica", 9)
    if dims:
        x0, y0 = at((min(xs), min(ys)))
        x1, _ = at((max(xs), min(ys)))
        c.line(x0, y0 + 22, x1, y0 + 22)
        c.drawCentredString((x0 + x1) / 2, y0 + 26, feet(max(xs) - min(xs)))
        x0, y0 = at((min(xs), min(ys)))
        _, y1 = at((min(xs), max(ys)))
        c.line(x0 - 22, y0, x0 - 22, y1)
        c.saveState()
        c.translate(x0 - 26, (y0 + y1) / 2)
        c.rotate(90)
        c.drawCentredString(0, 0, feet(max(ys) - min(ys)))
        c.restoreState()
    if pitch:
        for ring in roof["sections"].values():
            c.drawCentredString(*at(inside(roof, ring)), pitch)
    if note:
        c.drawString(60, 120, note)
    if words:
        c.drawString(PAGE[0] - 210, 34, words)
        c.drawString(PAGE[0] - 210, 60, "DATE 5/12/2024")
    c.showPage()
    c.save()
    if not rotate:
        return file.getvalue()
    document, turned = pypdfium2.PdfDocument(file.getvalue()), io.BytesIO()
    document[0].set_rotation(rotate)
    document.save(turned)
    return turned.getvalue()


def feet(metres: float) -> str:
    whole, inches = divmod(round(metres / FT * 12), 12)
    return f"{whole}'-{inches}\""


def dxf_roof(roof, units=6, per_unit=1.0, block=False, pitch="6/12") -> bytes:
    document = ezdxf.new("R2010")
    document.units = units
    space = document.modelspace()
    home = document.blocks.new("ROOF") if block else space
    for (x0, y0), (x1, y1) in edges_of(roof):
        home.add_line((x0 / per_unit, -y0 / per_unit), (x1 / per_unit, -y1 / per_unit))
    if block:
        space.add_blockref("ROOF", (100, 50))
    for ring in roof["sections"].values():
        x, y = inside(roof, ring)
        x, y = x / per_unit, -y / per_unit
        if block:
            x, y = x + 100, y + 50
        space.add_text(pitch, height=0.3 / per_unit).set_placement(
            (x, y), align=TextEntityAlignment.MIDDLE_CENTER
        )
    out = io.StringIO()
    document.write(out)
    return out.getvalue().encode()
