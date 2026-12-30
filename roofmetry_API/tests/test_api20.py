"""API-20: products beside the roof, and gutters."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.engine import Outline, measure
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Takeoff
from app.reports.product import product_pdf
from app.storage import LocalStorage
from app.takeoffs import PRODUCTS, Roof, calculate
from tests.roofs import GABLE, HIP, L_HIP, WING, outline
from tests.test_api9 import sign_up
from tests.test_api18 import drawn_project, facts, pages, seen


@pytest.fixture
def ann(engine, tmp_path):
    client = TestClient(
        create_app(engine, LocalStorage(tmp_path / "data")), raise_server_exceptions=False
    )
    assert sign_up(client).status_code == 201
    yield client
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))
        conn.execute(text("DELETE FROM users"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})


def roof(shape=GABLE, change=None, **drawn) -> Roof:
    data = outline(shape, **drawn)
    if change:
        change(data)
    drawing = Outline.model_validate(data)
    return Roof(drawing, measure(drawing))


def run(product="gutter", on=None, **options):
    chosen = PRODUCTS[product].options.model_validate(options)
    return calculate(product, on or roof(), chosen)


def values(result) -> dict:
    return {line.key: line.value for line in result.lines}


def codes(result) -> list[str]:
    return [i.code for i in result.issues]


# --- Done when ------------------------------------------------------------------------------


def test_the_test_roof():
    result = run()
    got = values(result)
    assert got["length"] / 0.3048 == pytest.approx(65.6, abs=0.05)
    assert len(result.drawing["runs"]) == 2
    assert (got["end_caps"], got["downspouts"]) == (4, 2)
    assert (got["inside_corners"], got["outside_corners"]) == (0, 0)
    status = {line.key: line.status for line in result.lines}
    assert status["length"] == "calculated" and status["downspouts"] == "proposed"

    rain = run(rainfall_in_per_hr=20, downspout="2x3")
    assert values(rain)["downspouts"] == 4
    assert {r["rule"] for r in rain.drawing["runs"]} == {"rainfall"}
    assert "rainfall" in next(x.how for x in rain.lines if x.key == "downspouts")
    assert {r["rule"] for r in run(rainfall_in_per_hr=1).drawing["runs"]} == {"length"}
    assert values(run(rainfall_in_per_hr=20, downspout="3x4"))["downspouts"] == 2


@pytest.mark.parametrize("turn", [0, 33])
@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_the_l_shaped_hip_roof(turn, mirror, reverse):
    result = run(on=roof(L_HIP, turn_deg=turn, mirror=mirror, reverse=reverse))
    got = values(result)
    assert [r["closed"] for r in result.drawing["runs"]] == [True]
    assert (got["inside_corners"], got["outside_corners"], got["end_caps"]) == (1, 5, 0)
    assert got["length"] == pytest.approx(64.0, abs=0.01)
    assert got["downspouts"] == 6  # 210 ft at one per 40 ft


# --- runs and water ---------------------------------------------------------------------------


def test_a_closed_run_and_all_the_water():
    result = run(on=roof(HIP), rainfall_in_per_hr=10)
    [only] = result.drawing["runs"]
    assert (only["closed"], only["outside"], only["inside"]) == (True, 4, 0)
    assert only["drained_m2"] == pytest.approx(96 * 1.1, abs=0.01)  # 6/12


def test_eaves_in_one_line_have_no_corner():
    result = run(on=roof(WING))
    got = values(result)
    # North; and south-west with the wing's west side; and the same in the east.
    assert sorted(round(r["length_m"]) for r in result.drawing["runs"]) == [8, 8, 12]
    assert (got["inside_corners"], got["outside_corners"], got["end_caps"]) == (2, 0, 6)


@pytest.mark.parametrize(("pitch", "factor"), [(3, 1), (5, 1.05), (8, 1.1), (11, 1.2), (12, 1.3)])
def test_the_factor_for_the_pitch(pitch, factor):
    result = run(on=roof(pitch12=pitch), rainfall_in_per_hr=5)
    assert result.drawing["runs"][0]["drained_m2"] == pytest.approx(40 * factor, abs=0.01)


def test_a_section_without_an_eave_drains_over_the_one_below():
    # The upper half of section A is a section of its own: its low side is no eave.
    def change(data):
        c = data["corners"]
        for name, x in (("m1", c["c1"]["x"]), ("m2", c["c2"]["x"])):
            c[name] = {"x": x, "y": (c["c1"]["y"] + c["c4"]["y"]) / 2}
        lower = data["sections"][0]
        lower["corners"] = ["c1", "c2", "m2", "m1"]
        upper = {"id": "sU", "label": "U", "corners": ["m1", "m2", "c3", "c4"]}
        data["sections"].append(upper | {"pitch12": 9, "low_edge": ["m1", "m2"]})

    result = run(on=roof(change=change), rainfall_in_per_hr=5)
    areas = sorted(r["drained_m2"] for r in result.drawing["runs"])
    assert areas == pytest.approx([44.0, 20 * 1.1 + 20 * 1.2], abs=0.01)
    assert codes(result) == []


def test_an_eave_that_slopes():
    def change(data):
        data["edge_notes"] = {"c2|c3": {"type": "eave", "review": None}}

    result = run(on=roof(change=change))
    assert "eave_slopes" in codes(result)
    assert codes(run()) == []


def test_no_eaves_is_not_zero():
    def change(data):
        data["edge_notes"] = {k: {"type": "rake"} for k in ("c1|c2", "c5|c6")}

    result = run(on=roof(change=change))
    assert codes(result) == ["no_eaves"]
    assert all(x.value is None and x.status == "unavailable" for x in result.lines)


def test_estimated_eaves_are_named():
    def change(data):
        data["edge_notes"] = {"c1|c2": {"type": None, "review": "estimated"}}

    [length] = [x for x in run(on=roof(change=change)).lines if x.key == "length"]
    assert length.status == "estimated"


# --- downspouts of a person -------------------------------------------------------------------


def test_a_person_places_downspouts():
    mine = [{"edge": "c1|c2", "t": 0.25}, {"edge": "c1|c2", "t": 0.75}, {"edge": "c5|c6", "t": 1}]
    result = run(downspouts=mine)
    spots = result.drawing["downspouts"]
    assert [(s["edge"], s["t"]) for s in spots] == [("c1|c2", 0.25), ("c1|c2", 0.75), ("c5|c6", 1)]
    assert spots[0]["x"] - 1000 == pytest.approx(50)  # 2.5 m along the eave
    line = next(x for x in result.lines if x.key == "downspouts")
    assert (line.value, line.status) == (3, "calculated") and codes(result) == []
    assert codes(run(downspouts=mine[:1])) == ["few_downspouts"]
    assert codes(run(downspouts=[*mine, {"edge": "x|y", "t": 0}])) == ["downspout_lost"]


def test_odd_geometry_is_a_blocker_and_no_crash(monkeypatch):
    def fail(*args):
        raise ValueError("odd")

    monkeypatch.setattr("app.takeoffs.gutters.runs_of", fail)
    result = run()
    assert result.lines == [] and codes(result) == ["cannot_calculate"]


# --- the endpoints ----------------------------------------------------------------------------


def test_only_from_a_confirmed_roof_and_again_after_the_next(ann, engine):
    root = f"/api/projects/{drawn_project(ann)}"
    url = f"{root}/takeoffs/gutter"
    early = ann.put(url, json={})
    assert (early.status_code, early.json()["code"]) == (409, "not_confirmed")
    ann.post(f"{root}/confirm", json={"revision": 1})
    assert ann.get(url).json()["code"] == "takeoff_not_found"
    first = ann.put(url, json={"ft_per_downspout": 20}).json()
    assert (first["measurement_version"], len(first["result"]["drawing"]["downspouts"])) == (1, 4)
    assert ann.get(url).json() == first

    # A new drawing alone changes nothing; confirming it does, with the same options.
    ann.put(f"{root}/outline", json={"revision": 1, "outline": seen(HIP)})
    assert ann.get(url).json() == first
    assert ann.post(f"{root}/confirm", json={"revision": 2}).status_code == 201
    second = ann.get(url).json()
    assert second["measurement_version"] == 2
    assert second["options"] == first["options"]
    assert second["result"]["drawing"]["runs"][0]["closed"] is True
    with Session(engine) as s:
        assert len(s.execute(select(Takeoff)).all()) == 2  # the old one stays with its roof


@pytest.mark.parametrize(
    "options",
    [
        {"ft_per_downspout": 9},
        {"ft_per_downspout": 81},
        {"downspout": "5x5"},
        {"rainfall_in_per_hr": 0},
        {"downspouts": [{"edge": "c1|c2", "t": 1.2}]},
        {"other": 1},
    ],
)
def test_wrong_options_are_refused(ann, options):
    root = f"/api/projects/{drawn_project(ann)}"
    answer = ann.put(f"{root}/takeoffs/gutter", json=options)
    assert (answer.status_code, answer.json()["code"]) == (422, "invalid_request")


def test_its_own_report(ann):
    root = f"/api/projects/{drawn_project(ann)}"
    ann.post(f"{root}/confirm", json={"revision": 1})
    early = ann.post(f"{root}/reports", json={"product": "gutter"})
    assert (early.status_code, early.json()["code"]) == (409, "takeoff_missing")
    ann.put(f"{root}/takeoffs/gutter", json={})
    report = ann.post(f"{root}/reports", json={"product": "gutter"}).json()
    assert (report["product"], report["version"]) == ("gutter", 1)
    file = ann.get(f"/api/reports/{report['id']}/download")
    assert "Gutter Report 1.pdf" in file.headers["content-disposition"]
    got = pages(file.content)
    assert len(got) == 4 and "GUTTER REPORT" in got[0]
    assert "65.6 ft" in got[2] and "Proposed" in got[2] and "End caps" in got[2]
    assert ann.post(f"{root}/reports", json={}).json()["version"] == 1  # roofs count alone


def test_many_lines_go_on_to_a_second_page():
    result = run().model_dump(mode="json")
    result["lines"] *= 5
    got = pages(product_pdf(facts(), "gutter", result))
    assert sum("QUANTITIES" in p for p in got) == 3  # 40 lines, 16 on a page
