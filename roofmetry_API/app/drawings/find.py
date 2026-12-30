"""Closed faces, scale, pitches and dimensions in the lines and words of a drawing.

Positions in the answer are pixels of the working image. Every face is only a proposal."""

import math
from collections import Counter, defaultdict
from statistics import median

import numpy as np
from shapely import STRtree, line_merge
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import polygonize, unary_union

from app.drawings.process import CannotRead, Vectors
from app.drawings.words import WrittenScale, length_in, pitch_in, scale_in

MOST_FACES = 300
SMALLEST = 0.0004  # of the page
LARGEST = 0.60
SNAP = 0.0008  # of the longer side: ends this near are one corner
BEND_DEG = 1.5
AGREE = 0.02
NEAR = 0.05  # of the longer side: how far a dimension may stand from its line


def propose(v: Vectors, width_px: int, height_px: int) -> dict:
    k = width_px / v.width if v.width else 1.0
    faces, corners = _faces(v)
    scale = _scale(v)
    checked = _dimensions(v, scale["m_per_unit"] if scale else None)
    if scale is None and checked["scale"]:
        scale = checked["scale"]
    pitched = _pitches(v, faces)
    warnings = []
    if scale and checked["found"] and 2 * checked["agree"] < checked["found"]:
        warnings.append(
            {
                "code": "scale_doubtful",
                "message": f"Only {checked['agree']} of {checked['found']} written dimensions fit "
                "this scale. The drawing may have been printed at another size. Set the scale "
                "with two known lengths.",
            }
        )
    out = {
        "status": "found" if faces or scale else "nothing",
        "corners": {name: {"x": round(x * k, 2), "y": round(y * k, 2)} for name, (x, y) in corners.items()},
        "faces": [
            {
                "id": f"f{i}", "corners": f["corners"], "group": f["group"],
                "pitch12": pitched[i - 1][0], "pitch_from": pitched[i - 1][1],
            }
            for i, f in enumerate(faces, 1)
        ],
        "scale": None,
        "dimensions": {"found": checked["found"], "agree": checked["agree"]},
        "warnings": warnings,
    }  # fmt: skip
    if scale:
        m = scale["m_per_unit"] / k
        out["scale"] = {
            "words": scale["words"], "from": scale["from"], "m_per_px": m,
            # Two lines a person can add as known lengths once the scale is confirmed.
            "references": _references(m, width_px, height_px),
        }  # fmt: skip
    return out


def _references(m: float, width: int, height: int) -> list[dict]:
    x, y = 0.05 * width, 0.05 * height
    long, high = 0.5 * width, 0.5 * height
    ends = {
        "scale_across": ((x, y), (x + long, y), long),
        "scale_down": ((x, y), (x, y + high), high),
    }
    return [
        {
            "id": name,
            "a": {"x": round(a[0], 2), "y": round(a[1], 2)},
            "b": {"x": round(b[0], 2), "y": round(b[1], 2)},
            "length_m": round(size * m, 5),
        }
        for name, (a, b, size) in ends.items()
    ]


# --- faces ----------------------------------------------------------------------------------


def _faces(v: Vectors) -> tuple[list[dict], dict[str, tuple[float, float]]]:
    longer = max(v.width, v.height)
    if not longer or not v.lines:
        return [], {}
    snap = SNAP * longer
    rows = np.array(v.lines, dtype=float)
    rows = rows[np.hypot(rows[:, 2] - rows[:, 0], rows[:, 3] - rows[:, 1]) > snap]
    if len(rows) == 0:
        return [], {}
    rows = _joined(rows, snap)
    lines = unary_union([LineString(((a, b), (c, d))) for a, b, c, d in rows])
    page = v.width * v.height
    found = [
        p
        for p in polygonize(lines)
        if SMALLEST * page <= p.area <= LARGEST * page
        and not p.interiors
        # A narrow strip is a gutter line, a double border or a column of a table.
        and p.area / max(p.length, 1e-9) > 2.5 * snap
    ]
    if len(found) > 4 * MOST_FACES:
        raise CannotRead(
            "too_many_faces",
            "This drawing has too many closed shapes to be read. Draw the roof yourself.",
        )

    def key(p):
        return round(p[0] / snap * 4), round(p[1] / snap * 4)

    rings = [[key(p) for p in f.exterior.coords[:-1]] for f in found]
    spots = {key(p): p for f in found for p in f.exterior.coords[:-1]}
    # A corner of one face is a corner of every face it lies on, so they share it.
    bends = set()
    for ring in rings:
        for a, b, c in zip(ring[-1:] + ring[:-1], ring, ring[1:] + ring[:1], strict=True):
            u = spots[b][0] - spots[a][0], spots[b][1] - spots[a][1]
            w = spots[c][0] - spots[b][0], spots[c][1] - spots[b][1]
            turn = math.atan2(u[0] * w[1] - u[1] * w[0], u[0] * w[0] + u[1] * w[1])
            if abs(math.degrees(turn)) > BEND_DEG:
                bends.add(b)
    rings = [[p for p in ring if p in bends] for ring in rings]
    keep = [i for i, r in enumerate(rings) if len(r) >= 3 and len(set(r)) == len(r)]

    # Faces that share a border belong together: the roof, a legend, the title block.
    borders = defaultdict(list)
    for i in keep:
        ring = rings[i]
        for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
            borders[frozenset((a, b))].append(i)
    group = {i: i for i in keep}

    def top(i):
        while group[i] != i:
            i = group[i]
        return i

    for together in borders.values():
        for other in together[1:]:
            group[top(other)] = top(together[0])
    size = Counter()
    for i in keep:
        size[top(i)] += found[i].area
    order = {g: n for n, (g, _) in enumerate(size.most_common(), 1)}
    keep.sort(
        key=lambda i: (order[top(i)], round(found[i].centroid.y / longer, 2), found[i].centroid.x)
    )
    keep = keep[:MOST_FACES]
    names = {p: f"p{n}" for n, p in enumerate(dict.fromkeys(p for i in keep for p in rings[i]), 1)}
    faces = [
        {
            "corners": [names[p] for p in rings[i]],
            "group": order[top(i)],
            "shape": Polygon([spots[p] for p in rings[i]]),
        }
        for i in keep
    ]
    return faces, {name: spots[p] for p, name in names.items()}


def _joined(rows: np.ndarray, snap: float) -> np.ndarray:
    """Ends that nearly meet become one point, and an end that stops just short of a line is
    brought to it."""
    ends = rows.reshape(-1, 2)
    tree = STRtree([Point(p) for p in ends])
    out, done = ends.copy(), np.zeros(len(ends), dtype=bool)
    for i, p in enumerate(ends):
        if done[i]:
            continue
        near = [j for j in tree.query(Point(p), predicate="dwithin", distance=snap) if not done[j]]
        out[near] = ends[near].mean(axis=0)
        done[near] = True
    lines = [LineString(x) for x in out.reshape(-1, 2, 2)]
    tree = STRtree(lines)
    for i, p in enumerate(out):
        here = Point(p)
        for j in tree.query(here, predicate="dwithin", distance=snap):
            if j == i // 2:
                continue
            on = lines[j].interpolate(lines[j].project(here))
            gap = on.distance(here)
            if 0 < gap <= snap and min(Point(c).distance(on) for c in lines[j].coords) > snap:
                # A little further than the line, so that they surely cross.
                other = out[i ^ 1]
                along = np.array([on.x, on.y]) - other
                size = np.hypot(*along)
                if size > snap:
                    out[i] = other + along * (1 + 0.2 * snap / size)
                break
    out = out.reshape(-1, 4)
    keep = np.hypot(out[:, 2] - out[:, 0], out[:, 3] - out[:, 1]) > 0
    return np.unique(np.round(out[keep], 6), axis=0)


# --- words ------------------------------------------------------------------------------------


def _scale(v: Vectors) -> dict | None:
    if v.real:
        if not v.m_per_unit:
            return None
        return {"m_per_unit": v.m_per_unit, "words": f"units: {v.unit_words}", "from": "units"}
    found: list[tuple[WrittenScale, float]] = []
    for text, left, top, right, bottom in v.words:
        scale = scale_in(text)
        if scale:
            found.append((scale, (left + right) / 2 + (top + bottom) / 2))
    if not found:
        return None
    # Several drawings on a sheet may have scales of their own: the most frequent counts.
    counts = Counter(round(s.ratio, 3) for s, _ in found)
    best = counts.most_common(1)[0][0]
    words = next(s.words for s, _ in found if round(s.ratio, 3) == best)
    return {"m_per_unit": best * v.m_per_unit, "words": words, "from": "words"}


def _dimensions(v: Vectors, m_per_unit: float | None) -> dict:
    """How many written dimensions fit a line beside them. Without a scale, the scale that
    most of them agree on."""
    longer = max(v.width, v.height) or 1
    dims = []
    for text, left, top, right, bottom in v.words:
        length = length_in(text)
        if length:
            dims.append((text, length, Point((left + right) / 2, (top + bottom) / 2)))
    nothing = {"found": len(dims), "agree": 0, "scale": None}
    if not dims or not v.lines:
        return nothing
    pieces = [LineString([(a, b), (c, d)]) for a, b, c, d in v.lines if (a, b) != (c, d)]
    merged = line_merge(MultiLineString(pieces))
    whole = list(getattr(merged, "geoms", [merged]))
    lines = pieces + [
        LineString([g.coords[0], g.coords[-1]])
        for g in whole
        if len(g.coords) > 2 and math.dist(g.coords[0], g.coords[-1]) > 0.999 * g.length
    ]
    tree = STRtree(lines)
    ratios = []
    for _, length, at in dims:
        near = tree.query(at, predicate="dwithin", distance=NEAR * longer)
        ratios.append([length / lines[i].length for i in near if lines[i].length > 0.01 * longer])

    def fitting(m: float) -> int:
        return sum(any(abs(r / m - 1) <= AGREE for r in rs) for rs in ratios)

    if m_per_unit:
        return {"found": len(dims), "agree": fitting(m_per_unit), "scale": None}
    every = sorted({r for rs in ratios for r in rs})
    if not every or len(every) > 4000:
        return nothing
    best = max(every, key=fitting)
    agree = fitting(best)
    if agree < 2 or 2 * agree < len(dims):
        return nothing
    close = [min(rs, key=lambda r: abs(r / best - 1)) for rs in ratios if rs]
    best = median(r for r in close if abs(r / best - 1) <= AGREE)
    words = f"{agree} written dimensions, such as {dims[0][0]}"
    scale = {"m_per_unit": best, "words": words, "from": "dimensions"}
    return {"found": len(dims), "agree": agree, "scale": scale}


def _pitches(v: Vectors, faces: list[dict]) -> list[tuple[float | None, str | None]]:
    """The pitch written inside a face. One written beside the roof counts for all others."""
    inside: dict[int, list[float]] = defaultdict(list)
    beside = []
    for text, left, top, right, bottom in v.words:
        value = pitch_in(text)
        if value is None:
            continue
        at = Point((left + right) / 2, (top + bottom) / 2)
        home = next((i for i, f in enumerate(faces) if f["shape"].contains(at)), None)
        # In a legend or the title block it is a note like one that stands free.
        if home is None or (faces[home]["group"] != 1 and len(faces) > 1):
            beside.append(value)
        else:
            inside[home].append(value)
    common = beside[0] if beside and len(set(beside)) == 1 else None
    out = []
    for i in range(len(faces)):
        if len(set(inside.get(i, []))) == 1:
            out.append((inside[i][0], "face"))
        elif i not in inside and common is not None:
            out.append((common, "note"))
        else:
            out.append((None, None))
    return out
