"""Edges of the drawn roof (API-5): collect, measure and type them.

All geometry is in pixels of the working image; lengths are turned into metres with
the scale at the end. Rules and limits follow 02-backend-api.md, API-5.
"""

import math
from dataclasses import dataclass, field
from itertools import combinations, pairwise

import numpy as np
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry import Polygon

from app.engine.contract import EdgeResult, Issue, Outline, Point, Section

SPLIT_TOLERANCE_PX = 1.5
NEAR_CORNERS_PX = 4.0
PLANES_DISAGREE = 0.08
FLAT_SLOPE = 1 / 12
LEVEL_RATIO = 0.35
SMALL_RISE = 0.04
FLAT_GRADE = 0.05
RIDGE_GRADE_MIN = 0.06
RIDGE_GRADE_SHARE = 0.25
HEIGHT_STEP_TYPES = ("wall_flashing", "step_flashing")
EDGE_TYPES = (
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
)

Vec = tuple[float, float]


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1])


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1]


def _norm(a: Vec) -> float:
    return math.hypot(a[0], a[1])


def _unit(a: Vec) -> Vec:
    n = _norm(a)
    return (a[0] / n, a[1] / n)


def edge_key(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def _name(section: Section) -> str:
    return f"Section {section.label or section.id}"


@dataclass
class _Use:
    """One section using an edge, walked in the section's own corner order."""

    section: Section
    start: str
    end: str
    outward: Vec  # unit normal pointing out of the section


@dataclass
class _Edge:
    key: str
    uses: list[_Use] = field(default_factory=list)


def _signed_area(points: list[Vec]) -> float:
    total = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True):
        total += x1 * y2 - x2 * y1
    return total / 2


def _outward(start: Vec, end: Vec, orientation: float) -> Vec:
    ex, ey = _unit(_sub(end, start))
    sign = 1.0 if orientation > 0 else -1.0
    return (sign * ey, -sign * ex)


def _collect(outline: Outline, sections: list[Section]) -> dict[str, _Edge]:
    """Every side of every section, split where another corner lies on it."""
    pos = {cid: (p.x, p.y) for cid, p in outline.corners.items()}
    used = sorted({c for s in sections for c in s.corners})
    xy = np.array([pos[c] for c in used], dtype=float).reshape(-1, 2)
    edges: dict[str, _Edge] = {}
    for section in sections:
        points = [pos[c] for c in section.corners]
        orientation = _signed_area(points)
        ring = section.corners + section.corners[:1]
        for p_id, q_id in pairwise(ring):
            p, q = pos[p_id], pos[q_id]
            side = _sub(q, p)
            length2 = _dot(side, side)
            # Corners lying on this side (all corners at once): strictly between the
            # ends, and within the split tolerance of the line.
            rel = xy - p
            t = (rel @ side) / length2
            off = rel - t[:, None] * np.asarray(side)
            near = (t > 0) & (t < 1) & (np.hypot(off[:, 0], off[:, 1]) <= SPLIT_TOLERANCE_PX)
            inner = sorted(
                (float(t[i]), used[i]) for i in np.flatnonzero(near) if used[i] not in (p_id, q_id)
            )
            chain = [p_id] + [c for _, c in inner] + [q_id]
            normal = _outward(p, q, orientation)
            for a_id, b_id in pairwise(chain):
                key = edge_key(a_id, b_id)
                edge = edges.setdefault(key, _Edge(key))
                if any(u.section.id == section.id for u in edge.uses):
                    continue
                edge.uses.append(_Use(section, a_id, b_id, normal))
    return edges


def _downhill(outline: Outline, section: Section, polygon: Polygon) -> Vec | None:
    """Unit vector pointing downhill, from low_edge or downhill_deg."""
    if section.downhill_deg is not None:
        angle = math.radians(section.downhill_deg)
        return (math.sin(angle), -math.cos(angle))  # 0 is up on the image, 90 is right
    if not section.low_edge:
        return None
    a_id, b_id = section.low_edge
    if a_id not in section.corners or b_id not in section.corners or a_id == b_id:
        return None
    a = (outline.corners[a_id].x, outline.corners[a_id].y)
    b = (outline.corners[b_id].x, outline.corners[b_id].y)
    if _norm(_sub(b, a)) == 0:
        return None
    ex, ey = _unit(_sub(b, a))
    normal = (-ey, ex)
    # Water runs toward the low edge: the normal must point out of the section.
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    step = max(1e-3, 1e-6 * _norm(_sub(b, a)))
    probe = ShapelyPoint(middle[0] + normal[0] * step, middle[1] + normal[1] * step)
    if polygon.contains(probe):
        normal = (-normal[0], -normal[1])
    return normal


@dataclass
class EdgeOutcome:
    edges: list[EdgeResult]
    lengths: dict[str, dict]
    estimated_share: float | None


def _outer_type(g: Vec, d: Vec, u: Vec, outward: Vec) -> str:
    s = _norm(g)
    if s < FLAT_SLOPE:
        return "flat_edge"
    if abs(_dot(g, u)) / s < LEVEL_RATIO:
        return "eave" if _dot(d, outward) > 0 else "high_edge"
    return "rake"


def _shared_type(ga: Vec, gb: Vec, u: Vec, into_a: Vec, into_b: Vec) -> str:
    sa, sb = _norm(ga), _norm(gb)
    ra, rb = _dot(ga, into_a), _dot(gb, into_b)
    grade = abs(_dot((ga[0] + gb[0], ga[1] + gb[1]), u)) / 2
    steep = max(sa, sb)
    if sa < FLAT_SLOPE and sb < FLAT_SLOPE:
        return "pitch_break"
    if ra * rb < 0 and abs(ra) > SMALL_RISE and abs(rb) > SMALL_RISE:
        return "pitch_break"
    if min(abs(ra), abs(rb)) <= SMALL_RISE and steep >= FLAT_SLOPE and grade < FLAT_GRADE:
        return "pitch_break"
    if ra + rb >= 0:
        return "valley"
    if grade < max(RIDGE_GRADE_MIN, RIDGE_GRADE_SHARE * steep):
        return "ridge"
    return "hip"


def measure_edges(
    outline: Outline,
    sections: list[Section],
    polygons: dict[str, Polygon],
    m_per_px: float | None,
    issues: list[Issue],
) -> EdgeOutcome:
    """Edges of the sections that have a valid shape."""
    pos = {cid: (p.x, p.y) for cid, p in outline.corners.items()}

    # Slope of each section: uphill gradient g and downhill direction d, or None.
    slopes: dict[str, tuple[Vec, Vec] | None] = {}
    for section in sections:
        if section.pitch12 is None:
            slopes[section.id] = None
            continue
        d = _downhill(outline, section, polygons[section.id])
        if d is None:
            if section.pitch12 > 0:
                issues.append(
                    Issue(
                        level="blocker",
                        code="no_low_edge",
                        message=f"{_name(section)} has no direction. Choose the side water "
                        "runs toward.",
                        section_id=section.id,
                    )
                )
                slopes[section.id] = None
                continue
            d = (0.0, 1.0)  # a flat section has no downhill; any direction works
        k = section.pitch12 / 12
        slopes[section.id] = ((-k * d[0], -k * d[1]), d)

    results: list[EdgeResult] = []
    for key, edge in sorted(_collect(outline, sections).items()):
        first_id, second_id = key.split("|")
        a, b = pos[first_id], pos[second_id]
        u = _unit(_sub(b, a))
        plan_px = _norm(_sub(b, a))
        note = outline.edge_notes.get(key)
        person_type = note.type if note else None
        review = note.review if note else None

        suggested = None
        length_px: float | None = None
        if len(edge.uses) > 2:
            issues.append(
                Issue(
                    level="blocker",
                    code="crowded_edge",
                    message=f"More than two sections share the edge {key}. Each edge can "
                    "belong to at most two sections.",
                    edge_key=key,
                )
            )
        elif all(slopes[use.section.id] is not None for use in edge.uses):
            factors = []
            for use in edge.uses:
                g, _ = slopes[use.section.id]
                factors.append(math.sqrt(1 + _dot(g, u) ** 2))
            length_px = plan_px * sum(factors) / len(factors)
            if len(edge.uses) == 1:
                [use] = edge.uses
                g, d = slopes[use.section.id]
                suggested = _outer_type(g, d, u, use.outward)
            else:
                use_a, use_b = edge.uses
                ga, _ = slopes[use_a.section.id]
                gb, _ = slopes[use_b.section.id]
                into_a = (-use_a.outward[0], -use_a.outward[1])
                into_b = (-use_b.outward[0], -use_b.outward[1])
                suggested = _shared_type(ga, gb, u, into_a, into_b)
                final = person_type or suggested
                if (
                    final not in HEIGHT_STEP_TYPES
                    and abs(_dot(ga, u) - _dot(gb, u)) > PLANES_DISAGREE
                ):
                    issues.append(
                        Issue(
                            level="warning",
                            code="planes_disagree",
                            message=f"{_name(use_a.section)} and section "
                            f"{use_b.section.label or use_b.section.id} do not meet along edge "
                            f"{key}. Check their pitch, low edge or corners.",
                            section_id=use_a.section.id,
                            edge_key=key,
                        )
                    )

        results.append(
            EdgeResult(
                key=key,
                a=Point(x=a[0], y=a[1]),
                b=Point(x=b[0], y=b[1]),
                sections=[use.section.id for use in edge.uses],
                type=person_type or suggested,
                suggested_type=suggested,
                plan_length_m=None if m_per_px is None else round(plan_px * m_per_px, 3),
                length_m=None
                if m_per_px is None or length_px is None
                else round(length_px * m_per_px, 3),
                review=review,
            )
        )

    # Separate corners that almost touch were probably meant to be one.
    used = sorted({c for s in sections for c in s.corners})
    for c1, c2 in combinations(used, 2):
        if _norm(_sub(pos[c1], pos[c2])) < NEAR_CORNERS_PX:
            issues.append(
                Issue(
                    level="warning",
                    code="near_corners",
                    message=f"Corners {c1} and {c2} are almost on top of each other. Join them "
                    "into one corner, or move them apart.",
                    edge_key=edge_key(c1, c2),
                )
            )

    # Totals per type.
    lengths: dict[str, dict] = {
        t: {"count": 0, "length_m": 0.0, "estimated_m": 0.0} for t in EDGE_TYPES
    }
    for edge in results:
        if edge.length_m is None or edge.type is None:
            continue
        entry = lengths[edge.type]
        entry["count"] += 1
        entry["length_m"] += edge.length_m
        if edge.review == "estimated":
            entry["estimated_m"] += edge.length_m
    for entry in lengths.values():
        entry["length_m"] = round(entry["length_m"], 2)
        entry["estimated_m"] = round(entry["estimated_m"], 2)
    # The plan length of estimated edges over the plan length of all edges, each edge
    # counted once (API-7). Plan lengths are known even without scale or pitch.
    total = sum(_plan_px(e) for e in results)
    estimated = sum(_plan_px(e) for e in results if e.review == "estimated")
    share = round(estimated / total, 4) if total > 0 else None
    return EdgeOutcome(results, lengths, share)


def _plan_px(edge: EdgeResult) -> float:
    return math.hypot(edge.b.x - edge.a.x, edge.b.y - edge.a.y)


def edge_keys(outline: Outline) -> set[str]:
    """Keys of every edge the drawing has, also of sections whose shape is not valid
    yet, so a person's notes survive while they fix a shape."""
    sections = [
        s
        for s in outline.sections
        if len(s.corners) >= 2 and all(c in outline.corners for c in s.corners)
    ]
    return set(_collect(outline, sections))
