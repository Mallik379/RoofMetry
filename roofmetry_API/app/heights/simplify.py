"""Fewer and straighter roof faces for the automatic drawing.

Real heights cut a roof with dormers, vents and trees into many jagged pieces. A person
corrects a few plain faces faster than dozens of ragged ones. So small pieces go to the
face around them, and the borders between faces are straightened. Neighbours keep sharing
their border exactly, and the outline of the building does not move.
"""

import math
from typing import Any

import shapely
from shapely.geometry import Polygon
from shapely.ops import polygonize, unary_union

SMALL_M2 = 6.0  # such as one side of a dormer
SMALL_SHARE = 0.05  # but on a small building only this share of its roof
NARROW_M = 1.0  # a strip narrower than this is no roof face
STRAIGHT_M = 1.2  # a border bends only where it is further from a straight line
SAME_CORNER_M = 0.6  # corners closer together than this are one, where that is possible
ON_LINE_M = 0.01
SLIVER_M2 = 0.05  # faces may overlap this much by rounding

Face = dict[str, Any]


def simplify(faces: list[Face], mend: bool = False) -> list[Face]:
    """The same roof with small faces joined to their neighbours and straight borders.

    Faces that do not fit together exactly are left alone, unless `mend` allows to repair
    slivers between them first."""
    outlines = [Polygon(f["corners"]) for f in faces]
    shapes = _mended(outlines) if mend else _sharing_borders(outlines)
    if shapes is None:
        return faces
    kept = _join_small(shapes)
    plain = _straighten([shapes[n] for n in kept])
    return [
        faces[n] | {"corners": [(float(x), float(y)) for x, y in shape.exterior.coords[:-1]]}
        for n, shape in zip(kept, plain, strict=True)
    ]


def without_kinks(shapes: list[Polygon], size_m: float) -> list[Polygon]:
    """The same faces without bends smaller than about `size_m`. Faces that do not fit
    together exactly, before or after, stay as they are."""
    if not shapely.coverage_is_valid(shapes):
        return shapes
    plain = list(shapely.coverage_simplify(shapes, size_m))
    if any(not isinstance(p, Polygon) or p.is_empty or not p.is_valid for p in plain):
        return shapes
    return _join_corners(_without_needless_corners(plain), min(size_m, SAME_CORNER_M))


def _sharing_borders(shapes: list[Polygon]) -> list[Polygon] | None:
    """The faces with every corner of a neighbour on their own border too. None when they
    overlap or fall apart: then nothing is changed."""
    pieces = list(polygonize(unary_union([s.boundary for s in shapes])))
    owner: dict[int, list[Polygon]] = {}
    for piece in pieces:
        at = piece.representative_point()
        mine = [n for n, s in enumerate(shapes) if s.contains(at)]
        if len(mine) > 1:
            return None
        if mine:
            owner.setdefault(mine[0], []).append(piece)
    out = [unary_union(owner.get(n, [])) for n in range(len(shapes))]
    return _if_plain(out)


def _if_plain(out: list) -> list[Polygon] | None:
    whole = all(isinstance(s, Polygon) and not s.is_empty and not s.interiors for s in out)
    return out if whole and shapely.coverage_is_valid(out) else None


def _mended(shapes: list[Polygon]) -> list[Polygon] | None:
    """The same after a repair. Slivers where
    faces overlap, cross themselves or leave a gap go to a face beside them. None when the
    faces do not make one plain roof even then: then nothing is changed."""
    whole = [shapely.make_valid(s) for s in shapes]
    pieces = list(polygonize(unary_union([s.boundary for s in shapes])))
    owner: list[int | None] = []
    for piece in pieces:
        at = piece.representative_point()
        mine = [n for n, s in enumerate(whole) if s.contains(at)]
        if len(mine) > 1 and piece.area > SLIVER_M2:
            return None
        owner.append(mine[0] if len(mine) == 1 else None)
    # Of a face in several parts the largest stays; the others are given away like slivers.
    for n in range(len(shapes)):
        parts = shapely.get_parts(
            unary_union([p for p, o in zip(pieces, owner, strict=True) if o == n])
        )
        if len(parts) > 1:
            largest = max(parts, key=lambda p: p.area)
            for k, piece in enumerate(pieces):
                if owner[k] == n and not largest.contains(piece.representative_point()):
                    owner[k] = None
    waiting = [
        k for k, o in enumerate(owner)
        if o is None and (pieces[k].area <= SMALL_M2)
    ]  # fmt: skip
    while waiting:
        best = max(
            ((pieces[k].boundary.intersection(pieces[m].boundary).length, -k, owner[m])
             for k in waiting for m in range(len(pieces)) if owner[m] is not None),
            default=(0.0, 0, None),
        )  # fmt: skip
        if best[0] <= 0:
            break
        owner[-best[1]] = best[2]
        waiting.remove(-best[1])
    out = [
        unary_union([p for p, o in zip(pieces, owner, strict=True) if o == n])
        for n in range(len(shapes))
    ]
    return _if_plain(out)


def _join_small(shapes: list[Polygon]) -> list[int]:
    """Gives each small face to the neighbour it shares most border with, smallest first.
    Changes `shapes`, and returns the numbers of the faces that are left."""
    small = min(SMALL_M2, SMALL_SHARE * sum(s.area for s in shapes))
    left = set(range(len(shapes)))
    stuck: set[int] = set()
    while True:
        waiting = [
            n for n in left - stuck
            if shapes[n].area < small or 2 * shapes[n].area / shapes[n].length < NARROW_M
        ]  # fmt: skip
        if not waiting:
            return sorted(left)
        n = min(waiting, key=lambda k: (shapes[k].area, k))
        best = None
        for k in sorted(left - {n}):
            shared = shapes[n].intersection(shapes[k]).length
            if shared > ON_LINE_M and (best is None or shared > best[0]):
                whole = unary_union([shapes[n], shapes[k]])
                if isinstance(whole, Polygon) and not whole.interiors:
                    best = (shared, k, whole)
        if best is None:
            stuck.add(n)  # a part of its own, such as a porch
            continue
        shapes[best[1]] = best[2]
        left.remove(n)
        stuck.clear()


def _straighten(shapes: list[Polygon]) -> list[Polygon]:
    """Borders between two faces, from one meeting point to the next, bend only where they
    leave a straight line by more than STRAIGHT_M. The outer border stays."""
    outer = unary_union(shapes).boundary
    borders = shapely.line_merge(unary_union([s.boundary for s in shapes]))
    lines = borders.geoms if hasattr(borders, "geoms") else [borders]
    plain = [
        line if outer.distance(line.interpolate(0.5, normalized=True)) < ON_LINE_M
        else line.simplify(STRAIGHT_M)
        for line in lines
    ]  # fmt: skip
    pieces = [p for p in polygonize(unary_union(plain)) if p.area > 0]
    out: list[Polygon | None] = [None] * len(shapes)
    for piece in pieces:
        n = max(range(len(shapes)), key=lambda k: shapes[k].intersection(piece).area)
        if out[n] is not None:
            break
        out[n] = piece
    # Straight lines may cross where many faces meet. Then a gentler way, which never lets
    # borders cross.
    if len(pieces) != len(shapes) or any(p is None or p.interiors for p in out):
        out = list(shapely.coverage_simplify(shapes, STRAIGHT_M, simplify_boundary=False))
        if any(not isinstance(p, Polygon) or p.is_empty or not p.is_valid for p in out):
            out = shapes
    return _join_corners(_without_needless_corners(out))


def _without_needless_corners(shapes: list[Polygon]) -> list[Polygon]:
    """Drops corners in the middle of a straight side, where a joined face used to end."""
    rings = [list(s.exterior.coords)[:-1] for s in shapes]
    beside: dict[tuple, set] = {}
    for ring in rings:
        for a, b, c in zip([ring[-1], *ring[:-1]], ring, [*ring[1:], ring[0]], strict=True):
            beside.setdefault(b, set()).add(frozenset((a, c)))
    out = []
    for shape, ring in zip(shapes, rings, strict=True):
        kept = [
            b for a, b, c in zip([ring[-1], *ring[:-1]], ring, [*ring[1:], ring[0]], strict=True)
            if len(beside[b]) > 1 or not _between(a, b, c)
        ]  # fmt: skip
        out.append(Polygon(kept) if len(kept) >= 3 else shape)
    return out


def _join_corners(shapes: list[Polygon], reach_m: float = SAME_CORNER_M) -> list[Polygon]:
    """A border that ends just beside a corner of the building ends in that corner, and
    borders that nearly meet do meet. Corners of the building never move. Each move is
    made only when the faces still fit together afterwards."""
    if len(shapes) < 2:
        return shapes
    rings = [list(s.exterior.coords)[:-1] for s in shapes]
    outer = [r for part in shapely.get_parts(unary_union(shapes))
             for r in (part.exterior, *part.interiors)]  # fmt: skip
    fixed = {
        b for r in outer for c in [list(r.coords)[:-1]]
        for a, b, d in zip([c[-1], *c[:-1]], c, [*c[1:], c[0]], strict=True)
        if not _between(a, b, d)
    }  # fmt: skip
    border = unary_union([shapely.LineString(r.coords) for r in outer])
    on_border = {p for r in rings for p in r if border.distance(shapely.Point(p)) < ON_LINE_M}
    # Building corners first, then the outer border: what may move moves onto what may not.
    order = sorted(
        {p for r in rings for p in r}, key=lambda p: (p not in fixed, p not in on_border, p)
    )
    kept: list[tuple] = []
    for p in order:
        near = sorted(
            (q for q in kept if math.dist(p, q) < reach_m), key=lambda q: math.dist(p, q)
        )
        for q in [] if p in fixed else near:
            if p in on_border and q not in on_border:
                continue
            moved = [_moved(r, p, q) for r in rings]
            made = [Polygon(r) if len(r) >= 3 else Polygon() for r in moved]
            if all(m.is_valid and m.area > 0 for m in made) and shapely.coverage_is_valid(made):
                rings = moved
                break
        else:
            kept.append(p)
    return _without_needless_corners([Polygon(r) for r in rings])


def _moved(ring: list[tuple], old: tuple, new: tuple) -> list[tuple]:
    ring = [new if p == old else p for p in ring]
    return [p for before, p in zip([ring[-1], *ring[:-1]], ring, strict=True) if p != before]


def _between(a: tuple, b: tuple, c: tuple) -> bool:
    return math.dist(a, b) + math.dist(b, c) - math.dist(a, c) < 1e-9 or (
        shapely.LineString([a, c]).distance(shapely.Point(b)) < ON_LINE_M
    )
