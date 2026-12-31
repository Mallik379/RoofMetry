"""Faces of houses built at right angles (after API-14): made-up roofs with known answers."""

import math
from collections import Counter

import numpy as np
import pytest
import shapely
import shapely.affinity
from shapely.geometry import Polygon

from app.drawing import draw
from app.engine import Outline, PhotoScale, measure
from app.grid import grid_for
from app.heights import roof_from_heights
from app.heights.engine import Points
from tests.made_heights import EAVE, GROUND_Z, gable, hip, rectangle, scan

SLOPE = 9 / 12
GRID = grid_for(-82.4, 29.7, None)
# A house of 14 x 9 m with a wing of 6 m to the south, and a dormer on its north side.
HOUSE = Polygon([(-7, -4.5), (-3, -4.5), (-3, -8), (3, -8), (3, -4.5), (7, -4.5), (7, 4.5), (-7, 4.5)])  # fmt: skip


def house(e, n, front=3.9):
    main = np.where(np.abs(n) <= 4.5, EAVE + (4.5 - np.abs(n)) * SLOPE, -np.inf)
    wing = np.where((np.abs(e) <= 3) & (n < 0), EAVE + (3 - np.abs(e)) * SLOPE, -np.inf)
    away = np.abs(e - 3.5)
    dormer = np.where((away <= 1.5) & (n > 0) & (n < front), 4.4 + (1.5 - away) * SLOPE, -np.inf)
    return np.maximum(np.maximum(main, wing), dormer)


def drawn(roof):
    outline = draw([f.as_json() for f in roof.faces], None, GRID, (0.0, 0.0))
    return measure(Outline.model_validate(outline), photo_scale=PhotoScale(GRID.m_per_px))


def assert_nothing_is_missing(result, plan_m2):
    """A strip lost between two faces would show as extra outer border and less roof."""
    assert result.totals.plan_area_m2 == pytest.approx(plan_m2, rel=0.005)
    assert "overlap" not in {i.code for i in result.issues}
    outer = sum(e.plan_length_m for e in result.edges if len(e.sections) == 1)
    assert outer == pytest.approx(2 * (14 + 12.5), abs=0.5)


def lengths(result):
    return {k: v.length_m for k, v in result.totals.lengths.items()}


@pytest.mark.parametrize("turn", [0, 17, 45, 83])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_house_with_a_wing_and_a_dormer(turn, seed):
    roof = roof_from_heights(scan(HOUSE, house, 15, 0.03, seed, turn), turned(HOUSE, turn))
    assert roof.faces and all(f.exact for f in roof.faces)
    assert {f.pitch12 for f in roof.faces} == {roof.faces[0].pitch12}  # one shared pitch
    assert roof.faces[0].pitch12 == pytest.approx(9, abs=0.1)
    ways = {round(f.downhill_deg - roof.faces[0].downhill_deg) % 90 for f in roof.faces}
    assert ways == {0}

    result = drawn(roof)
    codes = {i.code for i in result.issues if i.level == "blocker"}
    assert codes <= {"draft_unchecked"}
    # Seen from above 14 x 9 and 6 x 3.5 m. All of it lies under one pitch.
    assert result.totals.area_m2 == pytest.approx((126 + 21) * math.hypot(1, SLOPE), rel=0.01)
    found = lengths(result)
    grow = math.hypot(math.sqrt(2), SLOPE) / math.sqrt(2)  # a valley climbs
    wing_valley = 2 * 3 * math.sqrt(2) * grow
    dormer_valley = 2 * 1.5 * math.sqrt(2) * grow
    assert found["valley"] == pytest.approx(wing_valley + dormer_valley, abs=1.5)
    # The house 14 m, the wing 8 - 1.5 m, and the dormer from its front to where it ends.
    ends = 4.5 - (4.4 + 1.5 * SLOPE - EAVE) / SLOPE
    assert found["ridge"] == pytest.approx(14 + 6.5 + 3.9 - ends, abs=1.2)
    assert found["eave"] == pytest.approx(14 + 8 + 7, abs=0.8)
    assert_nothing_is_missing(result, 126 + 21)
    assert found["rake"] == pytest.approx((9 + 9 + 6) * math.hypot(1, SLOPE), abs=1.0)


@pytest.mark.parametrize("turn", [0, 17, 45, 83])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_small_dormer_is_found(turn, seed):
    """Two faces of under 3 m2 each. Its side walls are shorter than 1 m: too short to tell
    from a valley with 15 points per m2, so the lengths are not tested here."""
    points = scan(HOUSE, lambda e, n: house(e, n, 3.6), 15, 0.03, seed, turn)
    roof = roof_from_heights(points, turned(HOUSE, turn))
    dormer = [f for f in roof.faces if Polygon(f.corners).area < 5]
    assert len(roof.faces) == 7 and len(dormer) == 2
    assert abs(dormer[0].downhill_deg - dormer[1].downhill_deg) == pytest.approx(180, abs=0.1)


def turned(shape, turn):
    return shapely.affinity.rotate(shape, turn, origin=(0, 0))


@pytest.mark.parametrize("turn", [0, 30])
def test_hips_run_straight_into_the_corners(turn):
    shape = turned(rectangle(12, 8), turn)
    roof = roof_from_heights(scan(rectangle(12, 8), hip, 10, 0.03, 4, turn), shape)
    assert len(roof.faces) == 4 and all(f.exact for f in roof.faces)
    assert sorted(len(f.corners) for f in roof.faces) == [3, 3, 4, 4]
    result = drawn(roof)
    found = lengths(result)
    assert found["ridge"] == pytest.approx(4, abs=0.4)
    assert found["hip"] == pytest.approx(4 * 4 * math.hypot(math.sqrt(2), 0.5), rel=0.03)
    assert found["valley"] == 0
    assert "planes_disagree" not in {i.code for i in result.issues}


def test_the_faces_fill_the_outline_and_do_not_overlap():
    roof = roof_from_heights(scan(HOUSE, house, 15, 0.03, 5), HOUSE)
    shapes = [Polygon(f.corners) for f in roof.faces]
    assert shapely.coverage_is_valid(shapes)
    assert shapely.union_all(shapes).symmetric_difference(HOUSE).area < 0.5


def test_the_same_points_give_the_same_faces():
    points = scan(HOUSE, house, 15, 0.03, 6)
    first, second = (roof_from_heights(points, HOUSE) for _ in range(2))
    assert [f.as_json() for f in first.faces] == [f.as_json() for f in second.faces]


def test_a_cut_through_one_face_is_no_valley():
    """The dormer lies inside the north face, which is therefore cut in two."""
    roof = roof_from_heights(scan(HOUSE, house, 15, 0.03, 1), HOUSE)
    planes = Counter(f.plane for f in roof.faces)
    assert planes.most_common(1)[0][1] == 2
    result = drawn(roof)
    # From the ridge to the dormer, and from its front to the eave, along the slope.
    ends = 4.5 - (4.4 + 1.5 * SLOPE - EAVE) / SLOPE
    cut = (ends + 4.5 - 3.9) * math.hypot(1, SLOPE)
    assert lengths(result)["pitch_break"] == pytest.approx(cut, abs=0.5)


def with_hedge(per_m2=15):
    """The house, and a hedge of 2.2 m against its east side that the survey calls building."""
    points = scan(HOUSE, house, per_m2, 0.03, 7)
    xyz, kind = points.xyz.copy(), points.kind.copy()
    kind[kind == 1] = 6
    hedge = (xyz[:, 0] > 7) & (xyz[:, 0] < 9.5) & (xyz[:, 1] > -3) & (xyz[:, 1] < 3)
    xyz[hedge, 2] = GROUND_Z + 2.2 + np.random.default_rng(1).normal(0, 0.04, hedge.sum())
    kind[hedge] = 6
    return Points(xyz, kind, points.last)


def test_a_hedge_beside_the_house_is_no_roof():
    wrong_map = rectangle(9, 14)  # so the outline is traced from the points
    roof = roof_from_heights(with_hedge(), wrong_map)
    assert roof.traced and all(f.exact for f in roof.faces)
    assert max(x for f in roof.faces for x, _ in f.corners) < 7.5
    assert sum(Polygon(f.corners).area for f in roof.faces) == pytest.approx(147, rel=0.03)


def test_a_low_flat_roof_on_the_map_stays():
    """The map knows a carport there: it is part of the building."""
    whole = shapely.union(HOUSE, shapely.box(7, -3, 9.5, 3))
    roof = roof_from_heights(with_hedge(), whole)
    assert sum(Polygon(f.corners).area for f in roof.faces) == pytest.approx(162, rel=0.02)
    assert any(f.downhill_deg is None for f in roof.faces)


def test_a_roof_that_looks_many_ways_keeps_the_usual_way():
    ring = [(6 * math.cos(a), 6 * math.sin(a)) for a in np.arange(6) * math.pi / 3]
    tent = Polygon(ring)

    def six(e, n):
        ways = np.arange(6) * math.pi / 3 + math.pi / 6
        reach = np.max([e * math.cos(w) + n * math.sin(w) for w in ways], axis=0)
        return EAVE + (6 * math.cos(math.pi / 6) - reach) * 0.5

    roof = roof_from_heights(scan(tent, six, 15, 0.02, 8), tent)
    assert len(roof.faces) == 6
    assert not any(f.exact for f in roof.faces)
    assert "exact" not in roof.faces[0].as_json()


def test_an_error_in_the_new_way_leaves_the_usual_one(monkeypatch):
    def fail(*_):
        raise ValueError("odd geometry")

    monkeypatch.setattr("app.heights.engine.regular_faces", fail)
    roof = roof_from_heights(scan(rectangle(), gable, 8), rectangle())
    assert len(roof.faces) == 2 and not roof.faces[0].exact


def test_a_rounded_ridge_is_no_face_of_its_own():
    """Old shingles and the width of the laser beam round a ridge off."""

    def rounded(e, n):
        ridge = EAVE + (4 - np.abs(n)) * 0.45
        slanted = EAVE + 4 * 0.45 - 0.13 - 0.13 * (n + 0.5)  # a strip that leans north
        return np.where((n > -0.4) & (n < 0.6), slanted, ridge)

    whole = rectangle(16, 8)
    roof = roof_from_heights(scan(whole, rounded, 15, 0.02, 9), whole)
    assert all(f.exact for f in roof.faces)
    assert len(roof.faces) == 2
