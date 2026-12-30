"""API-21: fascia, soffit and siding."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import create_app
from app.reports.product import product_pdf
from app.storage import LocalStorage
from tests.made_heights import (
    BOTH_FEET_WKT,
    copc_file,
    gable,
    in_projection,
    rectangle,
    scan,
)
from tests.roofs import HIP, L_HIP, WING
from tests.test_api13 import FT, GRID, MARCH_2025, ky, ky_index, new_project
from tests.test_api14 import confirm, get, prepare, put, with_heights
from tests.test_api18 import facts, pages
from tests.test_api20 import codes, roof, run, values

FEET = 0.3048


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture
def client(engine, storage, sign_in):
    yield sign_in(TestClient(create_app(engine, storage), raise_server_exceptions=False))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def line(result, key):
    return next(x for x in result.lines if x.key == key)


# --- fascia ---------------------------------------------------------------------------------


def test_fascia_of_the_test_roof():
    result = run("fascia")
    got = values(result)
    assert got["length"] / FEET == pytest.approx(124.3, abs=0.05) and got["boards"] == 9
    assert got["level"] == pytest.approx(20) and got["rakes"] == pytest.approx(17.889, abs=0.001)
    assert values(run("fascia", waste_pct=0, board_length_m=12 * FEET))["boards"] == 11


def test_what_needs_a_size_is_unavailable_and_never_zero():
    result = run("fascia")
    for key, word in (
        ("face_area", "height of the board"),
        ("soffit_eaves", "overhang at the eaves"),
        ("soffit_rakes", "overhang at the rakes"),
    ):
        one = line(result, key)
        assert (one.value, one.status) == (None, "unavailable") and word in one.how
    known = run("fascia", board_height_m=0.2, overhang_eave_m=0.5, overhang_rake_m=0.3)
    assert line(known, "face_area").value == pytest.approx(37.889 * 0.2, abs=0.001)
    assert line(known, "soffit_eaves").value == pytest.approx(10)
    assert line(known, "soffit_rakes").value == pytest.approx(17.889 * 0.3, abs=0.001)


def test_inner_borders_have_no_fascia():
    assert values(run("fascia", roof(HIP)))["length"] == pytest.approx(40)
    assert values(run("fascia", roof(L_HIP)))["rakes"] == 0


# --- siding ---------------------------------------------------------------------------------


def test_walls_of_the_test_roof():
    result = run("siding", eave_height_m=3)
    got = values(result)
    assert got["gross"] == pytest.approx(124, abs=0.01)
    sides = {s["side"]: s["gross_m2"] for s in result.drawing["sides"]}
    assert sides == pytest.approx({"A": 30, "B": 32, "C": 30, "D": 32}, abs=0.01)
    assert sides["A"] + sides["C"] == pytest.approx(60)  # below the eaves
    assert sides["B"] + sides["D"] == pytest.approx(64)  # the two gable ends
    assert got["above_eaves"] == pytest.approx(16, abs=0.01)  # the triangles
    assert {x.status for x in result.lines} == {"estimated"}


@pytest.mark.parametrize("turn", [0, 20, 90, 200])
def test_turning_the_picture_changes_no_area(turn):
    # The wing roof: 48 m of wall below the eaves, two gables of 8 m² and one of 2 m².
    for shape, area in ((HIP, 40 * 3), (L_HIP, 64 * 3), (WING, 48 * 3 + 2 * 8 + 2)):
        result = run("siding", roof(shape, turn_deg=turn), eave_height_m=3)
        assert values(result)["gross"] == pytest.approx(area, abs=0.05)


def test_sides_have_names_once_north_is_known():
    result = run("siding", eave_height_m=3)
    assert codes(result) == ["no_north"]
    # North is to the right: the side at the top of the picture looks west.
    named = run("siding", eave_height_m=3, north_deg=90)
    assert codes(named) == []
    sides = {s["side"]: s["gross_m2"] for s in named.drawing["sides"]}
    assert sides == pytest.approx({"north": 32, "east": 30, "south": 32, "west": 30}, abs=0.01)


def test_a_wall_is_drawn_as_seen_from_outside():
    result = run("siding", eave_height_m=3)
    side = next(s for s in result.drawing["sides"] if s["side"] == "B")
    left, right = side["walls"]
    assert (left["x0"], left["x1"], right["x1"]) == pytest.approx((0, 4, 8))
    assert (left["left"], left["right"], right["right"]) == pytest.approx((3, 5, 3))


def test_openings():
    window = {"side": "A", "width_m": 1.2, "height_m": 1.5, "count": 4}
    result = run("siding", eave_height_m=3, openings=[window])
    got = values(result)
    assert got["openings"] == pytest.approx(7.2) and got["net"] == pytest.approx(116.8, abs=0.01)
    assert got["net_A"] == pytest.approx(22.8, abs=0.01)
    much = run("siding", eave_height_m=3, openings=[window | {"count": 14}])  # 25.2 of 30
    [issue] = [i for i in much.issues if i.level == "blocker"]
    assert issue.code == "too_many_openings" and "84%" in issue.message
    wrong = run("siding", eave_height_m=3, openings=[window | {"side": "north"}])
    assert "no_such_side" in codes(wrong)


def test_without_any_height_nothing_is_called_zero():
    result = run("siding")
    assert all((x.value, x.status) == (None, "unavailable") for x in result.lines)
    assert "Enter the height of the eaves" in result.lines[0].how


# --- with laser heights --------------------------------------------------------------------


def confirmed(client, engine, storage, heights) -> str:
    project_id = new_project(engine)
    prepare(engine, storage, heights=heights)
    body = get(client, project_id)
    notes = {e["key"]: {"type": None, "review": "confirmed"} for e in body["result"]["edges"]}
    put(client, project_id, 1, body["outline"] | {"draft": "checked", "edge_notes": notes})
    assert confirm(client, project_id, 2).status_code == 201
    return f"/api/projects/{project_id}"


def test_the_wall_height_from_the_laser_heights(client, engine, storage):
    root = confirmed(client, engine, storage, with_heights())
    body = client.put(f"{root}/takeoffs/siding", json={}).json()["result"]
    # The made-up house: eaves 3 m above the ground, 10 by 8 m, 6/12, ridge from west to east.
    assert body["drawing"]["height_from"] == "heights"
    assert body["drawing"]["eave_height_m"] == pytest.approx(3, abs=0.06)
    sides = {s["side"]: s["gross_m2"] for s in body["drawing"]["sides"]}
    assert sides == pytest.approx({"north": 30, "east": 32, "south": 30, "west": 32}, abs=1)
    assert body["issues"] == []
    typed = client.put(f"{root}/takeoffs/siding", json={"eave_height_m": 4}).json()["result"]
    assert typed["drawing"]["height_from"] == "person"


def test_ground_that_falls(client, engine, storage):
    points = scan(rectangle(), gable, size=60)
    slope = np.where(points.kind == 2, points.xyz[:, 0] * 0.2, 0)  # 1 m in 5 m, to the east
    points.xyz[:, 2] += slope
    tile = copc_file(
        in_projection(points, "EPSG:3089", GRID, FT), points.kind, points.last, MARCH_2025,
        BOTH_FEET_WKT,
    )  # fmt: skip
    source = ky({"/query": ky_index(p3=2025), "p3.copc.laz": tile})
    root = confirmed(client, engine, storage, source)
    body = client.put(f"{root}/takeoffs/siding", json={}).json()["result"]
    assert "ground_falls" in [i["code"] for i in body["issues"]]


# --- the reports ----------------------------------------------------------------------------


def test_reports_say_what_is_estimated_and_what_is_missing():
    result = run("siding", eave_height_m=3).model_dump(mode="json")
    got = pages(product_pdf(facts(), "siding", result))
    assert "SIDING REPORT" in got[0] and "Side A" in got[1] and "Estimated" in got[2]
    assert "1,335 sq ft" in got[2]  # 124 m²
    got = pages(product_pdf(facts(), "fascia", run("fascia").model_dump(mode="json")))
    assert "124.3 ft" in got[2] and "Not available" in got[2]


def test_a_blocker_stops_the_report(client, engine, storage):
    root = confirmed(client, engine, storage, with_heights())
    door = {"side": "north", "width_m": 9.5, "height_m": 3}
    assert client.put(f"{root}/takeoffs/siding", json={"openings": [door]}).status_code == 200
    refused = client.post(f"{root}/reports", json={"product": "siding"})
    assert (refused.status_code, refused.json()["code"]) == (409, "not_ready")
