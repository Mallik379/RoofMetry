"""Gutters: runs along the eaves, their corners and end caps, and downspouts (API-20)."""

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from pydantic import Field
from shapely.geometry import Point

from app.engine.contract import EdgeResult
from app.engine.edges import downhill
from app.takeoffs.common import FT, SQFT, Line, Options, Roof, TakeoffResult, warning, whole

CORNER_DEG = 15.0  # a smaller turn is still one straight gutter
MOST_SLOPE = 0.15
STEP_M = 0.3  # eaves that meet on the photo but not in height are two runs
OPENING_SQIN = {"2x3": 6, "3x4": 12}
ROOF_FACTOR = ((3.5, 1.0), (5.5, 1.05), (8.5, 1.1), (11.5, 1.2))  # below this pitch
STEEPEST_FACTOR = 1.3


class Downspout(Options):
    edge: str = Field(min_length=3, max_length=200)  # the key of the eave it hangs on
    t: float = Field(ge=0, le=1)  # 0 is the corner named first in the key, 1 the other


class GutterOptions(Options):
    ft_per_downspout: float = Field(default=40, ge=10, le=80)
    rainfall_in_per_hr: float | None = Field(default=None, gt=0, le=30)
    downspout: Literal["2x3", "3x4"] = "2x3"
    # None: the app proposes them. A list: a person placed them, and the app keeps to it.
    downspouts: list[Downspout] | None = Field(default=None, max_length=500)


@dataclass
class Run:
    edges: list[EdgeResult]
    corners: list[str]  # in order; the first is repeated at the end of a closed run
    inside: int = 0
    outside: int = 0

    @property
    def closed(self) -> bool:
        return len(self.corners) > 2 and self.corners[0] == self.corners[-1]

    @property
    def length(self) -> float:
        return sum(e.length_m or 0 for e in self.edges)


def runs_of(roof: Roof) -> list[Run]:
    """Eaves that meet, joined. Where three or more meet, no two of them belong together."""
    eaves = [e for e in roof.result.edges if e.type == "eave"]
    meet: dict[str, list[EdgeResult]] = defaultdict(list)
    for e in eaves:
        for corner in e.key.split("|"):
            meet[corner].append(e)

    def height(e: EdgeResult, corner: str) -> float:
        known = roof.corner_z
        return known.get((e.sections[0], corner), 0.0) if known else 0.0

    def next_one(e: EdgeResult, corner: str) -> EdgeResult | None:
        here = meet[corner]
        if len(here) != 2:
            return None
        other = here[0] if here[1] is e else here[1]
        return other if abs(height(e, corner) - height(other, corner)) <= STEP_M else None

    def far(e: EdgeResult, corner: str) -> str:
        one, two = e.key.split("|")
        return two if corner == one else one

    out, used = [], set()
    # First the runs that have an end, each from its end; what is left goes round.
    starts = [(e, c) for e in eaves for c in e.key.split("|") if next_one(e, c) is None] + [
        (e, e.key.split("|")[0]) for e in eaves
    ]
    for edge, corner in starts:
        if edge.key in used:
            continue
        run = Run([], [corner])
        here: EdgeResult | None = edge
        while here is not None and here.key not in used:
            used.add(here.key)
            run.edges.append(here)
            corner = far(here, corner)
            run.corners.append(corner)
            here = next_one(here, corner)
        _turns(roof, run)
        out.append(run)
    return out


def _turns(roof: Roof, run: Run) -> None:
    pairs = list(zip(range(len(run.edges)), range(1, len(run.edges)), strict=False))
    if run.closed:
        pairs.append((len(run.edges) - 1, 0))
    for i, k in pairs:
        a, b, c = (roof.at[x] for x in (run.corners[i], run.corners[i + 1], run.corners[k + 1]))
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        cross = u[0] * v[1] - u[1] * v[0]
        turn = math.degrees(math.atan2(cross, u[0] * v[0] + u[1] * v[1]))
        if abs(turn) <= CORNER_DEG:
            continue
        # On which side of this eave does the roof lie? Turning towards it is an outside
        # corner of the house.
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        size = math.hypot(*u)
        step = min(1.0, size / 100)
        left = (middle[0] - u[1] / size * step, middle[1] + u[0] / size * step)
        roof_left = _inside(roof, run.edges[i].sections[0], left)
        if (turn > 0) == roof_left:
            run.outside += 1
        else:
            run.inside += 1


def _inside(roof: Roof, section: str, spot: tuple[float, float]) -> bool:
    return roof.shapes[section].buffer(1e-6).contains(Point(spot))


def _factor(pitch12: float) -> float:
    return next((f for below, f in ROOF_FACTOR if pitch12 < below), STEEPEST_FACTOR)


def drained(roof: Roof, runs: list[Run]) -> tuple[list[float], list[str]]:
    """Square metres of flat area each run takes, with the factor for the pitch, and the
    names of sections whose water reaches no gutter. A section without an eave of its own
    gives its water to the neighbour it runs down to."""
    result = {s.id: s for s in roof.result.sections}
    given = {s.id: s for s in roof.outline.sections}
    own: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for i, run in enumerate(runs):
        for e in run.edges:
            own[e.sections[0]].append((i, e.length_m or 0))
    lower: dict[str, str] = {}
    for section_id, section in given.items():
        down = downhill(roof.outline, section, roof.shapes[section_id])
        if section_id in own or down is None:
            continue
        middle = roof.shapes[section_id].centroid
        best = 0.0
        for e in roof.result.edges:
            if section_id not in e.sections or len(e.sections) != 2:
                continue
            away = ((e.a.x + e.b.x) / 2 - middle.x, (e.a.y + e.b.y) / 2 - middle.y)
            falls = away[0] * down[0] + away[1] * down[1]
            if falls > best:
                best = falls
                lower[section_id] = next(s for s in e.sections if s != section_id)
    area, lost = [0.0] * len(runs), []
    for section_id, r in result.items():
        here, seen = section_id, set()
        while here not in own and here in lower and here not in seen:
            seen.add(here)
            here = lower[here]
        shares = own.get(here)
        whole_length = sum(length for _, length in shares or ())
        if not whole_length:
            lost.append(roof.names[section_id])
            continue
        for i, length in shares:
            part = (r.plan_area_m2 or 0) * _factor(r.pitch12 or 0) * length / whole_length
            area[i] += part
    return area, lost


def _place(roof: Roof, run: Run, count: int) -> list[Downspout]:
    """Evenly along the run: at both ends of an open one, all round a closed one."""
    total = run.length
    if run.closed:
        spots = [total * i / count for i in range(count)]
    elif count == 1:
        spots = [0.0]
    else:
        spots = [total * i / (count - 1) for i in range(count)]
    out = []
    for spot in spots:
        before = 0.0
        for i, e in enumerate(run.edges):
            length = e.length_m or 0
            if spot <= before + length + 1e-9 or i == len(run.edges) - 1:
                t = min(1.0, (spot - before) / length) if length else 0.0
                if run.corners[i] != e.key.split("|")[0]:
                    t = 1 - t
                out.append(Downspout(edge=e.key, t=round(max(0.0, t), 4)))
                break
            before += length
    return out


def gutter_takeoff(roof: Roof, options: GutterOptions) -> TakeoffResult:
    runs = runs_of(roof)
    if not runs:
        nothing = "The roof has no eaves. Set the type of the borders where gutters hang."
        return TakeoffResult(
            lines=[
                Line(key=k, label=n, value=None, unit=u, status="unavailable", how=nothing)
                for k, n, u in (("length", "Gutter", "m"), ("downspouts", "Downspouts", "count"))
            ],
            issues=[warning("no_eaves", nothing)],
        )
    issues = []
    for run in runs:
        for e in run.edges:
            plan = e.plan_length_m or 0
            rise = math.sqrt(max((e.length_m or 0) ** 2 - plan**2, 0))
            if plan and rise / plan > MOST_SLOPE:
                of = roof.names[e.sections[0]]
                issues.append(
                    warning(
                        "eave_slopes",
                        f"An eave of section {of} rises {rise / plan:.0%}. A gutter needs a "
                        "level edge. Check its type and the pitch.",
                    )
                )

    areas, lost = drained(roof, runs)
    if lost and options.rainfall_in_per_hr:
        issues.append(
            warning(
                "water_without_gutter",
                f"The water of section {', '.join(lost)} reaches no gutter in this drawing. It "
                "is not counted.",
            )
        )
    by_length = [max(1, whole(run.length / FT / options.ft_per_downspout)) for run in runs]
    needed, rules = list(by_length), ["length"] * len(runs)
    if options.rainfall_in_per_hr:
        each = OPENING_SQIN[options.downspout] * 1200 / options.rainfall_in_per_hr  # sq ft
        for i, area in enumerate(areas):
            by_rain = whole(area / SQFT / each)
            if by_rain > needed[i]:
                needed[i], rules[i] = by_rain, "rainfall"

    if options.downspouts is None:
        placed = [d for run, n in zip(runs, needed, strict=True) for d in _place(roof, run, n)]
    else:
        placed = options.downspouts
    on = {e.key: (i, e) for i, run in enumerate(runs) for e in run.edges}
    kept = [d for d in placed if d.edge in on]
    if len(kept) < len(placed):
        issues.append(
            warning(
                "downspout_lost",
                f"{len(placed) - len(kept)} downspout(s) hung on an eave that is gone. Place "
                "them again.",
            )
        )
    have = [0] * len(runs)
    spots = []
    for i, d in enumerate(kept, 1):
        run, e = on[d.edge]
        have[run] += 1
        a, b = (roof.at[c] for c in e.key.split("|"))
        x, y = (a[k] + (b[k] - a[k]) * d.t for k in (0, 1))
        spots.append({"id": f"d{i}", "run": run + 1, "edge": d.edge, "t": d.t, "x": x, "y": y})
    if options.downspouts is not None:
        for i, (has, need) in enumerate(zip(have, needed, strict=True), 1):
            if has < need:
                issues.append(
                    warning(
                        "few_downspouts",
                        f"Run {i} has {has} downspout(s). The rule for {_rule(rules[i - 1])} "
                        f"asks for {need}.",
                    )
                )

    guessed = any(e.review == "estimated" for run in runs for e in run.edges)
    status = "estimated" if guessed else "calculated"
    note = " Some eaves are estimated." if guessed else ""

    def count(key: str, label: str, value: int, how: str) -> Line:
        return Line(key=key, label=label, value=value, unit="count", status=status, how=how)

    if options.downspouts is None:
        rule = _rule("rainfall" if "rainfall" in rules else "length")
        how = f"One per {options.ft_per_downspout:g} ft and at least one per run."
        if options.rainfall_in_per_hr:
            how = (
                f"At {options.rainfall_in_per_hr:g} in/hr with {options.downspout} in downspouts, "
                f"{rule} decides."
            )
        spouts = Line(
            key="downspouts",
            label="Downspouts",
            value=len(kept),
            unit="count",
            status="proposed",
            how=how,
        )
    else:
        how = f"Placed by a person. The rules ask for {sum(needed)}."
        spouts = Line(
            key="downspouts",
            label="Downspouts",
            value=len(kept),
            unit="count",
            status="calculated",
            how=how,
        )
    total = sum(run.length for run in runs)
    ends = sum(0 if run.closed else 2 for run in runs)
    lines = [
        Line(
            key="length",
            label="Gutter",
            value=round(total, 3),
            unit="m",
            status=status,
            how=f"All eaves, in {len(runs)} run(s).{note}",
        ),
        *(
            Line(
                key=f"run_{i}",
                label=f"Run {i}",
                value=round(run.length, 3),
                unit="m",
                status=status,
                how="Goes all the way round." if run.closed else "From end to end.",
            )
            for i, run in enumerate(runs, 1)
        ),
        count(
            "outside_corners",
            "Outside corners",
            sum(r.outside for r in runs),
            f"Turns of more than {CORNER_DEG:g} degrees round the house.",
        ),
        count(
            "inside_corners",
            "Inside corners",
            sum(r.inside for r in runs),
            f"Turns of more than {CORNER_DEG:g} degrees into the house.",
        ),
        count("end_caps", "End caps", ends, "Two for every run that has ends."),
        spouts,
    ]
    drawing = {
        "runs": [
            {
                "id": i,
                "edges": [e.key for e in run.edges],
                "points": [list(roof.at[c]) for c in run.corners],
                "closed": run.closed,
                "length_m": round(run.length, 3),
                "inside": run.inside,
                "outside": run.outside,
                "drained_m2": round(areas[i - 1], 2),
                "needed": needed[i - 1],
                "rule": rules[i - 1],
            }
            for i, run in enumerate(runs, 1)
        ],
        "downspouts": spots,
    }
    return TakeoffResult(lines=lines, drawing=drawing, issues=issues)


def _rule(name: str) -> str:
    return "the rainfall" if name == "rainfall" else "the length"
