"""One PDF for several buildings: totals, a line per building, then a page per building."""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

from reportlab.lib.colors import HexColor

from app.fonts import BOLD, NORMAL
from app.reports.roof import (
    AUTOMATIC,
    HEIGHT,
    MARGIN,
    PALE,
    SOFT,
    WIDTH,
    Pages,
    ReportFacts,
    area_number,
    how_measured,
    pitches,
    squares,
    summary,
    total_length,
)

SHOWN = (
    ("Ridges", ("ridge",)),
    ("Hips", ("hip",)),
    ("Valleys", ("valley",)),
    ("Eaves", ("eave",)),
    ("Rakes", ("rake",)),
)
ROWS = 17


@dataclass(frozen=True)
class Building:
    label: str
    load: Callable[[], ReportFacts]  # only when its page is drawn: photos are large


@dataclass(frozen=True)
class Line:
    label: str
    area_m2: float
    pitch: str
    lengths: tuple[float, ...]
    estimated: bool
    automatic: bool = False


def line_of(label: str, facts: ReportFacts) -> Line:
    totals = facts.result.totals
    lengths = tuple(
        sum(totals.lengths[k].length_m for k in kinds if k in totals.lengths) for _, kinds in SHOWN
    )
    estimated = any(e.review == "estimated" for e in facts.result.edges)
    pitch = pitches(facts.result.sections)
    return Line(label, totals.area_m2 or 0.0, pitch, lengths, estimated, facts.automatic)


class GroupPages(Pages):
    title = "BUILDINGS REPORT"

    def __init__(self, facts, lines, missing, buildings) -> None:
        super().__init__(facts)
        self.lines, self.missing, self.buildings = lines, missing, buildings
        self.estimated = any(x.estimated for x in lines)

    def mark(self) -> str:
        count = sum(x.automatic for x in self.lines)
        if count == len(self.lines) and count:
            return AUTOMATIC
        return f"{count} of {len(self.lines)} buildings: {AUTOMATIC.lower()}" if count else ""

    def cover_numbers(self) -> list[tuple[str, str]]:
        total = sum(x.area_m2 for x in self.lines)
        unit = "sq ft" if self.f.units == "ft" else "m²"
        count = len(self.lines) + len(self.missing)
        return [
            ("Total roof area", f"{area_number(total, self.f.units)} {unit}"),
            ("Squares", squares(total)),
            ("Buildings", f"{len(self.lines)} of {count}"),
        ]

    def contents(self) -> list[str]:
        """As many as fit on the cover; the overview names them all."""
        names = ["All buildings"]
        room = 12 - len(names)
        if self.overviews() > 1 or len(self.buildings) > room:
            return names
        return names + [b.label for b in self.buildings]

    def overviews(self) -> int:
        return math.ceil((len(self.lines) + 1) / ROWS)

    def steps(self) -> list:
        return [("All buildings", self.overview)]

    def overview(self, _: int) -> None:
        units, left = self.f.units, MARGIN
        length = "ft" if units == "ft" else "m"
        area = "sq ft" if units == "ft" else "m²"
        heads = ["Page", f"Area ({area})", "Squares", "Pitch"]
        heads += [f"{name} ({length})" for name, _ in SHOWN]
        first = 170
        col = (WIDTH - 2 * MARGIN - first) / len(heads)
        total = Line(
            "Total", sum(x.area_m2 for x in self.lines), "",
            tuple(map(sum, zip(*(x.lengths for x in self.lines), strict=True))), False,
        )  # fmt: skip
        rows = [*enumerate(self.lines), (None, total)]
        pages = self.overviews()
        for page in range(pages):
            self.start("ALL BUILDINGS", page + 1)
            y = HEIGHT - 84
            self.text(left + 8, y, "Building", 9.5, BOLD, self.brand)
            for i, head in enumerate(heads):
                x = left + first + col * (i + 0.5)
                self.text(x, y, head, 9.5, BOLD, self.brand, "centre", room=col - 4)
            y -= 9
            for k, (at, row) in enumerate(rows[page * ROWS : (page + 1) * ROWS]):
                y -= 22
                if k % 2 == 0:
                    self.c.setFillColor(PALE)
                    self.c.rect(left, y, WIDTH - 2 * MARGIN, 22, stroke=0, fill=1)
                star = "*" if row.estimated else ""
                self.text(left + 8, y + 7, row.label + star, 10, BOLD, room=first - 12)
                cells = ["" if at is None else str(pages + at + 1)]
                cells += [area_number(row.area_m2, units), squares(row.area_m2), row.pitch]
                cells += [total_length(v, units) for v in row.lengths]
                font = BOLD if at is None else NORMAL
                for i, cell in enumerate(cells):
                    x = left + first + col * (i + 0.5)
                    self.text(x, y + 7, cell, 10, font, align="centre", room=col - 6)
            if page == pages - 1:
                self.missing_part(y - 24)
            self.end()

    def missing_part(self, y: float) -> None:
        if not self.missing:
            return
        room = WIDTH - 2 * MARGIN
        red = HexColor("#a03000")
        words = "Not in this report and not in the totals:"
        if y < 60 + 13 * len(self.missing):
            # A page of its own when they do not fit below the table.
            self.end()
            self.start("MISSING BUILDINGS", self.overviews())
            y = HEIGHT - 90
        self.text(MARGIN + 8, y, words, 10, BOLD, red)
        for i, (label, why) in enumerate(self.missing):
            y -= 13
            if y < 48:
                left = len(self.missing) - i
                self.text(MARGIN + 8, 40, f"and {left} more", 9)
                break
            self.text(MARGIN + 8, y, f"{label}: {why}", 9.5, room=room)

    def make(self) -> bytes:
        self.cover()
        self.overview(1)
        for i, building in enumerate(self.buildings):
            facts = replace(building.load(), version=self.f.version, made_at=self.f.made_at)
            BuildingPage(facts, self.c, building.label).draw(self.overviews() + i + 1)
        self.c.save()
        return self.file.getvalue()


class BuildingPage(Pages):
    sharpness = 900

    def __init__(self, facts, canvas, label: str) -> None:
        super().__init__(facts, canvas)
        self.label = label

    def draw(self, number: int) -> None:
        self.start(self.label.upper(), number)
        wide = 330
        at = self.place(MARGIN + 6, 230, wide - 12, HEIGHT - 310)
        self.edges(at)
        units = self.f.units
        self.in_sections(at, lambda s: area_number(s.area_m2 or 0, units))
        self.north(MARGIN + wide - 4, HEIGHT - 100)
        image, _, _, _, (w, h) = self.photo_part(wide, 165)
        self.c.drawImage(image, MARGIN + (wide - w) / 2, 50, w, h)
        credit = (self.f.source.get("photo") or {}).get("attribution")
        if credit:
            self.text(MARGIN, 40, f"Photo: {credit}", 7, colour=SOFT, room=wide)

        x, room = MARGIN + wide + 24, WIDTH - 2 * MARGIN - wide - 24
        y = HEIGHT - 82
        for i, (name, _, cells) in enumerate(summary(self.f)[1]):
            y -= 19
            if i % 2 == 0:
                self.c.setFillColor(PALE)
                self.c.rect(x, y, room, 19, stroke=0, fill=1)
            self.text(x + 8, y + 6, name, 9.5, BOLD, room=room - 120)
            self.text(x + room - 8, y + 6, cells[0], 9.5, BOLD, align="right", room=110)
        y -= 18
        for title, words in how_measured(self.f):
            if y < 60 or title == "Please note":
                break
            y = self.wrapped(x, y, f"{title}: {words}", room, 8, SOFT, 10) - 2
        self.end()


def group_pdf(
    facts: ReportFacts,
    lines: list[Line],
    missing: list[tuple[str, str]],
    buildings: list[Building],
) -> bytes:
    """`facts` are those of the first building, with the name and place of the whole job."""
    return GroupPages(facts, lines, missing, buildings).make()
