"""The automatic drawing of an address project (API-14).

It turns the roof faces from the laser heights, or else the building's map outline, into
an ordinary outline. A person checks it on the photo; until then its `draft` is
"unchecked". Plain functions: no files, no database.
"""

import math
from typing import Any

import numpy as np
from shapely.geometry import Polygon

from app.engine import Outline, PhotoScale, measure
from app.engine.edges import FLAT_SLOPE, LEVEL_RATIO
from app.engine.validate import MAX_CORNERS, MAX_SECTIONS
from app.grid import Grid, building_rings
from app.heights.simplify import simplify, without_kinks

JOIN_M = 0.30  # corners closer than this become one shared corner
EXACT_M = 0.02  # exact faces were joined before: only rounding is left
STEP_M = 0.30  # two faces further apart in height than this do not meet
ROUNDED_M = 0.10  # what rounding does to the height of an exact border
WALL_M = 0.50  # the height a wall beside an exact border reaches; less is a border a bit off
WALL_GRADE = 0.20  # lower walls show by growing at least this much per metre
PLACE_M = 0.20  # how far a border may be from its true place; steep faces then differ in height

Spot = tuple[float, float]  # metres east and north


def draw(
    faces: list[dict[str, Any]], building: dict | None, grid: Grid, shift_px: Spot
) -> dict[str, Any] | None:
    """The outline as it is stored, or None when there is nothing to draw from.

    `faces` are those of API-13, `shift_px` is where the photo shows the roof beside its
    place on the map."""
    rings = building_rings(building, grid)
    exact = bool(faces) and all(f.get("exact") for f in faces)
    plain = faces if exact else simplify(faces)
    found = _from_faces(plain, rings, grid, shift_px) if faces else None
    for size_m in (0.7, 1.0) if exact and found and _broken(found) else ():
        # Corners that nearly touch: bend the borders a little less, and keep every face.
        shapes = without_kinks([Polygon(f["corners"]) for f in faces], size_m)
        plain = [
            f | {"corners": list(s.exterior.coords)[:-1]}
            for f, s in zip(faces, shapes, strict=True)
        ]
        other = _from_faces(plain, rings, grid, shift_px)
        if other and not _broken(other):
            found = other
            break
    if found and _broken(found):
        # Only then: on a plain roof the first way keeps the borders straighter.
        mended = _from_faces(simplify(faces, mend=True), rings, grid, shift_px)
        if mended and _broken(mended) < _broken(found):
            found = mended
    return found or _from_building(rings, shift_px)


def _broken(outline: dict[str, Any]) -> int:
    """How many sections or edges are drawn in a way that cannot be measured."""
    result = measure(Outline.model_validate(outline), photo_scale=PhotoScale(1.0))
    return sum(i.code in ("bad_shape", "crowded_edge") for i in result.issues)


def _from_building(rings: list[np.ndarray], shift_px: Spot) -> dict[str, Any] | None:
    """One section in the shape of each part of the building. The pitch is not known."""
    corners, sections = {}, []
    for ring in rings:
        ids = [f"c{len(corners) + n + 1}" for n in range(len(ring))]
        corners |= {
            i: _pixel(x + shift_px[0], y + shift_px[1])
            for i, (x, y) in zip(ids, ring.tolist(), strict=True)
        }
        sections.append(_section(len(sections), ids, None, None, None))
    return _outline(corners, sections, {})


def _from_faces(
    faces: list[dict], rings: list[np.ndarray], grid: Grid, shift_px: Spot
) -> dict[str, Any] | None:
    fixed = [
        (float(x), float(y))
        for r in rings
        for x, y in zip(*grid.pixel_to_metres(r[:, 0], r[:, 1]), strict=True)
    ]
    exact = all(f.get("exact") for f in faces)
    if not exact:
        faces = _without_slivers(faces)
    rough = [[tuple(c) for c in f["corners"]] for f in faces]
    spots, shapes = join_corners(rough, fixed, EXACT_M if exact else JOIN_M)
    names = {n: f"c{i + 1}" for i, n in enumerate(dict.fromkeys(n for s in shapes for n in s))}
    corners = {}
    for n, name in names.items():
        x, y = grid.metres_to_pixel(*spots[n])
        corners[name] = _pixel(float(x) + shift_px[0], float(y) + shift_px[1])
    sections, drawn = [], {}
    for face, shape in zip(faces, shapes, strict=True):
        if len(shape) < 3:
            continue  # smaller than the distance at which corners are joined
        section = _section(
            len(sections),
            [names[n] for n in shape],
            face["pitch12"] if face["downhill_deg"] is not None else 0,  # API-13: flat
            face["downhill_deg"],
            "heights",
        )
        drawn[section["id"]] = face
        sections.append(section)
    if not sections:
        return None
    used = {c for s in sections for c in s["corners"]}
    corners = {c: at for c, at in corners.items() if c in used}
    outline = _outline(corners, sections, {})
    if outline is not None:
        outline["edge_notes"] = _steps(outline, drawn, grid, shift_px)
        outline = Outline.model_validate(outline).model_dump(mode="json")
    return outline


def _without_slivers(faces: list[dict]) -> list[dict]:
    """A face narrower than the joining distance would fold onto itself. It is given to the
    neighbour it shares most border with, so no part of the roof is lost."""

    def width(shape: Polygon) -> float:  # a long strip of w metres gives w
        return 2 * shape.area / shape.length if shape.length else 0.0

    shapes = [Polygon(f["corners"]) for f in faces]
    wide = [n for n, s in enumerate(shapes) if width(s) >= JOIN_M]
    waiting = [n for n in range(len(faces)) if n not in wide]
    while waiting:
        best = None
        for n in waiting:
            for k in wide:
                shared = shapes[n].boundary.intersection(shapes[k].boundary).length
                if shared > 0.01 and (best is None or shared > best[0]):
                    whole = shapes[n].union(shapes[k])
                    if isinstance(whole, Polygon) and not whole.interiors:
                        best = (shared, n, k, whole)
        if best is None:
            break  # a strip that touches nothing: not a roof section
        _, n, k, shapes[k] = best
        waiting.remove(n)
    return [faces[n] | {"corners": list(shapes[n].exterior.coords)[:-1]} for n in wide]


def _pixel(x: float, y: float) -> dict[str, float]:
    return {"x": round(x, 2), "y": round(y, 2)}


def _section(number: int, corners, pitch12, downhill_deg, source) -> dict[str, Any]:
    label, n = "", number
    while n >= 0:  # A to Z, then AA, AB, ...
        label = chr(ord("A") + n % 26) + label
        n = n // 26 - 1
    return {
        "id": f"s{number + 1}",
        "label": label,
        "corners": corners,
        "pitch12": pitch12,
        "downhill_deg": downhill_deg,
        "pitch_source": source,
    }


def _outline(corners: dict, sections: list, edge_notes: dict) -> dict[str, Any] | None:
    if not sections or len(sections) > MAX_SECTIONS or len(corners) > MAX_CORNERS:
        return None  # nothing, or more than a drawing may hold
    whole = {
        "corners": corners,
        "sections": sections,
        "edge_notes": edge_notes,
        "draft": "unchecked",
    }
    return Outline.model_validate(whole).model_dump(mode="json")


# --- shared corners -----------------------------------------------------------------------


def join_corners(
    faces: list[list[Spot]], fixed: list[Spot] = (), within: float = JOIN_M
) -> tuple[list[Spot], list[list[int]]]:
    """Corners closer than 0.3 m (`within`) become one, so faces that touch share them.

    Returns the places, and each face as numbers of places. No two corners of one group are
    further apart than 0.3 m, so a row of corners never collapses into one. A group with a
    corner of the building (`fixed`) lies there, any other in its middle."""
    every = [corner for face in faces for corner in face]
    group = list(range(len(every)))
    members = {i: [i] for i in group}
    at = np.array(every, dtype=float).reshape(-1, 2)
    near = [
        (float(gap), i, i + 1 + j)
        for i in range(len(every))
        for j, gap in enumerate(np.hypot(*(at[i + 1 :] - at[i]).T))
        if gap < within
    ]
    for _, i, j in sorted(near):
        a, b = group[i], group[j]
        if a == b or any(math.dist(every[p], every[q]) >= within
                         for p in members[a] for q in members[b]):  # fmt: skip
            continue
        for p in members.pop(b):
            group[p] = a
            members[a].append(p)

    order = {g: n for n, g in enumerate(members)}
    spots = []
    for mine in members.values():
        x, y = at[mine].mean(axis=0)
        middle = (float(x), float(y))
        corner = min(fixed, key=lambda f: math.dist(f, middle), default=None)
        held = corner is not None and any(math.dist(corner, every[p]) < 0.01 for p in mine)
        spots.append(corner if held else middle)

    shapes, start = [], 0
    for face in faces:
        numbers = [order[group[start + k]] for k in range(len(face))]
        start += len(face)
        shapes.append(_no_repeats(numbers))
    return spots, [_with_corners_on_sides(s, spots, shapes, within) for s in shapes]


def _no_repeats(ring: list[int]) -> list[int]:
    return [n for k, n in enumerate(ring) if n != ring[k - 1]] if len(ring) > 1 else ring


def _with_corners_on_sides(
    ring: list[int], spots: list[Spot], shapes, within: float = JOIN_M
) -> list[int]:
    """The ring with every other face's corner that lies on one of its sides: without it
    the two faces would share no edge there."""
    if len(ring) < 3:
        return ring
    others = {n for s in shapes for n in s if len(s) >= 3} - set(ring)
    for n in sorted(others):
        x, y = spots[n]
        best = None
        for k, (p, q) in enumerate(zip(ring, [*ring[1:], ring[0]], strict=True)):
            (ax, ay), (bx, by) = spots[p], spots[q]
            length = math.dist(spots[p], spots[q])
            if length == 0:
                continue
            along = ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / length
            beside = abs((x - ax) * (by - ay) - (y - ay) * (bx - ax)) / length
            if 0 < along < length and beside < within and (best is None or beside < best[0]):
                best = (beside, k)
        if best is None:
            continue
        longer = [*ring[: best[1] + 1], n, *ring[best[1] + 1 :]]
        if Polygon([spots[m] for m in longer]).is_valid:
            ring = longer
    return ring


# --- steps in height ----------------------------------------------------------------------


def _steps(outline: dict, faces: dict[str, dict], grid: Grid, shift_px: Spot) -> dict[str, dict]:
    """Shared edges where one roof ends above the other. Along the slope of the lower roof
    it is step flashing, along its level top it is wall flashing.

    Where a face had to be cut in two (a section is one ring of corners), the cut is a
    `pitch_break`: nothing is built there, and it must not count as a valley."""
    result = measure(outline, photo_scale=PhotoScale(grid.m_per_px))
    notes = {}
    for edge in result.edges:
        if len(edge.sections) != 2:
            continue
        ends = [
            grid.pixel_to_metres(p.x - shift_px[0], p.y - shift_px[1]) for p in (edge.a, edge.b)
        ]
        a, b = np.array(ends[0], dtype=float), np.array(ends[1], dtype=float)
        planes = [np.array(faces[s]["plane"], dtype=float) for s in edge.sections]
        where = np.array([[*(a + t * (b - a)), 1.0] for t in (0.1, 0.5, 0.9)])
        apart = where @ planes[0] - where @ planes[1]
        exact = all(faces[s].get("exact") for s in edge.sections)
        if exact and np.abs(planes[0] - planes[1]).max() < 1e-6:
            notes[edge.key] = {"type": "pitch_break"}
            continue
        if exact:
            # The side of a dormer starts at no height and grows. A hip or valley that lies
            # a little off is some height off too, but hardly grows along its length.
            one_way = apart.min() >= -ROUNDED_M or apart.max() <= ROUNDED_M
            most = np.abs(apart).max()
            grows = abs(apart[2] - apart[0]) / (0.8 * math.dist(a, b)) > WALL_GRADE
            if not one_way or most < STEP_M or (most < WALL_M and not grows):
                continue
        else:
            slack = STEP_M + PLACE_M * float(np.hypot(*(planes[0] - planes[1])[:2]))
            if not (apart.min() > slack or apart.max() < -slack):
                continue
        lower = planes[1] if apart.sum() > 0 else planes[0]
        slope = float(np.hypot(*lower[:2]))
        grade = abs(float(lower[:2] @ (b - a))) / math.dist(a, b)
        level = slope < FLAT_SLOPE or grade / slope < LEVEL_RATIO
        notes[edge.key] = {"type": "wall_flashing" if level else "step_flashing"}
    return notes
