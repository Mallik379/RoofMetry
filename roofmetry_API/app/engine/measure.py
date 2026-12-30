"""measure(outline) -> Result: scale, section areas, edges and totals.

Part 1 (API-4): scale and areas. Part 2 (API-5): edges, in edges.py.
"""

import math
from itertools import combinations

import cv2
import numpy as np
from shapely.geometry import Polygon

from app.engine.contract import (
    EdgeResult,
    Facts,
    Issue,
    LengthTotal,
    Outline,
    PhotoScale,
    PitchArea,
    ReferenceResult,
    Result,
    RoofQuality,
    Scale,
    SectionResult,
    Totals,
)
from app.engine.edge_check import EdgeImage, read_edges, strip_half_width
from app.engine.edges import measure_edges
from app.imaging import quality_from_gray

ENGINE_VERSION = "0.8.0"

# Limits. Keep them all here.
REFERENCE_WARN_PCT = 1.5
REFERENCE_BLOCK_PCT = 5.0
REFERENCES_MIN_ANGLE_DEG = 45.0
COARSE_M_PER_PX = 0.10
COARSE_SOURCE_M_PER_PX = 0.20
OVERLAP_WARN_SHARE = 0.002
OVERLAP_BLOCK_SHARE = 0.02
STEEP_PITCH12 = 24.0
SITE_SHARE = 0.02  # a length from the site may differ by this much (API-19)
SURVEY_PITCH12, SURVEY_HEIGHT_M = 1.0, 0.3  # more than this and two surveys disagree
MIN_AREA_PX = 1e-6


def _name(section) -> str:
    return f"Section {section.label or section.id}"


def _pitch_factor(pitch12: float) -> float:
    return math.sqrt(1 + (pitch12 / 12) ** 2)


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


# --- scale --------------------------------------------------------------------------


def _line_angle_deg(ref) -> float:
    return math.degrees(math.atan2(ref.b.y - ref.a.y, ref.b.x - ref.a.x)) % 180


def _scale(outline: Outline, photo: PhotoScale | None, issues: list[Issue]) -> Scale:
    refs = outline.references
    pixels = [math.hypot(r.b.x - r.a.x, r.b.y - r.a.y) for r in refs]

    if photo is not None:
        source, m_per_px = "map", photo.m_per_px
    else:
        source, m_per_px = "lengths", None
        denominator = sum(p * p for p in pixels)
        if not refs or denominator == 0:
            issues.append(
                Issue(
                    level="blocker",
                    code="no_scale",
                    message="Mark a known length on the image, such as a wall or an eave.",
                )
            )
            source = None
        else:
            # One factor for all references, by least squares.
            m_per_px = sum(p * r.length_m for p, r in zip(pixels, refs, strict=True)) / denominator
            if len(refs) == 1:
                issues.append(
                    Issue(
                        level="blocker",
                        code="one_reference",
                        message="Mark a second known length in another direction.",
                    )
                )
            else:
                angles = [_line_angle_deg(r) for r, p in zip(refs, pixels, strict=True) if p > 0]
                apart = any(
                    min(abs(a - b), 180 - abs(a - b)) >= REFERENCES_MIN_ANGLE_DEG
                    for a, b in combinations(angles, 2)
                )
                if not apart:
                    issues.append(
                        Issue(
                            level="blocker",
                            code="references_same_direction",
                            message="The known lengths all run the same way. Mark one at "
                            "an angle of at least 45° to the others.",
                        )
                    )

    results = []
    worst: tuple[float, str] | None = None
    for p, ref in zip(pixels, refs, strict=True):
        if m_per_px is None:
            results.append(
                ReferenceResult(id=ref.id, given_m=ref.length_m, measured_m=None, error_pct=None)
            )
            continue
        measured = p * m_per_px
        error = (measured - ref.length_m) / ref.length_m * 100
        results.append(
            ReferenceResult(
                id=ref.id,
                given_m=ref.length_m,
                measured_m=round(measured, 3),
                error_pct=round(error, 2),
            )
        )
        if worst is None or abs(error) > abs(worst[0]):
            worst = (error, ref.id)

    if worst is not None and abs(worst[0]) > REFERENCE_WARN_PCT:
        level = "blocker" if abs(worst[0]) > REFERENCE_BLOCK_PCT else "warning"
        issues.append(
            Issue(
                level=level,
                code="references_disagree",
                message=f"The known lengths do not agree: one is {abs(worst[0]):.1f}% off. "
                "Check the lengths you typed and where their ends are.",
            )
        )

    if m_per_px is not None and m_per_px > COARSE_M_PER_PX:
        issues.append(
            Issue(
                level="warning",
                code="coarse_image",
                message=f"One pixel is {m_per_px * 100:.0f} cm. Corners cannot be placed "
                "precisely. Use a sharper image if you have one.",
            )
        )
    elif photo is not None and (photo.source_m_per_px or 0) > COARSE_SOURCE_M_PER_PX:
        issues.append(
            Issue(
                level="warning",
                code="coarse_image",
                message=f"One pixel of the original photo is "
                f"{photo.source_m_per_px * 100:.0f} cm. Corners cannot be placed precisely.",
            )
        )

    return Scale(
        source=source,
        m_per_px=None if m_per_px is None else round(m_per_px, 8),
        references=results,
    )


# --- sections -----------------------------------------------------------------------


def _shape(outline: Outline, section, issues: list[Issue]) -> Polygon | None:
    """The section's polygon in pixels, or None with a bad_shape issue."""

    def bad(why: str) -> None:
        issues.append(
            Issue(
                level="blocker",
                code="bad_shape",
                message=f"{_name(section)} {why}",
                section_id=section.id,
            )
        )

    missing = [c for c in section.corners if c not in outline.corners]
    if missing:
        bad("uses a corner that is not in the drawing. Draw it again.")
        return None
    if len(section.corners) < 3:
        bad("needs at least 3 corners.")
        return None
    if len(set(section.corners)) != len(section.corners):
        bad("goes through the same corner twice. Draw it as two sections.")
        return None
    polygon = Polygon([(outline.corners[c].x, outline.corners[c].y) for c in section.corners])
    if polygon.area <= MIN_AREA_PX:
        bad("has no area. Move its corners apart.")
        return None
    if not polygon.is_valid:
        bad("crosses itself. Move its corners so the border does not cross.")
        return None
    return polygon


def _overlap(outline: Outline, shapes: dict[str, Polygon], issues: list[Issue]) -> None:
    total = sum(p.area for p in shapes.values())
    if total <= 0:
        return
    labels = {s.id: s for s in outline.sections}
    overlapping = []
    overlap = 0.0
    for (a, pa), (b, pb) in combinations(shapes.items(), 2):
        shared = pa.intersection(pb).area
        if shared > MIN_AREA_PX:
            overlap += shared
            overlapping.append((a, b))
    share = overlap / total
    if share > OVERLAP_WARN_SHARE:
        a, b = overlapping[0]
        level = "blocker" if share > OVERLAP_BLOCK_SHARE else "warning"
        issues.append(
            Issue(
                level=level,
                code="overlap",
                message=f"{_name(labels[a])} and section {labels[b].label or b} overlap "
                f"({share * 100:.1f}% of the roof). Make them share their corners instead.",
                section_id=a,
            )
        )


# --- measure ------------------------------------------------------------------------


def _roof_quality(gray: np.ndarray, kind: str, shapes: dict[str, Polygon]) -> RoofQuality:
    """The quality check on the roof only: the box around the sections, masked to them."""
    height, width = gray.shape
    left, top, right, bottom = (
        min(p.bounds[0] for p in shapes.values()),
        min(p.bounds[1] for p in shapes.values()),
        max(p.bounds[2] for p in shapes.values()),
        max(p.bounds[3] for p in shapes.values()),
    )
    x0, y0 = max(0, math.floor(left)), max(0, math.floor(top))
    x1, y1 = min(width, math.ceil(right) + 1), min(height, math.ceil(bottom) + 1)
    if x1 <= x0 or y1 <= y0:
        return RoofQuality(blur=None, dark_share=None, notes=[])
    mask = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
    for polygon in shapes.values():
        points = np.round(np.asarray(polygon.exterior.coords) - (x0, y0)).astype(np.int32)
        cv2.fillPoly(mask, [points], 1)
    return RoofQuality(**quality_from_gray(gray[y0:y1, x0:x1], kind, mask.astype(bool)))


def _check_edges(result_edges, image: EdgeImage, half: int, issues: list[Issue]) -> None:
    """Flag unclear edges on a photo. Only `unclear` is set; no corner ever moves."""
    segments = [((e.a.x, e.a.y), (e.b.x, e.b.y)) for e in result_edges]
    for edge, reading in zip(result_edges, read_edges(image.gray, segments, half), strict=True):
        if reading is None or reading.unclear is None:
            continue
        edge.unclear = reading.unclear
        if edge.review is None:
            why = (
                "lies in deep shadow"
                if reading.unclear == "shadow"
                else "shows no clear line on the photo"
            )
            issues.append(
                Issue(
                    level="blocker",
                    code="unclear_edge",
                    message=f"Edge {edge.key} {why}. Look at it, then mark it as confirmed or "
                    "as estimated.",
                    edge_key=edge.key,
                )
            )


def _check_site(edges: list[EdgeResult], facts: Facts, issues: list[Issue]) -> None:
    """A length from the site that does not fit the drawing. The drawing stays as it is: a
    person has to correct it."""
    for edge in edges:
        value = facts.checked.get(edge.key)
        if value is None or not edge.length_m:
            continue
        apart = value - edge.length_m
        if abs(apart) > SITE_SHARE * edge.length_m:
            name = (edge.type or "edge").replace("_", " ")
            issues.append(
                Issue(
                    level="warning",
                    code="site_check_differs",
                    message=f"On site this {name} is {value:.2f} m ({value / 0.3048:.1f} ft), in "
                    f"the drawing {edge.length_m:.2f} m ({edge.length_m / 0.3048:.1f} ft). "
                    "Correct the border on the photo.",
                    edge_key=edge.key,
                )
            )


def _check_surveys(outline: Outline, facts: Facts, issues: list[Issue]) -> None:
    for section in outline.sections:
        if section.id not in facts.second or section.pitch12 is None:
            continue
        pitch12, higher = facts.second[section.id]
        parts = []
        if abs(pitch12 - section.pitch12) > SURVEY_PITCH12:
            parts.append(f"a pitch of {pitch12:.1f}/12 instead of {section.pitch12:.1f}/12")
        if abs(higher) > SURVEY_HEIGHT_M:
            word = "higher" if higher > 0 else "lower"
            parts.append(f"it {abs(higher):.1f} m ({abs(higher) / 0.3048:.1f} ft) {word}")
        if parts:
            issues.append(
                Issue(
                    level="warning",
                    code="surveys_disagree",
                    message=f"{_name(section)}: another flight shows {' and '.join(parts)}. "
                    "Check it on site, or whether the roof was changed.",
                    section_id=section.id,
                )
            )


def _check_draft(outline: Outline, facts: Facts, issues: list[Issue]) -> None:
    """What a person must know about an automatic drawing (API-14)."""

    def add(level: str, code: str, message: str) -> None:
        issues.append(Issue(level=level, code=code, message=message))

    if outline.draft == "unchecked":
        add(
            "blocker",
            "draft_unchecked",
            "This drawing was made automatically. Check its borders on the photo first.",
        )
        if outline.sections and not facts.aligned:
            add(
                "warning",
                "building_not_aligned",
                "The building's outline could not be lined up with this photo. The drawing "
                "may lie beside the roof.",
            )
    # The dates matter only while a pitch still comes from the heights.
    if not (facts.photo and facts.heights):
        return
    if not any(s.pitch_source == "heights" for s in outline.sections):
        return
    years = (facts.photo[1][:4], facts.heights[1][:4])
    if facts.photo[0] > facts.heights[1]:
        add(
            "warning",
            "photo_newer_than_heights",
            f"The photo ({years[0]}) is newer than the roof heights ({years[1]}). Check that "
            "the roof was not changed in between.",
        )
    elif facts.heights[0] > facts.photo[1]:
        add(
            "warning",
            "heights_newer_than_photo",
            f"The roof heights ({years[1]}) are newer than the photo ({years[0]}). Check that "
            "the roof was not changed in between.",
        )


def measure(
    outline: Outline | dict,
    photo_scale: PhotoScale | None = None,
    image: EdgeImage | None = None,
    facts: Facts | None = None,
) -> Result:
    """Scale, section areas, edges and totals for an outline.

    `photo_scale` is the aerial photo's own scale in an address project (API-12).
    For uploads it is None and the scale comes from the known lengths.
    `image` is the grey working image. On a photo the edges are checked for shadow
    and missing lines (API-7); a drawing is never checked.
    `facts` are the dates and the fit of an address project's sources (API-14).
    """
    if not isinstance(outline, Outline):
        outline = Outline.model_validate(outline)
    issues: list[Issue] = []

    scale = _scale(outline, photo_scale, issues)
    m = scale.m_per_px

    if not outline.sections:
        issues.append(
            Issue(
                level="blocker",
                code="no_sections",
                message="Nothing is drawn yet. Draw the roof's sections on the image.",
            )
        )

    shapes: dict[str, Polygon] = {}
    sections: list[SectionResult] = []
    plan_total: float | None = 0.0 if outline.sections and m is not None else None
    area_total: float | None = plan_total
    by_pitch: dict[float, float] = {}

    for section in outline.sections:
        polygon = _shape(outline, section, issues)
        if section.pitch12 is None:
            issues.append(
                Issue(
                    level="blocker",
                    code="no_pitch",
                    message=f"{_name(section)} has no pitch. Enter its pitch.",
                    section_id=section.id,
                )
            )
        elif section.pitch12 > STEEP_PITCH12:
            issues.append(
                Issue(
                    level="warning",
                    code="steep_pitch",
                    message=f"{_name(section)} has a pitch of {section.pitch12:g}/12. "
                    "Check that it is right.",
                    section_id=section.id,
                )
            )

        plan = area = None
        if polygon is not None:
            shapes[section.id] = polygon
            if m is not None:
                plan = polygon.area * m * m
                if section.pitch12 is not None:
                    area = plan * _pitch_factor(section.pitch12)
                    by_pitch[section.pitch12] = by_pitch.get(section.pitch12, 0.0) + area

        # Never a partial sum: one unknown section makes the total unknown.
        plan_total = None if plan_total is None or plan is None else plan_total + plan
        area_total = None if area_total is None or area is None else area_total + area
        sections.append(
            SectionResult(
                id=section.id,
                label=section.label,
                pitch12=section.pitch12,
                plan_area_m2=_round(plan, 2),
                area_m2=_round(area, 2),
            )
        )

    _overlap(outline, shapes, issues)
    valid = [s for s in outline.sections if s.id in shapes]
    edges = measure_edges(outline, valid, shapes, m, issues)

    roof_quality = None
    if image is not None:
        if image.source_kind == "photo":
            source = photo_scale.source_m_per_px if photo_scale else None
            _check_edges(edges.edges, image, strip_half_width(m, source), issues)
        if m is not None and shapes:
            roof_quality = _roof_quality(image.gray, image.source_kind, shapes)

    facts = facts or Facts()
    _check_site(edges.edges, facts, issues)
    _check_surveys(outline, facts, issues)
    _check_draft(outline, facts, issues)

    with_waste = None if area_total is None else area_total * (1 + outline.waste_pct / 100)
    totals = Totals(
        plan_area_m2=_round(plan_total, 2),
        area_m2=_round(area_total, 2),
        waste_pct=outline.waste_pct,
        area_with_waste_m2=_round(with_waste, 2),
        lengths={t: LengthTotal(**v) for t, v in edges.lengths.items()},
        by_pitch=[PitchArea(pitch12=p, area_m2=round(a, 2)) for p, a in sorted(by_pitch.items())],
        estimated_share=edges.estimated_share,
    )
    return Result(
        engine_version=ENGINE_VERSION,
        scale=scale,
        sections=sections,
        edges=edges.edges,
        totals=totals,
        issues=issues,
        can_confirm=not any(i.level == "blocker" for i in issues),
        roof_quality=roof_quality,
    )
