"""API-22: commercial roofs."""

import json
import time

import numpy as np
import pytest
from shapely.geometry import box

from app.engine import Outline, measure
from app.heights import roof_from_heights
from app.heights.above import above_roof
from app.reports.product import product_pdf
from app.takeoffs import Roof
from tests.made_heights import BOTH_FEET_WKT, copc_file, flat, in_projection, rectangle, scan
from tests.roofs import WING, outline
from tests.test_api13 import FT, GRID, MARCH_2025, ky, ky_index, search
from tests.test_api18 import facts, pages
from tests.test_api20 import codes, roof, run, values
from tests.test_api21 import client, confirmed, storage  # noqa: F401

FLAT = {
    "corners": {"a": (0, 0), "b": (40, 0), "c": (40, 25), "d": (0, 25)},
    "sections": {"F": ["a", "b", "c", "d"]},
    "low_edges": {"F": ["a", "b"]},
}
ROUND = ["a|b", "b|c", "c|d", "a|d"]


def flat_roof(pitch12=0) -> Roof:
    return roof(FLAT, pitch12=pitch12)


def line(result, key):
    return next(x for x in result.lines if x.key == key)


def at(x, y) -> list[float]:
    return [1000 + x / 0.05, 1000 + y / 0.05]


def square(x, y, size) -> dict:
    return {"points": [at(x, y), at(x + size, y), at(x + size, y + size), at(x, y + size)]}


# --- Done when ------------------------------------------------------------------------------


def test_the_flat_roof_with_a_parapet_all_round():
    walls = [{"edge": e, "height_m": 1} for e in ROUND]
    result = run("commercial", flat_roof(), parapets=walls, objects=[])
    got = values(result)
    assert got["field"] == pytest.approx(1000)
    assert got["parapet_area"] == pytest.approx(130)
    assert got["membrane"] == pytest.approx(1243)
    assert line(result, "membrane").status == "calculated"


# --- the parts ------------------------------------------------------------------------------


def test_objects_get_a_curb():
    result = run(
        "commercial", flat_roof(), parapets=[], objects=[square(5, 5, 2), square(20, 9, 3)]
    )
    got = values(result)
    assert got["objects"] == 2 and got["curbs"] == pytest.approx(20 * 0.2)
    assert got["membrane"] == pytest.approx((1000 + 4) * 1.1)
    assert codes(result) == []
    much = run("commercial", flat_roof(), parapets=[], objects=[square(1, 1, 18)])
    assert codes(much) == ["many_objects"] and much.issues[0].level == "info"
    gone = run("commercial", flat_roof(), parapets=[], objects=[square(90, 90, 2)])
    assert codes(gone) == ["object_lost"] and values(gone)["objects"] == 0


def test_the_fall_and_its_direction():
    result = run("commercial", flat_roof(0.2))
    [fall] = result.drawing["falls"]
    assert (fall["fall_in_per_ft"], fall["bearing_deg"], fall["little_fall"]) == (0.2, 0, True)
    assert values(result)["little_fall"] == pytest.approx(1000, abs=0.2)
    assert values(run("commercial", flat_roof(0.25)))["little_fall"] == 0
    steep = run("commercial", flat_roof(2))
    assert values(steep)["field"] == 0
    assert line(steep, "membrane").status == "unavailable"


def test_unknown_things_are_unavailable():
    result = run("commercial", flat_roof())
    for key in ("parapet_area", "objects", "drains", "level_1_height"):
        assert (line(result, key).value, line(result, key).status) == (None, "unavailable")
    typed = run(
        "commercial", flat_roof(), drains=[{"x": 1100, "y": 1100}],
        level_heights=[{"section": "sF", "height_m": 9}],
    )  # fmt: skip
    assert values(typed)["drains"] == 1 and values(typed)["level_1_height"] == 9


def test_levels_are_sections_that_touch():
    def split(data):
        c = data["corners"]
        c |= {"m": {"x": 1400, "y": c["a"]["y"]}, "n": {"x": 1400, "y": c["c"]["y"]}}
        first = data["sections"][0]
        first["corners"], first["low_edge"] = ["a", "m", "n", "d"], ["a", "m"]
        second = {"id": "sG", "label": "G", "corners": ["m", "b", "c", "n"], "pitch12": 0}
        data["sections"].append(second | {"low_edge": ["b", "m"]})

    one = run("commercial", roof(FLAT, split, pitch12=0))
    assert [len(x["sections"]) for x in one.drawing["levels"]] == [2]

    def step(data):
        split(data)
        data["edge_notes"] = {"m|n": {"type": "wall_flashing", "review": None}}

    two = run("commercial", roof(FLAT, step, pitch12=0))
    assert [x["area_m2"] for x in two.drawing["levels"]] == pytest.approx([500, 500])


# --- proposals from the heights --------------------------------------------------------------


def shop(e, n):
    """Flat at 5 m, a wall of 0.8 m on three sides, and a box of 2 by 2 by 1.2 m."""
    high = np.full(len(e), 5.0)
    high[(np.abs(e) > 11.6) | (n > 7.6)] += 0.8
    high[(np.abs(e - 3) < 1) & (np.abs(n) < 1)] += 1.2
    return high


def test_walls_and_objects_from_the_points():
    points = scan(rectangle(24, 16), shop, size=25, per_m2=12)
    house = box(-12, -8, 12, 8)
    faces = roof_from_heights(points, house).faces
    above = above_roof(points, faces, (0, 0))
    [thing] = above["objects"]
    xs, ys = zip(*thing["corners"], strict=True)
    assert (sum(xs) / 4, sum(ys) / 4) == pytest.approx((3, 0), abs=0.3)
    assert thing["height_m"] == pytest.approx(1.2, abs=0.1)
    assert above["rim"] and all(h == pytest.approx(0.8, abs=0.12) for *_, h in above["rim"])
    assert not any(y < -7 and abs(x) < 11 for x, y, _ in above["rim"])  # no wall in the south
    assert len(json.dumps(above)) < 20_000


def test_a_plain_roof_has_nothing_on_it():
    points = scan(rectangle(), flat, size=20)
    above = above_roof(points, roof_from_heights(points, box(-5, -4, 5, 4)).faces, (0, 0))
    assert above == {"rim": [], "objects": []}


def test_a_shop_from_its_address(client, engine, storage):  # noqa: F811

    points = scan(rectangle(10, 8), small_shop, size=60, per_m2=12)
    tile = copc_file(
        in_projection(points, "EPSG:3089", GRID, FT), points.kind, points.last, MARCH_2025,
        BOTH_FEET_WKT,
    )  # fmt: skip
    source = ky({"/query": ky_index(p3=2025), "p3.copc.laz": tile})
    root = confirmed(client, engine, storage, source)
    got = client.put(f"{root}/takeoffs/commercial", json={}).json()["result"]
    status = {x["key"]: (x["value"], x["status"]) for x in got["lines"]}
    assert status["objects"] == (1, "proposed")
    # The north side, which the automatic drawing made of two borders, and no other one.
    corners = client.get(root).json()["outline"]["corners"]
    top = min(c["y"] for c in corners.values())
    for wall in got["drawing"]["parapets"]:
        assert {corners[c]["y"] for c in wall["edge"].split("|")} == {top}
    assert got["drawing"]["parapets"][0]["height_m"] == pytest.approx(0.8, abs=0.1)
    assert status["parapet_length"][0] == pytest.approx(10, abs=0.3)
    assert status["level_1_height"][0] == pytest.approx(4, abs=0.1)
    # A person removes the object and keeps the wall.
    mine = {"objects": [], "parapets": got["drawing"]["parapets"]}
    after = client.put(f"{root}/takeoffs/commercial", json=mine).json()["result"]
    status = {x["key"]: (x["value"], x["status"]) for x in after["lines"]}
    assert status["objects"] == (0, "calculated") and status["membrane"][1] == "calculated"


def small_shop(e, n):
    high = np.full(len(e), 4.0)
    high[n > 3.6] += 0.8
    high[(np.abs(e) < 1) & (np.abs(n + 1) < 1)] += 1.0
    return high


# --- a very large roof ------------------------------------------------------------------------


def large(columns=20, rows=15) -> dict:
    """300 sections over 40,000 m², at 0.1 m per pixel."""
    w, h = 250 / columns, 160 / rows
    corners = {
        f"c{i}_{k}": {"x": 100 + i * w / 0.1, "y": 100 + k * h / 0.1}
        for i in range(columns + 1)
        for k in range(rows + 1)
    }
    sections = [
        {
            "id": f"s{i}_{k}",
            "label": f"{i}-{k}",
            "corners": [f"c{i}_{k}", f"c{i + 1}_{k}", f"c{i + 1}_{k + 1}", f"c{i}_{k + 1}"],
            "pitch12": 0.25,
            "low_edge": [f"c{i}_{k}", f"c{i + 1}_{k}"],
        }
        for i in range(columns)
        for k in range(rows)
    ]
    references = [
        {"id": "r1", "a": {"x": 100, "y": 50}, "b": {"x": 1100, "y": 50}, "length_m": 100},
        {"id": "r2", "a": {"x": 50, "y": 100}, "b": {"x": 50, "y": 1100}, "length_m": 100},
    ]
    return {"references": references, "corners": corners, "sections": sections}


def test_300_sections_and_40000_m2():
    drawing = Outline.model_validate(large())
    start = time.perf_counter()
    result = measure(drawing)
    assert result.totals.plan_area_m2 == pytest.approx(40_000, abs=1)
    assert len(result.sections) == 300 and result.can_confirm
    big = Roof(drawing, result)
    outer = [e.key for e in result.edges if len(e.sections) == 1]
    got = run("commercial", big, parapets=[{"edge": e, "height_m": 1} for e in outer], objects=[])
    took = time.perf_counter() - start
    assert values(got)["parapet_length"] == pytest.approx(820, abs=0.5)
    assert took < 10, f"{took:.1f} s"
    f = facts(outline=drawing, result=result)
    assert "COMMERCIAL ROOF REPORT" in pages(product_pdf(f, "commercial", got.model_dump()))[0]


# --- the second survey lies where the first one does (API-19) ---------------------------------


def test_the_second_survey_is_moved_like_the_first():
    from tests.made_heights import gable
    from tests.test_api13 import areas, usgs, usgs_files

    names = {"resources.geojson": areas("KY_Old_2019", "KY_New_2024")}
    beside = rectangle(10, 8)
    from shapely.affinity import translate

    moved = translate(beside, 0, 1.5)

    def roof_there(e, n):
        return gable(e, n - 1.5)

    from tests import test_api13

    real = test_api13.rectangle
    test_api13.rectangle = lambda *a, **k: moved
    try:
        files = names | usgs_files(name="KY_New_2024", roof=roof_there)
        files |= usgs_files(name="KY_Old_2019", roof=roof_there, seed=3)
    finally:
        test_api13.rectangle = real
    found = search(usgs(files))
    assert abs(found.roof.off_m[1]) == pytest.approx(1.5, abs=0.3)
    for face in found.as_json()["faces"]:
        assert abs(face["second"]["higher_m"]) < 0.12


def test_the_wing_roof_has_no_low_part():
    result = run("commercial", roof(WING))
    assert values(result)["field"] == 0 and outline(WING)["sections"]
