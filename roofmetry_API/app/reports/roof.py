"""The roof report as a PDF (API-18), laid out like the sample the client gave us.

It only shows what the confirmed measurement says. What the app does not measure is
called "not measured", never 0.
"""

import io
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from PIL import Image as Picture
from reportlab.lib.colors import Color, HexColor, black, white
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from shapely import maximum_inscribed_circle
from shapely.geometry import Polygon

from app.engine import Outline
from app.engine.contract import Result
from app.engine.edges import downhill
from app.fonts import BOLD, NORMAL, plain
from app.materials import MaterialSettings, materials
from app.shape3d import corner_heights
from app.site_checks import SiteCheck

WIDTH, HEIGHT = 842.0, 595.0  # A4 on its side, as in the sample
MARGIN = 36.0
M_PER_FT = 0.3048
SQFT = M_PER_FT**2
WASTE = (0, 5, 10, 12, 15, 17, 20)
SAME_BUILDING_M = 0.5  # roof parts closer together than this belong to one building
SMALLEST_TEXT = 4.5

SOFT = HexColor("#595959")
PALE = HexColor("#e9eef4")
LINE = HexColor("#bfc7d1")
WARN = HexColor("#a03000")

AUTOMATIC = "Automatic. Not checked by a person."


@dataclass(frozen=True)
class Style:
    name: str
    colour: Color
    width: float
    dash: tuple[float, ...] = ()  # so the types can be told apart in black and white


STYLES = {
    "eave": Style("Eaves", HexColor("#6b6b6b"), 1.0),
    "rake": Style("Rakes", HexColor("#b85a00"), 1.0, (7, 2)),
    "ridge": Style("Ridges", HexColor("#d000d0"), 2.2),
    "valley": Style("Valleys", HexColor("#3f8f00"), 1.4, (4, 2)),
    "hip": Style("Hips", HexColor("#2f4fd0"), 1.6),
    "wall_flashing": Style("Wall flashing", HexColor("#444444"), 1.2, (1.2, 2)),
    "step_flashing": Style("Step flashing", HexColor("#a00030"), 1.2, (3, 1.5, 1, 1.5)),
    "high_edge": Style("High edges", HexColor("#007a87"), 1.2, (9, 2, 2, 2)),
    "flat_edge": Style("Flat roof edges", HexColor("#806000"), 1.0, (2, 2)),
    "pitch_break": Style("Pitch changes", HexColor("#888888"), 0.8, (5, 3)),
}
UNKNOWN = Style("No type", black, 0.8)
# Always in the table, as in the sample. The others only when the roof has them.
ALWAYS = ("eave", "rake", "ridge", "valley", "hip", "wall_flashing", "step_flashing")
NOT_MEASURED = ("Parapets", "Chimneys", "Skylights", "Solar panels")


@dataclass(frozen=True)
class SideView:
    side: str
    picture: bytes
    taken_on: date | None = None


@dataclass(frozen=True)
class ReportFacts:
    """Everything the PDF shows."""

    company: str
    address: str
    units: str  # "ft" or "m"
    version: int
    made_at: datetime
    measurement_version: int
    confirmed_at: datetime
    outline: Outline
    result: Result
    picture: bytes  # the working image the corners belong to
    source: dict = field(default_factory=dict)
    source_kind: str = "photo"
    automatic: bool = False
    contact: str = ""
    customer: str = ""
    colour: str = "#1b1d1a"
    logo: bytes | None = None
    side_views: tuple[SideView, ...] = ()
    materials: MaterialSettings = field(default_factory=MaterialSettings)
    older: "OlderPhoto | None" = None
    checks: tuple[SiteCheck, ...] = ()


@dataclass(frozen=True)
class OlderPhoto:
    """Another photo of the same place on the same grid, so the borders fit on it too."""

    picture: bytes
    days: dict  # captured_from and captured_to, as in `source`
    attribution: str = ""


# --- words and numbers ----------------------------------------------------------------


def day(when: date) -> str:
    return f"{when:%B} {when.day}, {when.year}"


def short_length(metres: float, units: str) -> str:
    """For the drawing: feet and inches, or metres."""
    if units == "m":
        return f"{metres:.2f}"
    feet, inches = divmod(round(metres / M_PER_FT * 12), 12)
    return f"{feet}' {inches}\"" if inches else f"{feet}'"


def total_length(metres: float, units: str) -> str:
    return f"{metres:,.1f}" if units == "m" else f"{metres / M_PER_FT:,.0f}"


def area_number(m2: float, units: str) -> str:
    return f"{m2:,.1f}" if units == "m" else f"{m2 / SQFT:,.0f}"


def squares(m2: float) -> str:
    return f"{m2 / SQFT / 100:,.2f}"


def whole_pitch(pitch12: float) -> int:
    return math.floor(pitch12 + 0.5)


def pitches(sections) -> str:
    found = sorted({whole_pitch(s.pitch12) for s in sections if s.pitch12 is not None})
    return ", ".join(f"{p}:12" for p in found) or "-"


# --- the roof -------------------------------------------------------------------------


def buildings(outline: Outline, result: Result) -> list[set[str]]:
    """The section ids of each separate roof, the largest first."""
    scale = result.scale.m_per_px or 1.0
    shapes = {
        s.id: Polygon([(outline.corners[c].x, outline.corners[c].y) for c in s.corners])
        for s in outline.sections
    }
    left, groups = list(shapes), []
    while left:
        group, open_ = set(), [left.pop(0)]
        while open_:
            here = open_.pop()
            group.add(here)
            near = [i for i in left if shapes[i].distance(shapes[here]) * scale < SAME_BUILDING_M]
            left = [i for i in left if i not in near]
            open_ += near
        groups.append(group)
    area = {s.id: s.area_m2 or 0.0 for s in result.sections}
    return sorted(groups, key=lambda g: -sum(area[i] for i in g))


def columns(outline: Outline, result: Result) -> list[tuple[str, set[str]]]:
    """Total, main roof and detached roofs; from the third on they share a column."""
    groups = buildings(outline, result)
    out = [("TOTAL", {s.id for s in outline.sections})]
    out += [("MAIN ROOF", g) for g in groups[:1]]
    rest = groups[1:]
    if len(rest) <= 3:
        return out + [(f"DETACHED ROOF {i}", g) for i, g in enumerate(rest, 1)]
    out += [(f"DETACHED ROOF {i}", g) for i, g in enumerate(rest[:2], 1)]
    return [*out, (f"{len(rest) - 2} OTHER ROOFS", set().union(*rest[2:]))]


def summary(facts: ReportFacts) -> tuple[list[str], list[tuple[str, str | None, list[str]]]]:
    """The titles and rows of the summary table: words, edge type, one text per column."""
    result, units = facts.result, facts.units
    cols = columns(facts.outline, result)
    of = [[s for s in result.sections if s.id in ids] for _, ids in cols]
    known: list[dict] = []
    for _, ids in cols:
        sums: dict = defaultdict(lambda: [0.0, 0.0])
        for e in result.edges:
            if e.type and e.length_m is not None and e.sections and e.sections[0] in ids:
                sums[e.type][0] += e.length_m
                sums[e.type][1] += e.length_m if e.review == "estimated" else 0.0
        known.append(sums)

    def lengths(*types: str) -> list[str]:
        out = []
        for sums in known:
            whole = sum(sums[t][0] for t in types)
            guessed = sum(sums[t][1] for t in types)
            out.append(total_length(whole, units) + ("*" if guessed else ""))
        return out

    areas = [sum(s.area_m2 or 0 for s in part) for part in of]
    length = "ft" if units == "ft" else "m"
    rows = [("Roof area (squares)", None, [squares(a) for a in areas])]
    area_name = "Roof area (sq ft)" if units == "ft" else "Roof area (m²)"
    rows.append((area_name, None, [area_number(a, units) for a in areas]))
    rows.append(("Pitches", None, [pitches(part) for part in of]))
    rows.append(("Number of facets", None, [str(len(part)) for part in of]))
    for kind, style in STYLES.items():
        if kind in ALWAYS or known[0][kind][0] > 0:
            rows.append((f"{style.name} ({length})", kind, lengths(kind)))
        if kind == "rake":
            rows.append((f"Drip edge ({length})", None, lengths("eave", "rake")))
    return [name for name, _ in cols], rows


def by_pitch(result: Result) -> list[tuple[int, float]]:
    sums: dict[int, float] = defaultdict(float)
    for s in result.sections:
        if s.pitch12 is not None and s.area_m2 is not None:
            sums[whole_pitch(s.pitch12)] += s.area_m2
    return sorted(sums.items())


def waste_levels(chosen: float) -> list[float]:
    return sorted({*map(float, WASTE), float(chosen)})


# --- the pages ------------------------------------------------------------------------


class Pages:
    title = "ROOF REPORT"
    sharpness = 1800  # pixels along the longer side of a photo

    def __init__(self, facts: ReportFacts, canvas: Canvas | None = None) -> None:
        self.f = facts
        self.file = io.BytesIO()
        self.c = canvas or Canvas(self.file, pagesize=(WIDTH, HEIGHT))
        self.c.setTitle(plain(f"Roof report - {facts.address}"))
        self.c.setAuthor(plain(facts.company))
        self.brand = HexColor(facts.colour)
        light = 0.299 * self.brand.red + 0.587 * self.brand.green + 0.114 * self.brand.blue
        self.on_brand = black if light > 0.6 else white
        self.photo = Picture.open(io.BytesIO(facts.picture)).convert("RGB")
        self.points = {k: (p.x, p.y) for k, p in facts.outline.corners.items()}
        self.shapes = {
            s.id: Polygon([self.points[c] for c in s.corners]) for s in facts.outline.sections
        }
        xs, ys = zip(*(xy for p in self.shapes.values() for xy in p.exterior.coords), strict=True)
        self.box = min(xs), min(ys), max(xs), max(ys)
        self.estimated = any(e.review == "estimated" for e in facts.result.edges)
        self.has_sides = bool(facts.side_views)
        self.heights = corner_heights(facts.outline, facts.result)

    # small helpers

    def text(self, x, y, words, size=10.0, font=NORMAL, colour=black, align="left", room=None):
        words = plain(str(words))
        if room:
            while size > SMALLEST_TEXT and stringWidth(words, font, size) > room:
                size -= 0.25
            if stringWidth(words, font, size) > room:
                while words and stringWidth(words + "...", font, size) > room:
                    words = words[:-1]
                words += "..."
        self.c.setFont(font, size)
        self.c.setFillColor(colour)
        draw = {
            "left": self.c.drawString,
            "right": self.c.drawRightString,
            "centre": self.c.drawCentredString,
        }[align]
        draw(x, y, words)

    def wrapped(self, x, y, words, room, size=9.5, colour=black, step=13.0) -> float:
        line = ""
        for word in [*plain(words).split(), None]:
            longer = f"{line} {word}".strip()
            if word is None or stringWidth(longer, NORMAL, size) > room:
                self.text(x, y, line, size, colour=colour, room=room)
                y -= step
                line = word or ""
            else:
                line = longer
        return y

    def start(self, title: str, number: int) -> None:
        self.c.setFillColor(self.brand)
        self.c.rect(0, HEIGHT - 58, 330, 40, stroke=0, fill=1)
        self.text(MARGIN, HEIGHT - 45, title, 20, BOLD, self.on_brand, room=285)
        self.text(350, HEIGHT - 42, f"Address: {self.f.address}", 10.5, room=370)
        self.text(WIDTH - MARGIN, HEIGHT - 42, f"Page {number}", 10, BOLD, align="right")

    def end(self) -> None:
        self.c.setStrokeColor(LINE)
        self.c.setLineWidth(0.6)
        self.c.setDash()
        self.c.line(MARGIN, 34, WIDTH - MARGIN, 34)
        words = f"{self.f.company}  |  Report {self.f.version}, {day(self.f.made_at)}"
        self.text(MARGIN, 21, words, 8, colour=SOFT, room=500)
        if self.estimated:
            words = "* Estimated: check on site before ordering"
            self.text(WIDTH - MARGIN, 21, words, 8, colour=SOFT, align="right")
        self.c.showPage()

    def place(self, left, bottom, width, height):
        """A function from image pixels to the page, with the roof filling the frame."""
        x0, y0, x1, y1 = self.box
        k = min(width / max(x1 - x0, 1e-6), height / max(y1 - y0, 1e-6))
        dx = left + (width - k * (x1 - x0)) / 2
        dy = bottom + (height - k * (y1 - y0)) / 2
        return lambda p: (dx + k * (p[0] - x0), dy + k * (y1 - p[1]))

    def outline_path(self, corners, at):
        path = self.c.beginPath()
        for i, corner in enumerate(corners):
            (path.lineTo if i else path.moveTo)(*at(corner))
        path.close()
        return path

    def edges(self, at, one_colour=None) -> None:
        self.c.setLineCap(1)
        for e in self.f.result.edges:
            style = STYLES.get(e.type or "", UNKNOWN)
            self.c.setStrokeColor(one_colour or style.colour)
            self.c.setLineWidth(style.width)
            self.c.setDash(*([list(style.dash)] if style.dash else []))
            self.c.line(*at((e.a.x, e.a.y)), *at((e.b.x, e.b.y)))
        self.c.setDash()

    def in_sections(self, at, words_of) -> None:
        """A word in the widest place of each section, as large as fits."""
        for s in self.f.result.sections:
            words = words_of(s)
            shape = self.shapes[s.id]
            circle = maximum_inscribed_circle(shape)
            centre, rim = circle.coords[0], circle.coords[-1]
            # A long section is equally wide in many places. Then its middle looks best.
            middle, room = shape.centroid, 0.9 * math.dist(centre, rim)
            if shape.contains(middle) and shape.exterior.distance(middle) >= room:
                centre, rim = (
                    middle.coords[0],
                    shape.exterior.interpolate(shape.exterior.project(middle)).coords[0],
                )
            radius = math.dist(at(centre), at(rim))
            size = max(5.0, min(12.0, 1.8 * radius / max(stringWidth(words, BOLD, 1), 0.1)))
            x, y = at(centre)
            self.c.setFillColor(Color(1, 1, 1, alpha=0.75))
            wide = stringWidth(words, BOLD, size) + 2
            self.c.rect(x - wide / 2, y - size * 0.45, wide, size, stroke=0, fill=1)
            self.text(x, y - size * 0.35, words, size, BOLD, align="centre")

    def north(self, x, y) -> None:
        """Only photos found by address are known to have north at the top."""
        if not self.f.source.get("photo"):
            return
        self.c.setFillColor(black)
        path = self.c.beginPath()
        path.moveTo(x, y + 22)
        path.lineTo(x - 6, y)
        path.lineTo(x, y + 5)
        path.lineTo(x + 6, y)
        path.close()
        self.c.drawPath(path, stroke=0, fill=1)
        self.text(x, y + 25, "N", 10, BOLD, align="centre")

    def photo_part(self, width, height, margin=0.18):
        """The photo around the roof in the shape of the frame, and its place in pixels."""
        x0, y0, x1, y1 = self.box
        w, h = (x1 - x0) * (1 + 2 * margin), (y1 - y0) * (1 + 2 * margin)
        k = max(w / width, h / height)
        w, h = width * k, height * k
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        full_w, full_h = self.photo.size
        left = min(max(cx - w / 2, 0), max(full_w - w, 0))
        top = min(max(cy - h / 2, 0), max(full_h - h, 0))
        part = self.photo.crop(
            (round(left), round(top), round(min(left + w, full_w)), round(min(top + h, full_h)))
        )
        if max(part.size) > self.sharpness:
            part.thumbnail((self.sharpness, self.sharpness))
        file = io.BytesIO()
        part.save(file, "JPEG", quality=88)
        file.seek(0)
        shown = min(w, full_w - left) / k, min(h, full_h - top) / k
        return ImageReader(file), left, top, k, shown

    # the pages themselves

    def contents(self) -> list[str]:
        return [name for name, _ in self.steps()]

    def cover_numbers(self) -> list[tuple[str, str]]:
        f, total = self.f, self.f.result.totals.area_m2
        main = max(by_pitch(f.result), key=lambda p: p[1])[0]
        unit = "sq ft" if f.units == "ft" else "m²"
        return [
            ("Total roof area", f"{area_number(total, f.units)} {unit}"),
            ("Squares", squares(total)),
            ("Main pitch", f"{main}:12"),
        ]

    def mark(self) -> str:
        """A warning on the first page, or nothing."""
        return AUTOMATIC if self.f.automatic else ""

    def cover(self) -> None:
        f, c = self.f, self.c
        if f.logo:
            logo = ImageReader(io.BytesIO(f.logo))
            w, h = logo.getSize()
            k = min(260 / w, 80 / h)
            c.drawImage(
                logo, WIDTH - MARGIN - w * k, HEIGHT - 30 - h * k, w * k, h * k, mask="auto"
            )
        else:
            self.text(
                WIDTH - MARGIN, HEIGHT - 62, f.company, 24, BOLD, self.brand, "right", room=380
            )
        if f.contact:
            y = HEIGHT - 122 if f.logo else HEIGHT - 80
            self.text(WIDTH - MARGIN, y, f.contact, 9.5, colour=SOFT, align="right", room=380)
        y = HEIGHT - 42
        if f.customer.strip():
            self.text(MARGIN, y, "Prepared for", 11, BOLD)
            for line in [x.strip() for x in f.customer.splitlines() if x.strip()][:5]:
                y -= 14.5
                self.text(MARGIN, y, line, 10.5, room=360)
        self.text(WIDTH - MARGIN, HEIGHT - 142, self.mark(), 12, BOLD, WARN, "right")
        self.text(MARGIN, HEIGHT - 142, f"Report {f.version}, {f.made_at:%A}, {day(f.made_at)}", 11)
        c.setFillColor(self.brand)
        c.rect(0, HEIGHT - 212, 480, 56, stroke=0, fill=1)
        self.text(MARGIN, HEIGHT - 196, self.title, 33, BOLD, self.on_brand)

        y = HEIGHT - 246
        self.text(MARGIN, y, "Contents", 11, BOLD)
        names = self.contents()
        for i, name in enumerate(names, 1):
            y -= min(17, 165 / len(names))  # the numbers below keep their place
            self.text(MARGIN, y, name, 10)
            self.text(232, y, f"Page {i}", 10, align="right")
        y = 158
        for name, words in self.cover_numbers():
            self.text(MARGIN, y, name, 10, colour=SOFT, room=100)
            self.text(232, y, words, 14, BOLD, align="right")
            y -= 24

        left, bottom, wide, high = 262, 76, WIDTH - MARGIN - 262, HEIGHT - 212 - 18 - 76
        image, _, _, _, (w, h) = self.photo_part(wide, high)
        x, y = left + (wide - w) / 2, bottom + (high - h) / 2
        c.saveState()
        path = c.beginPath()
        path.roundRect(x, y, w, h, 14)
        c.clipPath(path, stroke=0)
        c.drawImage(image, x, y, w, h)
        c.restoreState()
        c.setStrokeColor(self.brand)
        c.setLineWidth(3)
        c.roundRect(x, y, w, h, 14)
        self.text(x, 58, f"Address: {f.address}", 11, BOLD, room=WIDTH - MARGIN - x)
        credit = (f.source.get("photo") or {}).get("attribution")
        if credit:
            self.text(x, 45, f"Photo: {credit}", 7.5, colour=SOFT, room=WIDTH - MARGIN - x)
        self.end()

    def summary_page(self, number: int) -> None:
        self.start("REPORT SUMMARY", number)
        titles, rows = summary(self.f)
        left, wide, first = MARGIN + 20, WIDTH - 2 * MARGIN - 40, 190
        col = (wide - first) / len(titles)
        high = min(23.0, 400 / (len(rows) + 1))
        y = HEIGHT - 100
        self.text(left + 8, y, "DESCRIPTION", 10, BOLD, self.brand)
        for i, title in enumerate(titles):
            self.text(left + first + col * (i + 0.5), y, title, 10, BOLD, self.brand, "centre")
        y -= 9
        for i, (name, kind, cells) in enumerate(rows):
            y -= high
            if i % 2 == 0:
                self.c.setFillColor(PALE)
                self.c.rect(left, y, wide, high, stroke=0, fill=1)
            colour = STYLES[kind].colour if kind else black
            at = y + high / 2 - 3.5
            self.text(left + 8, at, name, 10, BOLD, colour)
            for k, cell in enumerate(cells):
                middle = left + first + col * (k + 0.5)
                self.text(middle, at, cell, 10, BOLD, colour, "centre", room=col - 6)
        y -= 20
        y = self.wrapped(
            left,
            y,
            f"Not measured in this report: {', '.join(NOT_MEASURED).lower()}. Drip edge is eaves "
            "plus rakes. Pitches are rounded to whole numbers; areas use the exact pitch.",
            wide,
            8.5,
            SOFT,
            11,
        )
        quality = self.f.result.photo_quality
        if quality and quality.level == "poor":
            words = "Rough estimate: the photo shows little detail. Check the roof on site first."
            self.text(left, y - 6, words, 10, BOLD, HexColor("#a03000"))
        self.end()

    def light(self, section) -> float:
        """How bright a section is, from 0 to 1. The light comes from the upper left, as on
        maps."""
        down = downhill(self.f.outline, section, self.shapes[section.id])
        slope = math.atan((section.pitch12 or 0) / 12)
        facing = 0.0 if down is None else -(float(down[0]) + float(down[1])) / math.sqrt(2)
        light = 0.62 * math.cos(slope) + 0.75 * math.sin(slope) * facing
        return min(0.95, max(0.38, 0.12 + light))

    def diagram_3d(self, number: int) -> None:
        self.start("3D DIAGRAM", number)
        at = self.place(MARGIN + 60, 158, WIDTH - 2 * MARGIN - 120, HEIGHT - 158 - 76)
        for s in self.f.outline.sections:
            grey = self.light(s)
            self.c.setFillColor(Color(grey, grey, grey))
            corners = [self.points[c] for c in s.corners]
            self.c.drawPath(self.outline_path(corners, at), stroke=0, fill=1)
        self.edges(at)
        self.north(WIDTH - MARGIN - 12, HEIGHT - 105)
        total, chosen = self.f.result.totals.area_m2, self.f.outline.waste_pct
        self.text(MARGIN, 134, f"Waste factor chart ({squares(total)} squares)", 11, BOLD)
        levels = waste_levels(chosen)
        col = (WIDTH - 2 * MARGIN - 110) / len(levels)
        unit = "sq ft" if self.f.units == "ft" else "m²"
        self.c.setFillColor(PALE)
        self.c.rect(MARGIN, 58, WIDTH - 2 * MARGIN, 44, stroke=0, fill=1)
        for y, name in ((112, "Waste"), (87, f"Area ({unit})"), (66, "Squares")):
            self.text(MARGIN + 6, y, name, 10, BOLD)
        for i, level in enumerate(levels):
            x = MARGIN + 110 + col * (i + 0.5)
            here = level == chosen
            if here:
                self.c.setStrokeColor(self.brand)
                self.c.setLineWidth(1.6)
                self.c.rect(x - col / 2 + 2, 55, col - 4, 70)
            area = total * (1 + level / 100)
            font = BOLD if here else NORMAL
            self.text(x, 112, f"{level:g}%", 10, BOLD, align="centre")
            self.text(x, 87, area_number(area, self.f.units), 10, font, align="centre")
            self.text(x, 66, squares(area), 10, font, align="centre")
        self.text(MARGIN, 43, "The box shows the waste chosen for this roof.", 8, colour=SOFT)
        self.end()

    def legend(self, y: float) -> None:
        """Every line type of this roof with its total."""
        totals = self.f.result.totals.lengths
        used = [k for k in STYLES if totals.get(k) and totals[k].count]
        unit = "ft" if self.f.units == "ft" else "m"
        col = (WIDTH - 2 * MARGIN) / 4
        for i, kind in enumerate(used):
            x, row = MARGIN + col * (i % 4), y - 16 * (i // 4)
            style, total = STYLES[kind], totals[kind]
            self.c.setStrokeColor(style.colour)
            self.c.setLineWidth(style.width)
            self.c.setDash(*([list(style.dash)] if style.dash else []))
            self.c.line(x, row + 3, x + 28, row + 3)
            self.c.setDash()
            star = "*" if total.estimated_m > 0 else ""
            words = f"{style.name}: {total_length(total.length_m, self.f.units)} {unit}{star}"
            self.text(x + 34, row, words, 9.5, BOLD, style.colour, room=col - 40)

    def lengths(self, number: int) -> None:
        self.start("LENGTHS DIAGRAM", number)
        at = self.place(MARGIN + 30, 112, WIDTH - 2 * MARGIN - 60, HEIGHT - 112 - 82)
        self.edges(at)
        left_out = 0
        for e in self.f.result.edges:
            if e.length_m is None:
                continue
            words = short_length(e.length_m, self.f.units)
            words += "*" if e.review == "estimated" else ""
            a, b = at((e.a.x, e.a.y)), at((e.b.x, e.b.y))
            size = min(8.0, math.dist(a, b) / max(stringWidth(words, NORMAL, 1), 0.1))
            if size < SMALLEST_TEXT:
                left_out += 1
                continue
            angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            angle = angle - 180 if angle > 90 else angle + 180 if angle <= -90 else angle
            self.c.saveState()
            self.c.translate((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            self.c.rotate(angle)
            colour = STYLES.get(e.type or "", UNKNOWN).colour
            self.text(0, 2.5, words, size, colour=colour, align="centre")
            self.c.restoreState()
        self.north(WIDTH - MARGIN - 12, HEIGHT - 105)
        self.legend(88)
        unit = "feet and inches" if self.f.units == "ft" else "metres"
        words = f"Lengths along the slope, in {unit}."
        if left_out:
            one = left_out == 1
            words += (
                f" {left_out} short edge{'' if one else 's'} {'has' if one else 'have'} no number "
            )
            words += f"here but {'is' if one else 'are'} in the totals."
        self.text(MARGIN, 42, words, 8, colour=SOFT)
        self.end()

    def pitch_page(self, number: int) -> None:
        self.start("PITCHES DIAGRAM", number)
        at = self.place(MARGIN + 180, 66, WIDTH - 2 * MARGIN - 210, HEIGHT - 66 - 80)
        self.edges(at)
        self.in_sections(at, lambda s: "?" if s.pitch12 is None else f"{whole_pitch(s.pitch12)}:12")
        self.north(WIDTH - MARGIN - 12, HEIGHT - 105)
        unit = "sq ft" if self.f.units == "ft" else "m²"
        y = HEIGHT - 92
        self.text(MARGIN, y, "Area by pitch", 11, BOLD)
        rows = [(f"{p}:12", area_number(a, self.f.units)) for p, a in by_pitch(self.f.result)]
        rows.append(("Total", area_number(self.f.result.totals.area_m2, self.f.units)))
        high = min(20.0, 380 / (len(rows) + 1))
        y -= 26
        self.c.setFillColor(self.brand)
        self.c.rect(MARGIN, y - 6, 150, 20, stroke=0, fill=1)
        self.text(MARGIN + 8, y, "Pitch", 10, BOLD, self.on_brand)
        self.text(MARGIN + 142, y, f"Area ({unit})", 10, BOLD, self.on_brand, "right")
        for i, (name, area) in enumerate(rows):
            y -= high
            if i % 2 == 0:
                self.c.setFillColor(PALE)
                self.c.rect(MARGIN, y - high * 0.3, 150, high, stroke=0, fill=1)
            self.text(MARGIN + 8, y, name, 10, BOLD)
            self.text(MARGIN + 142, y, area, 10, BOLD, align="right")
        self.end()

    def area_page(self, number: int) -> None:
        self.start("AREA DIAGRAM", number)
        at = self.place(MARGIN + 30, 80, WIDTH - 2 * MARGIN - 60, HEIGHT - 80 - 80)
        self.edges(at)
        units = self.f.units
        self.in_sections(at, lambda s: "?" if s.area_m2 is None else area_number(s.area_m2, units))
        self.north(WIDTH - MARGIN - 12, HEIGHT - 105)
        total, unit = self.f.result.totals.area_m2, "sq ft" if units == "ft" else "m²"
        words = f"Total: {area_number(total, units)} {unit} = {squares(total)} squares"
        self.text(MARGIN, 52, words, 11, BOLD)
        words = f"Facets: {len(self.f.result.sections)}"
        self.text(WIDTH - MARGIN, 52, words, 11, BOLD, align="right")
        self.end()

    def sides(self, number: int) -> None:
        self.start("DRONE IMAGES", number)
        order = ("north", "south", "east", "west")
        views = {v.side: v for v in self.f.side_views}
        wide, high = (WIDTH - 2 * MARGIN - 24) / 2, 205
        for i, side in enumerate(s for s in order if s in views):
            view = views[side]
            x = MARGIN + (wide + 24) * (i % 2)
            y = HEIGHT - 82 - (high + 28) * (i // 2)
            words = f"{side.upper()} SIDE" + (f", {day(view.taken_on)}" if view.taken_on else "")
            self.text(x + wide / 2, y, words, 10, BOLD, align="centre")
            picture = Picture.open(io.BytesIO(view.picture)).convert("RGB")
            picture.thumbnail((1400, 1400))
            k = min(wide / picture.width, high / picture.height)
            w, h = picture.width * k, picture.height * k
            self.c.drawImage(ImageReader(picture), x + (wide - w) / 2, y - 6 - h, w, h)
        self.end()

    def how(self, number: int) -> None:
        self.start("HOW MEASURED", number)
        f, wide, high = self.f, 370, 400
        image, left, top, k, (w, h) = self.photo_part(wide, high, 0.08)
        x, y = MARGIN, HEIGHT - 82 - h
        self.c.drawImage(image, x, y, w, h)

        def at(p):
            return x + (p[0] - left) / k, y + h - (p[1] - top) / k

        self.c.saveState()
        path = self.c.beginPath()
        path.rect(x, y, w, h)
        self.c.clipPath(path, stroke=0)
        self.edges(at, HexColor("#ffe000"))
        self.c.restoreState()
        self.text(x, y - 13, "The confirmed borders on the picture they were drawn on.", 8.5)

        x, y, wide = MARGIN + 395, HEIGHT - 92, WIDTH - 2 * MARGIN - 395
        for title, words in how_measured(f):
            self.text(x, y, title, 10.5, BOLD)
            y = self.wrapped(x, y - 14, words, wide) - 7
        self.end()

    def views(self, number: int) -> None:
        """The roof seen from four sides, half from above. Only the roof is known, so no
        walls are drawn."""
        self.start("3D VIEWS", number)
        m = self.f.result.scale.m_per_px
        compass = bool(self.f.source.get("photo"))
        tilt = math.radians(35)
        # Seen from there: what lies to the right, and what lies farther away. In picture
        # directions, where y grows downwards.
        looks = {
            ("north", "top"): ((-1, 0), (0, 1)),
            ("east", "right side"): ((0, -1), (-1, 0)),
            ("south", "bottom"): ((1, 0), (0, -1)),
            ("west", "left side"): ((0, 1), (1, 0)),
        }
        wide, high = (WIDTH - 2 * MARGIN - 24) / 2, 205
        for i, ((side, part), (right, away)) in enumerate(looks.items()):
            faces = []
            for s in self.f.outline.sections:
                spots, far = [], []
                for corner in s.corners:
                    x, y = self.points[corner]
                    depth = (x * away[0] + y * away[1]) * m
                    z = self.heights[s.id, corner]
                    across = (x * right[0] + y * right[1]) * m
                    spots.append((across, z * math.cos(tilt) + depth * math.sin(tilt)))
                    far.append(depth)
                faces.append((sum(far) / len(far), self.light(s), spots))
            xs, ys = zip(*(p for _, _, spots in faces for p in spots), strict=True)
            k = min((wide - 20) / max(max(xs) - min(xs), 0.1), high / max(max(ys) - min(ys), 0.1))
            left = MARGIN + (wide + 24) * (i % 2) + (wide - k * (max(xs) - min(xs))) / 2
            top = HEIGHT - 82 - (high + 28) * (i // 2)
            bottom = top - 8 - high + (high - k * (max(ys) - min(ys))) / 2
            x0, y0 = min(xs), min(ys)
            words = (
                f"FROM THE {side.upper()}" if compass else f"FROM THE {part.upper()} OF THE PICTURE"
            )
            middle = MARGIN + (wide + 24) * (i % 2) + wide / 2
            self.text(middle, top, words, 10, BOLD, align="centre")
            self.c.setStrokeColor(HexColor("#333333"))
            self.c.setLineWidth(0.7)
            self.c.setLineJoin(1)
            for _, grey, spots in sorted(faces, key=lambda f: -f[0]):
                self.c.setFillColor(Color(grey, grey, grey))
                path = self.outline_path(
                    spots,
                    lambda p, left=left, k=k, bottom=bottom, x0=x0, y0=y0: (
                        left + k * (p[0] - x0),
                        bottom + k * (p[1] - y0),
                    ),
                )
                self.c.drawPath(path, stroke=1, fill=1)
        words = "Drawn from the borders and pitches. The height above the ground is not known."
        self.text(MARGIN, 42, words, 8, colour=SOFT)
        self.end()

    def material_page(self, number: int) -> None:
        self.start("MATERIALS", number)
        levels = waste_levels(self.f.outline.waste_pct)
        rows = materials(self.f.result, levels, self.f.materials)
        left, first = MARGIN, 250
        col = (WIDTH - 2 * MARGIN - first) / len(levels)
        y = HEIGHT - 100
        self.text(left + 8, y, "Estimated quantities at this waste", 10, BOLD, self.brand)
        for i, level in enumerate(levels):
            x = left + first + col * (i + 0.5)
            self.text(x, y, f"{level:g}%", 10, BOLD, self.brand, "centre")
        y -= 9
        for i, row in enumerate(rows):
            y -= 30
            if i % 2 == 0:
                self.c.setFillColor(PALE)
                self.c.rect(left, y, WIDTH - 2 * MARGIN, 30, stroke=0, fill=1)
            self.text(left + 8, y + 11, f"{row.name} ({row.unit})", 10, BOLD, room=first - 12)
            for k, amount in enumerate(row.amounts):
                x = left + first + col * (k + 0.5)
                font = BOLD if levels[k] == self.f.outline.waste_pct else NORMAL
                self.text(x, y + 11, f"{amount:,}", 11, font, align="centre")
        s = self.f.materials
        y -= 24
        for words in (
            (
                "These are estimates, rounded up to whole units. Check them before you order. Waste "
                "is added to what covers area, not to lengths."
            ),
            (
                f"Counted with: {s.bundles_per_square:g} bundles per square; underlayment "
                f"{s.underlayment_sqft_per_roll:,g} sq ft per roll; cap {s.cap_ft_per_bundle:g} ft and "
                f"starter {s.starter_ft_per_bundle:g} ft per bundle; ice and water barrier "
                f"{s.ice_water_ft_per_roll:g} ft per roll; drip edge {s.drip_edge_ft_per_piece:g} ft "
                "per piece."
            ),
            (
                "Cap covers ridges and hips. Starter and drip edge follow eaves and rakes. Ice and "
                "water barrier follows eaves and valleys, one width."
            ),
        ):
            y = self.wrapped(left, y, words, WIDTH - 2 * MARGIN, 9, SOFT, 12) - 4
        if self.estimated:
            words = "Some borders are estimated. Measure them on site first."
            self.text(left, y - 4, words, 10, BOLD, HexColor("#a03000"))
        self.end()

    def older_page(self, number: int) -> None:
        self.start("OLDER PHOTO", number)
        older, now = self.f.older, self.f.source.get("photo") or {}
        wide, high = (WIDTH - 2 * MARGIN - 24) / 2, 380
        newest = self.photo
        shown = (
            (older.picture, older.days, older.attribution),
            (None, now, now.get("attribution")),
        )
        for i, (data, days, credit) in enumerate(shown):
            if data is not None:
                self.photo = Picture.open(io.BytesIO(data)).convert("RGB")
            image, left, top, k, (w, h) = self.photo_part(wide, high, 0.12)
            self.photo = newest
            x, y = MARGIN + (wide + 24) * i, HEIGHT - 98 - h
            self.text(x, HEIGHT - 90, _days(days), 10.5, BOLD, room=wide)
            self.c.drawImage(image, x, y, w, h)
            self.c.saveState()
            path = self.c.beginPath()
            path.rect(x, y, w, h)
            self.c.clipPath(path, stroke=0)
            self.edges(
                lambda p, x=x, y=y, h=h, k=k, left=left, top=top: (
                    x + (p[0] - left) / k,
                    y + h - (p[1] - top) / k,
                ),
                HexColor("#ffe000"),
            )
            self.c.restoreState()
            if credit:
                self.text(x, y - 11, f"Photo: {credit}", 7.5, colour=SOFT, room=wide)
        words = "The borders of today on both photos. Only the newer photo was measured."
        self.text(MARGIN, 42, words, 8, colour=SOFT)
        self.end()

    def checks_page(self, number: int) -> None:
        """What the app calculated beside what a person measured, on as many pages as needed."""
        each = 13
        parts = [self.f.checks[i : i + each] for i in range(0, len(self.f.checks), each)]
        for part in parts:
            self.start("CHECKED ON SITE", number)
            left, y = MARGIN, HEIGHT - 100
            columns = ((230, "right"), (330, "right"), (350, "left"))
            self.text(left + 8, y, "Number", 10, BOLD, self.brand)
            heads = ("Calculated", "On site", "Date")
            for (x, align), head in zip(columns, heads, strict=True):
                self.text(left + x, y, head, 10, BOLD, self.brand, align)
            y -= 9
            for i, check in enumerate(part):
                y -= 30
                if i % 2 == 0:
                    self.c.setFillColor(PALE)
                    self.c.rect(left, y, WIDTH - 2 * MARGIN, 30, stroke=0, fill=1)
                app_says = "-" if check.calculated is None else self.amount(check.calculated, check)
                self.text(left + 8, y + 11, check.label, 9.5, BOLD, room=155)
                self.text(left + 230, y + 11, app_says, 9.5, align="right")
                self.text(
                    left + 330, y + 11, self.amount(check.measured, check), 9.5, BOLD, align="right"
                )
                # Without its note: that is for the team, and customers get this report.
                self.text(left + 350, y + 11, day(check.when), 9)
            words = "A value from the site stands beside the calculated one. It does not change "
            self.text(MARGIN, 42, words + "the other pages.", 8, colour=SOFT)
            self.end()

    def amount(self, value: float, check: SiteCheck) -> str:
        if check.unit == "m":
            return f"{value / 0.3048:,.1f} ft" if self.f.units == "ft" else f"{value:,.2f} m"
        if check.unit == "m2":
            foot = self.f.units == "ft"
            return f"{value / 0.3048**2:,.0f} sq ft" if foot else f"{value:,.1f} m²"
        return f"{value:g}:12" if check.unit == "pitch12" else f"{value:g}"

    def steps(self) -> list:
        """Every page after the cover, in order, with its name in the contents."""
        pages = [
            ("Report summary", self.summary_page),
            ("3D diagram", self.diagram_3d),
            ("Lengths diagram", self.lengths),
            ("Pitches diagram", self.pitch_page),
            ("Area diagram", self.area_page),
        ]
        if self.heights is not None:
            pages.append(("3D views", self.views))
        if self.has_sides:
            pages.append(("Drone images", self.sides))
        pages.append(("Materials", self.material_page))
        if self.f.older is not None:
            pages.append(("Older photo", self.older_page))
        if self.f.checks:
            pages.append(("Checked on site", self.checks_page))
        return [*pages, ("How this was measured", self.how)]

    def make(self) -> bytes:
        self.cover()
        for number, (_, step) in enumerate(self.steps(), 1):
            step(number)
        self.c.save()
        return self.file.getvalue()


def _days(facts: dict) -> str:
    first, last = facts.get("captured_from"), facts.get("captured_to")
    if not first:
        return "date not known"
    first, last = date.fromisoformat(first), date.fromisoformat(last or first)
    return day(first) if first == last else f"between {day(first)} and {day(last)}"


def how_measured(f: ReportFacts) -> list[tuple[str, str]]:
    photo, heights = f.source.get("photo"), f.source.get("heights")
    if photo:
        detail = photo.get("source_m_per_px")
        words = f"{photo.get('attribution') or photo.get('provider')}, {_days(photo)}."
        if detail:
            size = f"{detail / 0.0254:.0f} in" if f.units == "ft" else f"{detail * 100:.0f} cm"
            words += f" One pixel is about {size} on the ground."
        out = [("Photo", words)]
    else:
        kind = "drawing" if f.source_kind == "drawing" else "photo"
        out = [("Picture", f"A {kind} uploaded by {f.company}.")]
    if f.result.scale.source == "map":
        out.append(("Scale", "From the map position of the photo."))
    else:
        out.append(("Scale", "From known lengths entered on the picture."))
    if heights:
        words = f"{heights.get('attribution') or heights.get('provider')}, {_days(heights)}."
        out.append(("Roof heights", words))
    by_person = [s for s in f.outline.sections if s.pitch_source != "heights"]
    if not heights or len(by_person) == len(f.outline.sections):
        out.append(("Pitch", "Entered by a person."))
    elif by_person:
        words = f"From the heights; {len(by_person)} of {len(f.outline.sections)} by a person."
        out.append(("Pitch", words))
    else:
        out.append(("Pitch", "Calculated from the roof heights."))
    if f.automatic:
        out.append(("Checked", AUTOMATIC))
    else:
        words = f"Confirmed by {f.company} on {day(f.confirmed_at)}"
        out.append(("Checked", f"{words} (measurement version {f.measurement_version})."))
    count = sum(e.review == "estimated" for e in f.result.edges)
    if count:
        share = round((f.result.totals.estimated_share or 0) * 100)
        words = f"{count} of {len(f.result.edges)} edges, {share}% of the length. They could not "
        words += "be seen clearly. Lengths with a * include them. Measure them on site."
        out.append(("Estimated edges", words))
    if f.result.photo_quality and f.result.photo_quality.level == "poor":
        words = "The photo shows little detail. Use the numbers as a rough estimate."
        out.append(("Photo quality", words))
    out.append(("Please note", "Check all sizes on site before ordering material or signing."))
    return out


def roof_pdf(facts: ReportFacts) -> bytes:
    return Pages(facts).make()
