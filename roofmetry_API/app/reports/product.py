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
            ("Drawing", self.drawing_page),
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
