"""The PDF of a product beside the roof, made from the parts of the roof report."""

import math

from reportlab.lib.colors import HexColor, white

from app.reports.roof import BOLD, HEIGHT, MARGIN, PALE, SOFT, WIDTH, Pages, ReportFacts
from app.takeoffs import PRODUCTS
from app.takeoffs.common import FT, SQFT, Line

BLUE = HexColor("#1f5fbf")
SPOUT = HexColor("#c2361e")
WORDS = {
    "calculated": "Calculated",
    "proposed": "Proposed",
    "estimated": "Estimated",
    "unavailable": "Not available",
}


def amount(line: Line, units: str) -> str:
    if line.value is None:
        return "-"
    if line.unit == "m":
        return f"{line.value / FT:,.1f} ft" if units == "ft" else f"{line.value:,.2f} m"
    if line.unit == "m2":
        return f"{line.value / SQFT:,.0f} sq ft" if units == "ft" else f"{line.value:,.1f} m²"
    return f"{line.value:g}%" if line.unit == "pct" else f"{line.value:,.0f}"


class ProductPages(Pages):
    def __init__(self, facts: ReportFacts, product: str, result: dict) -> None:
        super().__init__(facts)
        self.product, self.title = product, PRODUCTS[product].title.upper()
        self.c.setTitle(
            f"{PRODUCTS[product].title} - {facts.address}".encode("cp1252", "replace").decode(
                "cp1252"
            )
        )
        self.lines = [Line.model_validate(x) for x in result.get("lines", [])]
        self.drawing, self.issues = result.get("drawing") or {}, result.get("issues") or []
        self.estimated = self.estimated or any(x.status == "estimated" for x in self.lines)

    def cover_numbers(self) -> list[tuple[str, str]]:
        return [(x.label, amount(x, self.f.units)) for x in self.lines if x.value is not None][:3]

    def steps(self) -> list:
        return [
            ("Drawing", self.siding_page if self.product == "siding" else self.drawing_page),
            ("Quantities", self.lines_page),
            ("How this was measured", self.how),
        ]

    def drawing_page(self, number: int) -> None:
        self.start("DRAWING", number)
        at = self.place(MARGIN + 20, 64, WIDTH - 2 * MARGIN - 40, HEIGHT - 170)
        self.c.setStrokeColor(HexColor("#b5b5b5"))
        self.c.setLineWidth(0.7)
        for e in self.f.result.edges:
            self.c.line(*at((e.a.x, e.a.y)), *at((e.b.x, e.b.y)))
        getattr(self, f"draw_{self.product}")(at)
        self.north(WIDTH - MARGIN - 14, HEIGHT - 110)
        self.end()

    def label(self, x, y, words) -> None:
        self.c.setFillColor(white)
        self.c.rect(x - 24, y - 4, 48, 12, stroke=0, fill=1)
        self.text(x, y, words, 9, BOLD, align="centre", room=46)

    def draw_gutter(self, at) -> None:
        self.c.setLineCap(1)
        for run in self.drawing.get("runs", []):
            self.c.setStrokeColor(BLUE)
            self.c.setLineWidth(3)
            path = self.c.beginPath()
            for i, point in enumerate(run["points"]):
                (path.lineTo if i else path.moveTo)(*at(point))
            self.c.drawPath(path)
            pairs = zip(run["points"], run["points"][1:], strict=False)
            a, b = max(pairs, key=lambda p: (p[1][0] - p[0][0]) ** 2 + (p[1][1] - p[0][1]) ** 2)
            (x0, y0), (x1, y1) = at(a), at(b)
            x, y = (x0 + x1) / 2, (y0 + y1) / 2
            # Beside the line, on the side away from the middle of the roof.
            mx, my = at(((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2))
            size = math.hypot(x1 - x0, y1 - y0) or 1
            nx, ny = -(y1 - y0) / size, (x1 - x0) / size
            if nx * (x - mx) + ny * (y - my) < 0:
                nx, ny = -nx, -ny
            self.label(x + nx * 28, y + ny * 13 - 3, f"Run {run['id']}")
        for spout in self.drawing.get("downspouts", []):
            x, y = at((spout["x"], spout["y"]))
            self.c.setFillColor(SPOUT)
            self.c.circle(x, y, 4.5, stroke=0, fill=1)
        self.c.setFillColor(SPOUT)
        self.c.circle(MARGIN + 5, 49, 4, stroke=0, fill=1)
        self.text(MARGIN + 14, 46, "Downspout", 9)

    def draw_fascia(self, at) -> None:
        self.c.setLineCap(1)
        colours = {"level": BLUE, "rake": SPOUT}
        for e in self.drawing.get("edges", []):
            self.c.setStrokeColor(colours[e["kind"]])
            self.c.setLineWidth(3)
            self.c.line(*at(e["a"]), *at(e["b"]))
        for i, (kind, words) in enumerate((("level", "Level border"), ("rake", "Rake"))):
            self.c.setFillColor(colours[kind])
            self.c.rect(MARGIN + 90 * i, 47, 12, 5, stroke=0, fill=1)
            self.text(MARGIN + 16 + 90 * i, 46, words, 9)

    def draw_commercial(self, at) -> None:
        c = self.c
        levels = self.drawing.get("levels", [])
        for i, level in enumerate(levels):
            grey = 0.95 - 0.3 * i / max(len(levels), 1)
            c.setFillColorRGB(grey, grey, grey)
            for section in level["sections"]:
                points = self.shapes[section].exterior.coords[:-1]
                c.drawPath(self.outline_path(points, at), stroke=0, fill=1)
        c.setStrokeColor(HexColor("#999999"))
        c.setLineWidth(0.6)
        for e in self.f.result.edges:
            c.line(*at((e.a.x, e.a.y)), *at((e.b.x, e.b.y)))
        ends = {e.key: e for e in self.f.result.edges}
        c.setStrokeColor(BLUE)
        c.setLineWidth(3)
        for wall in self.drawing.get("parapets", []):
            e = ends[wall["edge"]]
            c.line(*at((e.a.x, e.a.y)), *at((e.b.x, e.b.y)))
        c.setLineWidth(1)
        c.setStrokeColor(SPOUT)
        for thing in self.drawing.get("objects", []):
            c.setFillColor(HexColor("#f3d3cc"))
            c.drawPath(self.outline_path(thing["points"], at), stroke=1, fill=1)
        c.setStrokeColor(HexColor("#222222"))
        for fall in self.drawing.get("falls", []):
            x, y = at((fall["x"], fall["y"]))
            words = f"{fall['fall_in_per_ft']:.2g} in/ft"
            if fall["bearing_deg"] is not None:
                a = math.radians(fall["bearing_deg"])
                dx, dy = math.sin(a), math.cos(a)
                c.line(x - 9 * dx, y - 9 * dy, x + 9 * dx, y + 9 * dy)
                for turn in (150, -150):
                    b = a + math.radians(turn)
                    tip = x + 9 * dx, y + 9 * dy
                    c.line(*tip, tip[0] + 5 * math.sin(b), tip[1] + 5 * math.cos(b))
            if len(self.drawing["falls"]) <= 60:
                self.text(x, y - 21, words, 7, align="centre")
        c.setFillColor(HexColor("#0a7d4f"))
        for drain in self.drawing.get("drains", []):
            c.circle(*at((drain["x"], drain["y"])), 3.5, stroke=0, fill=1)
        x = MARGIN
        for words, colour in (("Parapet", BLUE), ("Object", SPOUT), ("Drain", HexColor("#0a7d4f"))):
            c.setFillColor(colour)
            c.rect(x, 47, 12, 5, stroke=0, fill=1)
            self.text(x + 16, 46, words, 9)
            x += 75
        self.text(x, 46, "Every level has its own shade. Arrows show the fall.", 9)

    def siding_page(self, number: int) -> None:
        """Four simple walls, all at one scale."""
        self.start("DRAWING", number)
        sides = self.drawing.get("sides", [])
        wide, high = (WIDTH - 2 * MARGIN - 30) / 2, 175
        most = max((w["x1"] for s in sides for w in s["walls"]), default=1)
        top = max((max(w["left"], w["right"]) for s in sides for w in s["walls"]), default=1)
        k = min(wide / most, high / top)
        for i, side in enumerate(sides):
            left = MARGIN + (wide + 30) * (i % 2)
            ground = HEIGHT - 290 - 230 * (i // 2)
            name = side["side"]
            name = name.capitalize() if len(name) > 1 else f"Side {name}"
            unit = "sq ft" if self.f.units == "ft" else "m²"
            each = SQFT if self.f.units == "ft" else 1
            net = side["gross_m2"] - side["openings_m2"]
            words = f"{name}: {net / each:,.0f} {unit} without openings"
            if side["openings_m2"]:
                words += f" (openings {side['openings_m2'] / each:,.0f})"
            self.text(left, ground - 16, words, 10, BOLD, room=wide)
            for wall in side["walls"]:
                spots = [
                    (wall["x0"], wall["bottom"]), (wall["x1"], wall["bottom"]),
                    (wall["x1"], wall["right"]), (wall["x0"], wall["left"]),
                ]  # fmt: skip
                self.c.setFillColor(PALE)
                self.c.setStrokeColor(BLUE)
                self.c.setLineWidth(1)
                path = self.outline_path(
                    spots, lambda p, left=left, ground=ground: (left + k * p[0], ground + k * p[1])
                )
                self.c.drawPath(path, stroke=1, fill=1)
        words = (
            "Seen from outside. Walls are placed under the edge of the roof, so all are estimates."
        )
        self.text(MARGIN, 42, words, 8, colour=SOFT)
        self.end()

    def lines_page(self, number: int) -> None:
        """Every value with its state in words, on as many pages as needed."""
        rows = list(self.lines)
        first = True
        while rows or first:
            first = False
            self.start("QUANTITIES", number)
            y = HEIGHT - 84
            while rows and y > 96:
                line = rows.pop(0)
                self.c.setFillColor(PALE)
                self.c.rect(MARGIN, y - 26, WIDTH - 2 * MARGIN, 25, stroke=0, fill=1)
                self.text(MARGIN + 8, y - 17, line.label, 10, BOLD, room=175)
                self.text(MARGIN + 285, y - 17, amount(line, self.f.units), 11, BOLD, align="right")
                self.text(MARGIN + 300, y - 17, WORDS[line.status], 9)
                self.text(
                    MARGIN + 375, y - 17, line.how, 8.5, colour=SOFT, room=WIDTH - 2 * MARGIN - 383
                )
                y -= 29
            if not rows:
                for issue in self.issues:
                    if y < 60:
                        self.end()
                        self.start("QUANTITIES", number)
                        y = HEIGHT - 84
                    y = self.wrapped(
                        MARGIN + 8, y - 14, f"Check: {issue['message']}", WIDTH - 2 * MARGIN - 16, 9
                    )
            self.end()


def product_pdf(facts: ReportFacts, product: str, result: dict) -> bytes:
    return ProductPages(facts, product, result).make()
