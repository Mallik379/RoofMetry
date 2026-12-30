"""Commercial roofs: levels, low slopes, parapets, rooftop objects and membrane (API-22)."""

import math

from pydantic import Field
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from app.engine.edges import downhill
from app.shape3d import STEPS
from app.takeoffs.common import Line, Options, Roof, TakeoffIssue, TakeoffResult, warning

LOW_PITCH12 = 2.0
LITTLE_FALL = 0.25  # inches per foot, which is the same number as the pitch in 12
ONE_LEVEL_M = 0.3
WALL_ALONG = 0.60  # share of a border that must show a wall
WALL_NEAR_M = 0.75
MUCH_COVERED = 0.25


class Parapet(Options):
    edge: str = Field(min_length=3, max_length=200)
    height_m: float = Field(gt=0, le=5)


class RoofObject(Options):
    points: list[tuple[float, float]] = Field(min_length=3, max_length=60)  # pixels
    height_m: float | None = Field(default=None, ge=0, le=20)
    label: str = Field(default="", max_length=60)


class Drain(Options):
    x: float
    y: float


class LevelHeight(Options):
    section: str = Field(min_length=1, max_length=200)  # any section of the level
    height_m: float = Field(gt=0, le=500)


class CommercialOptions(Options):
    waste_pct: float = Field(default=10, ge=0, le=100)
    curb_height_m: float = Field(default=0.2, ge=0, le=2)
    # None: the app proposes them from the heights. A list is what a person decided.
    parapets: list[Parapet] | None = Field(default=None, max_length=2000)
    objects: list[RoofObject] | None = Field(default=None, max_length=1000)
    drains: list[Drain] = Field(default=[], max_length=1000)
    level_heights: list[LevelHeight] = Field(default=[], max_length=300)


def _levels(roof: Roof) -> list[list[str]]:
    """Sections that touch at one height."""
    near: dict[str, set[str]] = {s.id: set() for s in roof.outline.sections}
    for e in roof.result.edges:
        if len(e.sections) != 2 or e.type in STEPS:
            continue
        one, two = e.sections
        middle = ((e.a.x + e.b.x) / 2, (e.a.y + e.b.y) / 2)
        high = [roof.above_ground(s, middle) for s in (one, two)]
        if None in high or abs(high[0] - high[1]) <= ONE_LEVEL_M:
            near[one].add(two)
            near[two].add(one)
    out, seen = [], set()
    for first in near:
        if first in seen:
            continue
        group, open_ = [], [first]
        while open_:
            here = open_.pop()
            if here not in seen:
                seen.add(here)
                group.append(here)
                open_ += near[here]
        out.append(group)
    return out


def _proposed_parapets(roof: Roof) -> list[Parapet]:
    rim = [(x, y, h) for x, y, h in (roof.heights.get("above") or {}).get("rim", [])]
    if not rim or roof.grid is None:
        return []
    x, y = roof.grid.metres_to_pixel([r[0] for r in rim], [r[1] for r in rim])
    dx, dy = roof.shift_px
    spots = [Point(a + dx, b + dy) for a, b in zip(x, y, strict=True)]
    tree = STRtree(spots)
    out = []
    for e in roof.result.edges:
        if len(e.sections) != 1:
            continue
        line = LineString([(e.a.x, e.a.y), (e.b.x, e.b.y)])
        steps = max(4, math.ceil(line.length * roof.m / 0.5))
        seen, found = 0, []
        for i in range(steps):
            here = line.interpolate((i + 0.5) / steps, normalized=True)
            hits = tree.query(here, predicate="dwithin", distance=WALL_NEAR_M / roof.m)
            if len(hits):
                seen += 1
                found += [rim[k][2] for k in hits]
        if seen / steps >= WALL_ALONG:
            found.sort()
            high = found[len(found) // 2]
            out.append(Parapet(edge=e.key, height_m=round(high, 2)))
    return out


def _proposed_objects(roof: Roof) -> list[RoofObject]:
    if roof.grid is None:
        return []
    dx, dy = roof.shift_px
    out = []
    for o in (roof.heights.get("above") or {}).get("objects", []):
        x, y = roof.grid.metres_to_pixel([c[0] for c in o["corners"]], [c[1] for c in o["corners"]])
        points = [(round(float(a) + dx, 2), round(float(b) + dy, 2)) for a, b in zip(x, y)]
        out.append(RoofObject(points=points, height_m=o["height_m"]))
    return out


def commercial_takeoff(roof: Roof, options: CommercialOptions) -> TakeoffResult:
    issues: list[TakeoffIssue] = []
    result = {s.id: s for s in roof.result.sections}
    low = {i for i, s in result.items() if (s.pitch12 or 0) < LOW_PITCH12}
    low_area = sum(result[i].area_m2 or 0 for i in low)
    has_heights = roof.heights.get("above") is not None

    falls = []
    for s in roof.outline.sections:
        if s.id not in low:
            continue
        fall = s.pitch12 or 0
        down = downhill(roof.outline, s, roof.shapes[s.id]) if fall > 0 else None
        middle = roof.shapes[s.id].representative_point()
        falls.append(
            {
                "section": s.id,
                "label": roof.names[s.id],
                "fall_in_per_ft": round(fall, 3),
                # 0 is up on the picture; on a photo found by address that is north.
                "bearing_deg": None
                if down is None
                else round(math.degrees(math.atan2(down[0], -down[1])) % 360, 1),
                "little_fall": fall < LITTLE_FALL,
                "x": middle.x,
                "y": middle.y,
            }
        )
    little = sum(result[f["section"]].area_m2 or 0 for f in falls if f["little_fall"])

    typed = {t.section: t.height_m for t in options.level_heights}
    levels = []
    for i, group in enumerate(_levels(roof), 1):
        own = next((typed[s] for s in group if s in typed), None)
        # At the middle of each section, weighted by its size.
        seen = []
        for s in group:
            c = roof.shapes[s].centroid
            high = roof.above_ground(s, (c.x, c.y))
            if high is not None:
                seen.append((high, result[s].plan_area_m2 or 0))
        size = sum(w for _, w in seen)
        known = sum(h * w for h, w in seen) / size if size else None
        high = own if own is not None else known
        levels.append(
            {
                "id": i,
                "sections": group,
                "area_m2": round(sum(result[s].area_m2 or 0 for s in group), 3),
                "height_m": None if high is None else round(high, 2),
                "height_from": None if high is None else "person" if own is not None else "heights",
            }
        )

    # Parapets and objects: the app's proposal, or what a person decided.
    lengths = {e.key: e for e in roof.result.edges}
    walls = options.parapets if options.parapets is not None else _proposed_parapets(roof)
    walls = list({w.edge: w for w in walls}.values())  # one wall per border
    kept = [w for w in walls if w.edge in lengths]
    if len(kept) < len(walls):
        issues.append(
            warning(
                "parapet_lost",
                f"{len(walls) - len(kept)} parapet(s) stood on a border that is gone. Mark "
                "them again.",
            )
        )
    along = sum(lengths[w.edge].length_m or 0 for w in kept)
    wall_area = sum((lengths[w.edge].length_m or 0) * w.height_m for w in kept)

    things = options.objects if options.objects is not None else _proposed_objects(roof)
    whole_roof = unary_union([s.buffer(0) for s in roof.shapes.values()])
    shapes, objects, outside = [], [], 0
    for thing in things:
        shape = Polygon(thing.points).buffer(0)
        if shape.is_empty or not shape.intersects(whole_roof):
            outside += 1
            continue
        shapes.append(shape)
        objects.append(
            {
                "id": len(objects) + 1,
                "points": [list(p) for p in thing.points],
                "height_m": thing.height_m,
                "label": thing.label,
                "area_m2": round(shape.area * roof.m**2, 3),
            }
        )
    if outside:
        issues.append(
            warning("object_lost", f"{outside} object(s) do not stand on the roof any more.")
        )
    round_them = sum(s.length for s in shapes) * roof.m
    covered = unary_union(shapes).intersection(whole_roof).area if shapes else 0.0
    if covered > MUCH_COVERED * whole_roof.area:
        issues.append(
            TakeoffIssue(
                level="info",
                code="many_objects",
                message=f"Objects cover {covered / whole_roof.area:.0%} of the roof. Check them "
                "on the photo.",
            )
        )
    curbs = round_them * options.curb_height_m
    factor = 1 + options.waste_pct / 100
    membrane = (low_area + wall_area + curbs) * factor

    guessed = any(e.review == "estimated" for e in roof.result.edges)
    sure = "estimated" if guessed else "calculated"
    by_app = "Read from the roof heights. Confirm, remove or draw them on the photo."
    draw_them = "Without roof heights they are not proposed. Mark them on the photo."

    def line(key, label, value, unit, status, how) -> Line:
        value = None if status == "unavailable" else round(value, 3)
        return Line(key=key, label=label, value=value, unit=unit, status=status, how=how)

    def of(chosen) -> tuple[str, str]:
        if chosen is not None:
            return sure, "As a person marked them."
        return ("proposed", by_app) if has_heights else ("unavailable", draw_them)

    wall_state, wall_how = of(options.parapets)
    thing_state, thing_how = of(options.objects)
    no_low = "This roof has no part under 2 in 12."
    parts = ["low-slope area"]
    if wall_state != "unavailable":
        parts.append("parapets")
    if thing_state != "unavailable":
        parts.append("curbs round the objects")
    how = f"{', '.join(parts).capitalize()}, with {options.waste_pct:g}% waste."
    if "unavailable" in (wall_state, thing_state):
        how += " Parapets or objects are not marked yet."
        membrane_state = "estimated"
    else:
        membrane_state = "proposed" if "proposed" in (wall_state, thing_state) else sure
    lines = [
        line(
            "field",
            "Low-slope area",
            low_area,
            "m2",
            sure,
            "All parts under 2 in 12." if low else no_low,
        ),
        line(
            "little_fall",
            "Of that under 1/4 inch per foot",
            little,
            "m2",
            sure,
            "Water may stand here.",
        ),
        line("parapet_length", "Parapets", along, "m", wall_state, wall_how),
        line("parapet_area", "Parapet walls", wall_area, "m2", wall_state, wall_how),
        line("objects", "Rooftop objects", len(objects), "count", thing_state, thing_how),
        line(
            "curbs",
            "Curbs round the objects",
            curbs,
            "m2",
            thing_state,
            f"{options.curb_height_m:g} m ({options.curb_height_m / 0.0254:.0f} in) high.",
        ),
        line(
            "membrane",
            "Membrane",
            membrane,
            "m2",
            membrane_state if low else "unavailable",
            how if low else no_low,
        ),
        line(
            "drains",
            "Drains",
            len(options.drains),
            "count",
            sure if options.drains else "unavailable",
            "As a person marked them."
            if options.drains
            else "No free source shows drains. Mark them on the photo.",
        ),
    ]
    for level in levels:
        label = f"Level {level['id']}"
        lines.append(
            line(f"level_{level['id']}_area", label, level["area_m2"], "m2", sure,
                 f"{len(level['sections'])} section(s) that touch.")
        )  # fmt: skip
        known = level["height_m"] is not None
        lines.append(
            line(
                f"level_{level['id']}_height",
                f"{label}, height",
                level["height_m"] or 0,
                "m",
                "estimated" if known else "unavailable",
                "Above the ground, in the middle."
                if known
                else "Enter the height of this level to get it.",
            )
        )
    drawing = {
        "levels": levels,
        "falls": falls,
        "parapets": [w.model_dump() for w in kept],
        "objects": objects,
        "drains": [d.model_dump() for d in options.drains],
    }
    return TakeoffResult(lines=lines, drawing=drawing, issues=issues)
