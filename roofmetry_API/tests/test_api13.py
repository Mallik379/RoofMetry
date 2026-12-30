"""API-13: roof heights and pitch."""

import json
import socket
from dataclasses import replace
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.affinity import rotate, translate
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union
from sqlalchemy import text, update
from sqlalchemy.orm import Session, sessionmaker

import app.worker as worker_module
from app.grid import grid_for
from app.heights import Points, roof_from_heights
from app.heights.engine import NO_FACES, NO_GROUND, NO_ROOF, TOO_THIN
from app.heights.gps import flown
from app.heights.planes import Plane
from app.heights.shapes import _without_holes
from app.heights.units import metres_per_unit
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Location
from app.projects import create_project
from app.rating import realign
from app.roof_heights import NO_SURVEY, UNKNOWN_UNITS, find_roof
from app.sources import SourceDown
from app.sources.lidar import KyFromAbove, Survey, Usgs3dep, height_sources, official_elevation
from app.storage import LocalStorage
from app.worker import Worker
from tests.fake_sources import kentucky
from tests.geophotos import CENTRE, building, geojson
from tests.made_heights import (
    BOTH_FEET_WKT,
    FEET_WKT,
    GROUND_Z,
    copc_file,
    ept_files,
    flat,
    gable,
    hip,
    in_projection,
    rectangle,
    scan,
)

TODAY = date(2026, 6, 30)
HOUSE = geojson(building(10, 8))
GRID = grid_for(*CENTRE, HOUSE)
FT = 0.3048006096
MARCH_2025 = 1_425_600_000 - 1e9  # adjusted time: 2025-03-10


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    real = socket.getaddrinfo

    def only_here(host, *args, **kwargs):
        assert host in ("localhost", "127.0.0.1", "::1"), "a test must not use the internet"
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", only_here)


def turn_between(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def area(faces) -> float:
    return sum(Polygon(f.corners).area for f in faces)


# --- Done when: a 6/12 gable --------------------------------------------------------------


@pytest.mark.parametrize("turn", [0, 17, 45, 90])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_gable_gives_two_opposite_faces_of_6_in_12(turn, seed):
    from shapely.affinity import rotate

    house = rotate(rectangle(), turn, origin=(0, 0))
    roof = roof_from_heights(scan(rectangle(), gable, seed=seed, turn=turn), house)
    assert roof.reason is None and len(roof.faces) == 2
    a, b = roof.faces
    assert a.pitch12 == pytest.approx(6, abs=0.1) and b.pitch12 == pytest.approx(6, abs=0.1)
    assert turn_between(a.downhill_deg, b.downhill_deg) == pytest.approx(180, abs=2)
    # Unturned, one face runs down to the north (0) and one to the south (180).
    assert min(turn_between(a.downhill_deg, -turn), turn_between(b.downhill_deg, -turn)) < 2
    assert a.points > 250 and b.points > 250
    assert area(roof.faces) == pytest.approx(80, abs=0.01)
    for face in (a, b):
        assert Polygon(face.corners).area == pytest.approx(40, abs=1.5)


@pytest.mark.parametrize("pitch", [2, 4, 9, 12, 18])
def test_other_pitches(pitch):
    roof = roof_from_heights(scan(rectangle(), lambda e, n: gable(e, n, pitch)), rectangle())
    assert [f.pitch12 for f in roof.faces] == pytest.approx([pitch] * 2, abs=0.15)


def test_a_hip_roof_has_four_faces_that_share_their_corners():
    house = rectangle(12, 8)
    roof = roof_from_heights(scan(house, hip, per_m2=12), house)
    assert len(roof.faces) == 4
    assert [f.pitch12 for f in roof.faces] == pytest.approx([6] * 4, abs=0.15)
    ways = sorted((round(f.downhill_deg / 90) % 4) for f in roof.faces)
    assert ways == [0, 1, 2, 3]
    shapes = [Polygon(f.corners) for f in roof.faces]
    whole = unary_union(shapes)
    assert whole.symmetric_difference(house).area < 0.01  # no gaps
    assert sum(s.area for s in shapes) == pytest.approx(whole.area, abs=0.01)  # no overlaps
    # A corner of one face never lies in the middle of another's side.
    for a in roof.faces:
        for b in roof.faces:
            on_border = [p for p in a.corners if Polygon(b.corners).exterior.distance(
                Polygon([p, p, p]).centroid) < 1e-4]  # fmt: skip
            assert all(min(np.hypot(*(np.subtract(p, q))) for q in b.corners) < 1e-3
                       for p in on_border)  # fmt: skip


def test_a_flat_roof_has_no_direction():
    [face] = roof_from_heights(scan(rectangle(), flat), rectangle()).faces
    assert face.pitch12 < 0.1 and face.downhill_deg is None


def test_a_lower_part_is_its_own_face():
    house = rectangle(16, 8)

    def two_levels(e, n):
        return np.where(e < 2, 7.0, 3.5)

    roof = roof_from_heights(scan(house, two_levels), house)
    assert len(roof.faces) == 2
    left, right = sorted(roof.faces, key=lambda f: min(x for x, _ in f.corners))
    assert Polygon(left.corners).area == pytest.approx(80, abs=3)
    assert left.plane.c - right.plane.c == pytest.approx(3.5, abs=0.05)


def test_a_dormer_leaves_no_hole_in_the_face_around_it():
    house = rectangle(14, 12)

    def dormer(e, n):
        z = gable(e, n, half=6)
        return np.where((np.abs(e) < 1.5) & (n > 1.5) & (n < 4.5), 8.5, z)

    roof = roof_from_heights(scan(house, dormer, per_m2=15), house)
    shapes = [Polygon(f.corners) for f in roof.faces]
    assert all(s.is_valid for s in shapes)
    assert sum(s.area for s in shapes) == pytest.approx(house.area, abs=0.05)
    assert unary_union(shapes).area == pytest.approx(house.area, abs=0.05)
    assert any(f.pitch12 < 0.3 and 5 < Polygon(f.corners).area < 14 for f in roof.faces)


def test_the_map_outline_may_lie_beside_the_points():
    """The faces come back on the map outline, where the photo's shift expects them."""
    points = scan(rectangle(), gable)
    moved = Points(points.xyz + [1.0, -0.75, 0], points.kind, points.last)
    roof = roof_from_heights(moved, rectangle())
    assert roof.off_m == pytest.approx((1.0, -0.75), abs=0.3)
    assert [f.pitch12 for f in roof.faces] == pytest.approx([6, 6], abs=0.1)
    assert [Polygon(f.corners).area for f in roof.faces] == pytest.approx([40, 40], abs=3)


def test_without_a_map_outline_it_is_traced_from_the_points():
    roof = roof_from_heights(scan(rectangle(), gable, turn=20), None, (0.5, 0.5))
    assert roof.traced and len(roof.faces) == 2
    assert area(roof.faces) == pytest.approx(80, rel=0.1)
    assert [f.pitch12 for f in roof.faces] == pytest.approx([6, 6], abs=0.1)


def surveyed(house, roof=gable, **kw) -> Points:
    """Points of a survey that names buildings, as most do."""
    points = scan(house, roof, **kw)
    return Points(points.xyz, np.where(points.kind == 1, 6, points.kind), points.last)


WRONG = Polygon([(-9, -2), (-3, -7), (0, -3), (3, -6), (5, 0), (3, 5), (0, 1), (-6, 4)])


def test_a_map_outline_that_is_clearly_wrong_is_replaced():
    house = rectangle(12, 8)
    roof = roof_from_heights(surveyed(house, turn=20), WRONG)
    assert roof.traced and roof.off_m == (0.0, 0.0) and len(roof.faces) == 2
    true = rotate(house, 20, origin=(0, 0))
    assert roof.outline.symmetric_difference(true).area < 0.08 * true.area
    assert area(roof.faces) == pytest.approx(96, rel=0.06)


@pytest.mark.parametrize(
    ("map_outline", "why"),
    [
        (rectangle(12, 8), "it fits"),
        (rectangle(13, 9), "a little too large"),
        (translate(rectangle(12, 8), 1.5, -1), "only beside its place"),
        (rectangle(6, 8), "one house of a pair: the points show both"),
        (MultiPolygon([rectangle(12, 8), translate(rectangle(4, 4), 15, 0)]), "several parts"),
    ],
)
def test_a_map_outline_is_kept_in_every_other_case(map_outline, why):
    roof = roof_from_heights(surveyed(rectangle(12, 8)), map_outline)
    assert roof.outline is None and not roof.traced, why


def test_points_without_a_building_class_never_replace_the_map():
    """They may just as well be a tree."""
    assert roof_from_heights(scan(rectangle(12, 8), gable), WRONG).outline is None


def test_a_hole_as_small_as_a_dot_does_not_stop_the_search():
    dot = [(2, 2), (2.00001, 2), (2.00001, 2.00001)]
    shape = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)], [dot])
    [whole] = _without_holes(shape, Plane(0.5, 0.0, 0.0))
    assert not whole.interiors and whole.area == pytest.approx(100)


def test_a_house_of_two_buildings():
    a = Polygon([(-9, -4), (-1, -4), (-1, 4), (-9, 4)])
    b = Polygon([(2, -4), (10, -4), (10, 4), (2, 4)])
    both = MultiPolygon([a, b])
    roof = roof_from_heights(scan(both, gable), both)
    assert len(roof.faces) == 4 and area(roof.faces) == pytest.approx(128, abs=0.1)


def test_leaves_over_part_of_the_roof_do_not_change_the_pitch():
    points = scan(rectangle(), gable, per_m2=12)
    rng = np.random.default_rng(5)
    xy = rng.uniform((1, 0), (6, 5), (400, 2))
    leaves = np.column_stack([xy, GROUND_Z + rng.uniform(5, 11, 400)])
    mixed = Points(
        np.vstack([points.xyz, leaves]),
        np.concatenate([points.kind, np.ones(400)]),
        np.concatenate([points.last, rng.random(400) < 0.4]),
    )
    roof = roof_from_heights(mixed, rectangle())
    assert [f.pitch12 for f in roof.faces[:2]] == pytest.approx([6, 6], abs=0.1)


def test_the_same_points_always_give_the_same_answer():
    points = scan(rectangle(12, 8), hip)
    before = points.xyz.copy()
    first = roof_from_heights(points, rectangle(12, 8))
    assert first == roof_from_heights(points, rectangle(12, 8))
    assert np.array_equal(points.xyz, before)


# --- Done when: no heights, or too thin: a reason, never a made-up pitch -------------------


def test_too_few_points():
    roof = roof_from_heights(scan(rectangle(), gable, per_m2=1.0), rectangle())
    assert roof.faces == [] and roof.reason == TOO_THIN


def test_nothing_stands_there():
    roof = roof_from_heights(scan(Polygon(), gable), rectangle())
    assert roof.faces == [] and roof.reason == NO_ROOF
    assert roof_from_heights(scan(Polygon(), gable), None).reason == NO_ROOF


def test_only_a_tree():
    rng = np.random.default_rng(3)
    roof = roof_from_heights(scan(rectangle(), lambda e, n: rng.uniform(3, 9, len(e))), rectangle())
    assert roof.faces == [] and roof.reason == NO_FACES


def test_no_points_at_all_or_no_ground():
    nothing = Points(np.zeros((0, 3)), np.zeros(0), np.zeros(0, bool))
    assert roof_from_heights(nothing, rectangle()).reason == NO_GROUND
    points = scan(rectangle(), gable)
    unnamed = Points(points.xyz, np.ones(len(points.kind)), points.last)
    assert roof_from_heights(unnamed, rectangle()).reason == NO_GROUND


# --- units and dates ----------------------------------------------------------------------


@pytest.mark.parametrize("official", [15, 60, 290, 2000])
def test_feet_and_metres_are_told_apart(official):
    assert metres_per_unit(official + 1.0, official) == 1.0
    assert metres_per_unit((official + 1.0) / 0.3048, official) == 0.3048


def test_a_doubtful_unit_is_not_guessed():
    assert metres_per_unit(0.4, 0.3) is None  # by the sea both fit
    assert metres_per_unit(500, 290) is None  # neither fits


def test_flight_dates():
    day = date(2025, 3, 10)
    assert flown(np.full(50, MARCH_2025), TODAY) == (day, day)
    assert flown(np.full(50, MARCH_2025 + 1e9), TODAY) == (day, day)
    assert flown(np.full(50, 489_742.4), TODAY) is None  # seconds of a week: no date
    assert flown(np.full(50, 9e8), TODAY) is None  # in the future
    assert flown(np.array([np.nan]), TODAY) is None and flown(np.array([]), TODAY) is None
    # A few points with a broken clock change nothing.
    assert flown(np.r_[np.full(500, MARCH_2025), 0.0, 5e8], TODAY) == (day, day)


# --- the files ----------------------------------------------------------------------------


class Web:
    """Files by address, whole or in parts."""

    def __init__(self, files=None, down=()):
        self.files, self.down, self.asked = files or {}, down, []

    def get(self, source, url, params, timeout):
        self.asked.append(url)
        if any(d in url for d in self.down):
            raise SourceDown(source)
        for end, data in self.files.items():
            if url.endswith(end):
                return data, "application/json"
        raise SourceDown(source)

    def get_part(self, source, url, start, length, timeout):
        data, _ = self.get(source, url, {}, timeout)
        return data[start : start + length], len(data)


def ky_tile(z_unit, wkt, roof=gable, gps=MARCH_2025, **kw) -> bytes:
    points = scan(rectangle(), roof, size=60, **kw)
    return copc_file(
        in_projection(points, "EPSG:3089", GRID, z_unit), points.kind, points.last, gps, wkt
    )


def ky_index(**years) -> bytes:
    row = {"tilename": "N1E1"}
    for phase in (2, 3):
        year = years.get(f"p{phase}")
        row[f"phase{phase}_year"] = str(year) if year else "Not Acquired Yet"
        row[f"phase{phase}_aws_url"] = f"https://x/p{phase}.copc.laz" if year else None
    return json.dumps({"features": [{"attributes": row}]}).encode()


def ky(files, down=()) -> KyFromAbove:
    web = Web(files, down)
    source = KyFromAbove(get=web.get, get_part=web.get_part)
    source.web = web
    return source


def usgs(files, down=(), folder=None) -> Usgs3dep:
    web = Web(files, down)
    source = Usgs3dep(get=web.get, get_part=web.get_part, folder=folder)
    source.web = web
    return source


def areas(*names) -> bytes:
    lon, lat = CENTRE
    box = [[lon - 1, lat - 1], [lon + 1, lat - 1], [lon + 1, lat + 1], [lon - 1, lat + 1]]
    here = {"type": "Polygon", "coordinates": [[*box, box[0]]]}
    away = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    return json.dumps(
        {
            "features": [
                {"properties": {"name": n, "url": f"https://x/{n}/ept.json"}, "geometry": g}
                for n, g in [*((n, here) for n in names), ("Elsewhere_2024", away)]
            ]
        }
    ).encode()


def usgs_files(z_unit=1.0, name="KY_Test_2019", gps=MARCH_2025, roof=gable, **kw) -> dict:
    points = scan(rectangle(), roof, size=60, **kw)
    xyz = in_projection(points, "EPSG:3857", GRID, z_unit)
    files = ept_files(xyz, points.kind, points.last, gps)
    return {f"{name}/{k}": v for k, v in files.items()}


def search(*sources, official=GROUND_Z, **kw):
    def elevation(lon, lat):
        if official == "down":
            raise SourceDown("usgs-elevation")
        assert (lon, lat) == CENTRE
        return official

    house = kw.pop("house", HOUSE)
    grid = grid_for(*CENTRE, house)
    return find_roof(
        *CENTRE, grid, house, list(sources), (0,), today=TODAY, elevation=elevation, **kw
    )


def is_the_gable(found) -> bool:
    assert [f.pitch12 for f in found.roof.faces] == pytest.approx([6, 6], abs=0.1)
    ways = sorted(min(f.downhill_deg, 360 - f.downhill_deg) for f in found.roof.faces)
    assert ways == pytest.approx([0, 180], abs=2)
    assert area(found.roof.faces) == pytest.approx(80, abs=0.1)
    return True


def test_a_kentucky_file_in_feet():
    source = ky({"/query": ky_index(p3=2025), "p3.copc.laz": ky_tile(FT, BOTH_FEET_WKT)})
    found = search(source, official="down")  # the file names its unit: nobody is asked
    assert is_the_gable(found)
    assert found.as_json() | {"faces": 0} == {
        "provider": "kyfromabove-lidar-p3",
        "captured": "2025-03-10",
        "captured_from": "2025-03-10",
        "captured_to": "2025-03-10",
        "attribution": "Commonwealth of Kentucky, KyFromAbove",
        "outline": "map",
        "beside_m": found.as_json()["beside_m"],
        "faces": 0,
        "above": {"rim": [], "objects": []},
        "ground_m": pytest.approx(GROUND_Z, abs=0.02),
        "ground_fall_m": pytest.approx(0, abs=0.15),
    }
    json.dumps(found.as_json())  # plain numbers only


def test_heights_in_feet_that_nobody_named():
    """Seen in Kentucky's real 2019 files. Read as metres this roof would be 20 in 12."""
    source = ky({"/query": ky_index(p2=2019), "p2.copc.laz": ky_tile(FT, FEET_WKT)})
    assert is_the_gable(search(source))
    # When the unit cannot be told there is no pitch at all.
    unknown = search(source, official=None)
    assert unknown.roof is None and unknown.reason == UNKNOWN_UNITS and unknown.as_json() == {}
    assert search(source, official=700.0).reason == UNKNOWN_UNITS


def test_only_the_blocks_around_the_building_are_read():
    source = ky({"/query": ky_index(p3=2025), "p3.copc.laz": ky_tile(FT, BOTH_FEET_WKT)})
    far = KyFromAbove(get=source.web.get, get_part=source.web.get_part)
    grid = grid_for(CENTRE[0] + 0.01, CENTRE[1], None)
    assert far.fetch(Survey("x", ("https://x/p3.copc.laz",)), grid, TODAY) is None
    heights = source.fetch(Survey("x", ("https://x/p3.copc.laz",)), GRID, TODAY)
    half_w, half_h = GRID.width_px * GRID.m_per_px / 2, GRID.height_px * GRID.m_per_px / 2
    assert np.abs(heights.xyz[:, 0]).max() <= half_w and np.abs(heights.xyz[:, 1]).max() <= half_h
    assert len(heights.xyz) == pytest.approx(8 * 4 * half_w * half_h, rel=0.1)  # none lost


def test_a_week_clock_leaves_the_year_of_the_index():
    tile = ky_tile(FT, BOTH_FEET_WKT, gps=300_000.0)
    found = search(ky({"/query": ky_index(p3=2025), "p3.copc.laz": tile})).as_json()
    assert found["captured"] is None
    assert (found["captured_from"], found["captured_to"]) == ("2025-01-01", "2025-12-31")


@pytest.mark.parametrize("z_unit", [1.0, FT])
def test_a_usgs_survey(z_unit):
    source = usgs({"resources.geojson": areas("KY_Test_2019")} | usgs_files(z_unit))
    found = search(source)
    assert is_the_gable(found)
    assert found.as_json()["provider"] == "usgs-3dep:KY_Test_2019"
    assert found.as_json()["captured"] == "2025-03-10"
    assert not any("9-9-9" in url for url in source.web.asked)


def test_usgs_surveys_newest_first():
    names = ("KY_FullState", "KY_Old_2012", "VT_Statewide_2_A23", "X_2015_LAS_2017")
    listed = usgs({"resources.geojson": areas(*names)}).list_surveys(*CENTRE)
    assert [(s.provider.split(":")[1], s.order) for s in listed] == [
        ("VT_Statewide_2_A23", 2023), ("X_2015_LAS_2017", 2015), ("KY_Old_2012", 2012),
    ]  # fmt: skip


def test_the_list_of_areas_is_kept_and_an_old_one_is_better_than_none(tmp_path):
    import os

    source = usgs({"resources.geojson": areas("KY_Test_2019")}, folder=tmp_path / "u")
    assert len(source.list_surveys(*CENTRE)) == 1 and len(source.list_surveys(*CENTRE)) == 1
    assert len(source.web.asked) == 1
    os.utime(tmp_path / "u" / "areas.geojson", (0, 0))
    source.web.down = ("resources",)
    assert len(source.list_surveys(*CENTRE)) == 1
    with pytest.raises(SourceDown):
        usgs({}, down=("resources",), folder=tmp_path / "empty").list_surveys(*CENTRE)


def test_the_newest_flight_that_shows_the_roof_is_used():
    thin = usgs_files(name="KY_New_2024", per_m2=1.0)
    good = usgs_files(name="KY_Old_2019")
    source = usgs({"resources.geojson": areas("KY_Old_2019", "KY_New_2024")} | thin | good)
    found = search(source)
    assert is_the_gable(found) and found.survey.provider.endswith("KY_Old_2019")


def test_a_roof_that_is_gone_is_not_taken_from_an_older_flight():
    gone = usgs_files(name="KY_New_2024", roof=lambda e, n: np.zeros(len(e)))
    source = usgs(
        {"resources.geojson": areas("KY_Old_2019", "KY_New_2024")}
        | gone
        | usgs_files(name="KY_Old_2019")
    )
    found = search(source)
    assert found.roof is None and found.reason == NO_ROOF


def test_no_survey_and_a_source_that_is_down_are_different_things():
    none = search(usgs({"resources.geojson": areas()}))
    assert none.roof is None and none.down == [] and none.as_json() == {}
    assert none.reason in (None, NO_SURVEY)
    assert "no laser heights" in none.note() and "Enter the pitch" in none.note()
    assert search().note() == none.note()
    down = search(usgs({}, down=("resources",)))
    assert down.roof is None and down.down == ["usgs-3dep"]


def test_when_the_newer_source_is_down_the_other_is_used():
    files = {"resources.geojson": areas("KY_Test_2019")} | usgs_files()
    found = search(ky({}, down=("query",)), usgs(files))
    assert is_the_gable(found) and found.down == ["kyfromabove-lidar"]


@pytest.mark.parametrize("bad", [b"", b"<html>busy</html>" * 100, b"LASF" + b"\0" * 9000])
def test_a_broken_file_is_a_source_that_is_down(bad):
    source = ky({"/query": ky_index(p3=2025), "p3.copc.laz": bad})
    found = search(source)
    assert found.roof is None and found.down == ["kyfromabove-lidar"]


def test_a_file_that_ends_early_is_never_half_a_roof():
    whole = ky_tile(FT, BOTH_FEET_WKT)
    source = ky({"/query": ky_index(p3=2025), "p3.copc.laz": whole})
    real = source.get_part

    def cut(name, url, start, length, timeout):
        data, size = real(name, url, start, length, timeout)
        return (data[:-5] if start > 0 and length > 1000 else data), size

    source.get_part = cut
    found = search(source)
    assert found.roof is None and found.down


def test_the_official_elevation():
    def says(answer):
        return lambda source, url, params, timeout: (answer, "application/json")

    assert official_elevation(*CENTRE, get=says(b'{"samples": [{"value": "289.85"}]}')) == 289.85
    assert official_elevation(*CENTRE, get=says(b'{"samples": []}')) is None
    for bad in (b"busy", b'{"error": 1}', b'{"samples": [{"value": "NoData"}]}'):
        with pytest.raises(SourceDown):
            official_elevation(*CENTRE, get=says(bad))


def test_every_source_says_what_it_must(tmp_path):
    for source in height_sources(tmp_path):
        assert source.name and source.area and source.licence and source.attribution
        assert source.offers == ("heights",)
        assert source.covers(*CENTRE) and not source.covers(2.35, 48.85)  # Paris


# --- the worker ---------------------------------------------------------------------------


@pytest.fixture
def client(engine, tmp_path, sign_in):
    yield sign_in(TestClient(create_app(engine, LocalStorage(tmp_path / "data"))))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def new_project(engine, house=HOUSE):
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Lot 7")
        s.add(
            Location(
                project_id=project.id,
                label="221 Secret Lane",
                lon=CENTRE[0],
                lat=CENTRE[1],
                match="exact",
                geocoder="overture",
                building=house,
            )
        )
        s.commit()
        return project.id


def prepare(engine, tmp_path, *sources, photos=None):
    sessions = sessionmaker(engine, expire_on_commit=False)
    Worker(
        sessions,
        LocalStorage(tmp_path / "data"),
        photos or [kentucky(years=(2024,))],
        waits=(0,),
        today=lambda: TODAY,
        height_sources=list(sources),
        elevation=lambda lon, lat: GROUND_Z,
    ).work_one()


def good_kentucky():
    return ky({"/query": ky_index(p3=2025), "p3.copc.laz": ky_tile(FT, BOTH_FEET_WKT)})


def test_the_worker_stores_the_faces(client, engine, tmp_path, caplog):
    project_id = new_project(engine)
    prepare(engine, tmp_path, good_kentucky())
    body = client.get(f"/api/projects/{project_id}").json()
    assert body["location"]["prep"] == {"status": "ready", "step": "", "error": None}
    assert body["location"]["heights"] == {
        "provider": "kyfromabove-lidar-p3",
        "captured": "2025-03-10",
        "captured_from": "2025-03-10",
        "captured_to": "2025-03-10",
        "attribution": "Commonwealth of Kentucky, KyFromAbove",
    }
    with Session(engine) as s:
        faces = s.get(Location, project_id).heights["faces"]
    assert [f["pitch12"] for f in faces] == pytest.approx([6, 6], abs=0.1)
    # Drawn on the photo at once, also when that is not a good one (API-14).
    assert body["revision"] == 1 and len(body["outline"]["sections"]) == 2
    assert "Secret" not in caplog.text


def test_a_photo_is_laid_on_the_better_outline(client, engine, tmp_path, monkeypatch):
    """Shifts found with a wrong map outline are found again."""
    project_id = new_project(engine)
    traced = rectangle(12, 9)
    real = worker_module.find_roof

    def with_outline(*args, **kw):
        found = real(*args, **kw)
        found.roof = replace(found.roof, outline=traced)
        return found

    seen = []

    def spy(rating, gray, rings, *scale):
        seen.append(rings)
        return rating | {"shift_px": [7, -4]}

    monkeypatch.setattr(worker_module, "find_roof", with_outline)
    monkeypatch.setattr(worker_module, "realign", spy)
    prepare(engine, tmp_path, good_kentucky())
    [image] = client.get(f"/api/projects/{project_id}").json()["images"]
    assert image["rating"]["shift_px"] == [7, -4]
    [rings] = seen  # along the ridge too, not only the outer border
    assert len(rings) == 2
    size = sum(Polygon(r).area for r in rings) * grid_for(*CENTRE, HOUSE).m_per_px ** 2
    assert size == pytest.approx(80, rel=0.03)


def test_ridges_place_the_roof_where_trees_hide_the_border():
    """The photo shows only ridge and hips, 12 pixels right of and 8 below the map."""
    a, b, c, d, r, s = (100, 100), (340, 100), (340, 260), (100, 260), (180, 180), (260, 180)
    faces = [np.array(f, float) for f in ((a, b, s, r), (b, c, s), (c, d, r, s), (d, a, r))]
    # Every side has its own brightness, and goes on past the border: that is not to be seen.
    y, x = np.mgrid[0:400, 0:480] + 0.5
    x, y = x - 12, y - 8
    side = np.argmin([y - 100, 340 - x, 260 - y, x - 100], axis=0)
    leaves = np.random.default_rng(4).normal(0, 12, side.shape)
    photo = (np.array([60, 120, 190, 140])[side] + leaves).clip(0, 255).astype(np.uint8)
    before = {"shift_px": [-40, 0], "reasons": ["coarse", "not_aligned"], "score": 40}
    after = realign(before, photo, faces, 0.05, 0.05)
    assert after["shift_px"] == pytest.approx([12, 8], abs=2)
    assert after["reasons"] == ["coarse"] and after["score"] == 40
    empty = realign(before, np.full((400, 480), 90, np.uint8), faces, 0.05, 0.05)
    assert empty["shift_px"] == [0, 0] and "not_aligned" in empty["reasons"]


def test_no_heights_is_ready_with_a_sentence(client, engine, tmp_path):
    project_id = new_project(engine)
    prepare(engine, tmp_path, usgs({"resources.geojson": areas()}))
    location = client.get(f"/api/projects/{project_id}").json()["location"]
    assert location["heights"] is None and location["prep"]["status"] == "ready"
    assert "Enter the pitch of each section yourself" in location["prep"]["error"]


def test_heights_down_keeps_the_photos_and_can_be_tried_again(client, engine, tmp_path):
    project_id = new_project(engine)
    url = f"/api/projects/{project_id}"
    prepare(engine, tmp_path, ky({}, down=("query",)))
    body = client.get(url).json()
    assert body["location"]["prep"]["status"] == "failed"
    assert body["location"]["prep"]["step"] == "heights"
    assert "heights could not be read" in body["location"]["prep"]["error"]
    assert len(body["images"]) == 1

    assert client.post(f"{url}/prepare").status_code == 202
    photos = kentucky(years=(2024,))
    prepare(engine, tmp_path, good_kentucky(), photos=[photos])
    after = client.get(url).json()
    assert after["location"]["prep"] == {"status": "ready", "step": "", "error": None}
    assert after["location"]["heights"]["provider"] == "kyfromabove-lidar-p3"
    assert after["images"] == body["images"] and photos.calls == []


def test_a_note_about_photos_survives_the_heights_step(client, engine, tmp_path):
    from tests.fake_sources import county

    project_id = new_project(engine)
    photos = [kentucky(years=(2024,)), county(always_down=True)]
    prepare(engine, tmp_path, usgs({"resources.geojson": areas()}), photos=photos)
    error = client.get(f"/api/projects/{project_id}").json()["location"]["prep"]["error"]
    assert "Fake county" in error and "Enter the pitch" in error


def test_a_worker_that_was_replaced_stores_no_heights(client, engine, tmp_path):
    project_id = new_project(engine)
    source = good_kentucky()
    real = source.list_surveys

    def taken_over(lon, lat):
        with engine.begin() as conn:
            conn.execute(update(Location).values(prep_attempts=Location.prep_attempts + 1))
        return real(lon, lat)

    source.list_surveys = taken_over
    prepare(engine, tmp_path, source)
    with Session(engine) as s:
        assert s.get(Location, project_id).heights == {}


def test_odd_geometry_does_not_stop_the_project(client, engine, tmp_path, monkeypatch):
    def fail(*args):
        raise ValueError("odd")

    monkeypatch.setattr("app.roof_heights.roof_from_heights", fail)
    project_id = new_project(engine)
    prepare(engine, tmp_path, good_kentucky())
    prep = client.get(f"/api/projects/{project_id}").json()["location"]["prep"]
    assert prep["status"] == "ready" and "clear roof faces" in prep["error"]
