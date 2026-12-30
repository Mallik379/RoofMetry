"""Fewer and straighter faces for the automatic drawing (app/heights/simplify.py)."""

import random
from itertools import pairwise

import pytest
import shapely
from shapely.geometry import Polygon

from app.heights.simplify import simplify
from tests.roofs import GABLE, HIP, WING


def face(name, *corners):
    return {"name": name, "corners": list(corners)}


def of(roof) -> list[dict]:
    at = roof["corners"]
    return [face(n, *(at[c] for c in ids)) for n, ids in roof["sections"].items()]


def shapes(faces) -> list[Polygon]:
    return [Polygon(f["corners"]) for f in faces]


def jagged(seed=1, swing=0.4) -> list[tuple]:
    """A ragged border from (0, 5) to (20, 5)."""
    rng = random.Random(seed)
    return [(0, 5), *((x, 5 + rng.uniform(-swing, swing)) for x in range(1, 20)), (20, 5)]


@pytest.mark.parametrize("roof", [GABLE, HIP, WING])
def test_a_plain_roof_stays_as_it_is(roof):
    before = of(roof)
    after = simplify(before)
    assert [f["name"] for f in after] == [f["name"] for f in before]
    for a, b in zip(shapes(after), shapes(before), strict=True):
        assert a.symmetric_difference(b).area < 0.01


@pytest.mark.parametrize("seed", range(5))
def test_a_ragged_border_becomes_one_straight_line(seed):
    ridge = jagged(seed)
    after = simplify(
        [face("N", (0, 0), (20, 0), *ridge[::-1]), face("S", *ridge, (20, 10), (0, 10))]
    )
    assert [len(f["corners"]) for f in after] == [4, 4]
    assert [s.area for s in shapes(after)] == pytest.approx([100, 100])


def test_a_small_dormer_goes_to_the_face_around_it():
    ridge = [(0, 5), (20, 5)]
    north = face("N", (0, 0), (8, 0), (8, 2), (10, 2), (10, 0), (20, 0), *ridge[::-1])
    after = simplify(
        [north, face("S", *ridge, (20, 10), (0, 10)), face("D", (8, 0), (10, 0), (10, 2), (8, 2))]
    )
    assert [f["name"] for f in after] == ["N", "S"]
    assert [s.area for s in shapes(after)] == pytest.approx([100, 100])


def test_a_porch_of_its_own_is_kept():
    porch = face("P", (30, 0), (32, 0), (32, 2), (30, 2))  # touches nothing
    after = simplify([*of(GABLE), porch])
    assert [f["name"] for f in after] == ["A", "B", "P"]


def test_a_border_that_ends_beside_a_corner_ends_in_it():
    after = simplify([
        face("W", (0, 0), (10, 0), (10.4, 4), (10, 4), (10, 10), (0, 10)),
        face("E", (10, 0), (20, 0), (20, 4), (10.4, 4)),
    ])  # fmt: skip
    corners = [set(f["corners"]) for f in after]
    assert corners[0] & corners[1] == {(10, 0), (10, 4)}


@pytest.mark.parametrize("seed", range(20))
def test_nothing_is_lost_and_nothing_overlaps(seed):
    """A roof cut into random strips with ragged borders on both sides of a ridge."""
    rng = random.Random(seed)
    ridge = jagged(seed)
    faces = []
    for name, y in (("N", 0), ("S", 10)):
        cuts = [0, *sorted(rng.sample(range(1, 20), 5)), 20]
        for a, b in pairwise(cuts):
            faces.append(face(f"{name}{a}", (a, y), *ridge[a : b + 1], (b, y)))
    after = shapes(simplify(faces))
    assert len(after) <= len(faces)
    assert shapely.coverage_is_valid(after) and all(s.is_valid for s in after)
    assert shapely.union_all(after).symmetric_difference(shapely.box(0, 0, 20, 10)).area < 1e-6


def test_faces_that_overlap_are_left_alone():
    faces = [
        face("A", (0, 0), (10, 0), (10, 8), (0, 8)),
        face("B", (5, 0), (15, 0), (15, 8), (5, 8)),
    ]
    assert simplify(faces) == faces
    assert simplify([]) == []


def test_a_sliver_does_not_stop_the_cleaning():
    """A face that crosses itself by a hair, and a gap as thin: both on real roofs."""
    ridge = jagged()
    north = [(0, 0), (12, 0), (12.001, -0.001), (12.001, 0.001), (12, 0), (20, 0)]
    south = [(x, y + 0.002) if x == 10 else (x, y) for x, y in ridge]
    faces = [face("N", *north, *ridge[::-1]), face("S", *south, (20, 10), (0, 10))]
    assert not Polygon(faces[0]["corners"]).is_valid
    after = shapes(simplify(faces, mend=True))
    assert [len(s.exterior.coords) - 1 for s in after] == [4, 4]
    assert all(s.is_valid for s in after) and shapely.coverage_is_valid(after)
    assert sum(s.area for s in after) == pytest.approx(200, abs=0.05)


def test_faces_that_really_overlap_are_left_alone():
    faces = [face("A", (0, 0), (6, 0), (6, 5), (0, 5)), face("B", (4, 0), (9, 0), (9, 5), (4, 5))]
    assert simplify(faces) == faces and simplify(faces, mend=True) == faces
