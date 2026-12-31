"""API-23: several buildings in one job."""

import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Location, Project
from app.storage import LocalStorage
from tests.roofs import HIP
from tests.test_api9 import sign_up
from tests.test_api10 import (  # noqa: F401
    LAT,
    LON,
    client_for,
    near,
    no_internet,
    overture,
    release_root,
)
from tests.test_api18 import drawn_project, pages, seen


@pytest.fixture
def app(engine, tmp_path):
    yield create_app(engine, LocalStorage(tmp_path / "data"))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM building_groups"))
        conn.execute(text("DELETE FROM projects"))
        conn.execute(text("DELETE FROM users"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})


@pytest.fixture
def ann(app):
    client = TestClient(app, raise_server_exceptions=False)
    assert sign_up(client).status_code == 201
    return client


def confirm(client, project_id, revision=1):
    return client.post(f"/api/projects/{project_id}/confirm", json={"revision": revision})


def job(client, *projects, name="Oak Court", **more):
    buildings = [{"label": f"Building {i}", "project_id": p} for i, p in enumerate(projects, 1)]
    body = {"name": name, "address": "1 Oak Court", "customer": "Oak HOA", "buildings": buildings}
    return client.post("/api/groups", json=body | more)


def code(answer):
    return answer.status_code, answer.json()["code"]


# --- Done when ------------------------------------------------------------------------------


def test_two_buildings_in_the_report_and_the_third_named_as_missing(ann):
    a, b, c = (drawn_project(ann) for _ in range(3))
    ann.put(f"/api/projects/{b}/outline", json={"revision": 1, "outline": seen(HIP)})
    assert confirm(ann, a).status_code == confirm(ann, b, 2).status_code == 201
    group = job(ann, a, b, c).json()
    assert [x["state"] for x in group["items"]] == ["confirmed", "confirmed", "open"]
    assert (group["buildings"], group["confirmed"]) == (3, 2)
    assert group["area_m2"] == pytest.approx(89.44 + 107.33, abs=0.02)

    report = ann.post(f"/api/groups/{group['id']}/reports").json()
    file = ann.get(f"/api/reports/{report['id']}/download")
    assert 'filename="1 Oak Court - Buildings Report 1.pdf"' in file.headers["content-disposition"]
    got = pages(file.content)
    assert len(got) == 4  # cover, all buildings, and one for each of the two
    assert "BUILDINGS REPORT" in got[0] and "2 of 3" in got[0] and "Oak HOA" in got[0]
    assert "Building 1" in got[1] and "21.18" in got[1]  # squares of both together
    assert "Not in this report" in got[1] and "Building 3: its roof is not confirmed" in got[1]
    assert "BUILDING 1" in got[2] and "9.63" in got[2]
    assert "BUILDING 2" in got[3] and "11.55" in got[3]
    assert ann.get(f"/api/groups/{group['id']}").json()["reports"] == [report]


# --- the job --------------------------------------------------------------------------------


def test_each_building_is_an_ordinary_project(ann):
    a, b = drawn_project(ann), drawn_project(ann)
    group = job(ann, a, b).json()
    assert confirm(ann, a).status_code == 201
    assert ann.post(f"/api/projects/{a}/reports", json={}).status_code == 201
    # Changing one makes it "changed" and leaves the other as it was.
    ann.put(f"/api/projects/{a}/outline", json={"revision": 1, "outline": seen(HIP)})
    states = {
        x["project_id"]: x["state"] for x in ann.get(f"/api/groups/{group['id']}").json()["items"]
    }
    assert states == {a: "changed", b: "open"}
    assert code(ann.post(f"/api/groups/{group['id']}/reports")) == (409, "nothing_confirmed")


def test_a_failed_building_does_not_stop_the_others(ann, engine):
    a, b, c = (drawn_project(ann) for _ in range(3))
    group = job(ann, a, b, c).json()
    confirm(ann, a)
    with Session(engine) as s:
        for project, status in ((b, "failed"), (c, "running")):
            place = {"label": "x", "lon": 1, "lat": 1, "match": "exact", "geocoder": "x"}
            s.add(Location(project_id=uuid.UUID(project), prep_status=status, **place))
        s.commit()
    states = [x["state"] for x in ann.get(f"/api/groups/{group['id']}").json()["items"]]
    assert states == ["confirmed", "failed", "preparing"]
    report = ann.post(f"/api/groups/{group['id']}/reports").json()
    page = pages(ann.get(f"/api/reports/{report['id']}/download").content)[1]
    assert "photos could not be prepared" in page and "still being prepared" in page


def test_wrong_jobs_are_refused_and_nothing_is_stored(ann):
    a, b = drawn_project(ann), drawn_project(ann)
    assert job(ann, a).status_code == 422  # one building is no group
    assert job(ann, *[a] * 101).status_code == 422
    assert code(job(ann, a, str(uuid.uuid4()))) == (404, "project_not_found")
    assert code(job(ann, a, a)) == (409, "in_a_group")
    same = [{"label": "A", "project_id": a}, {"label": "A", "project_id": b}]
    assert code(job(ann, buildings=same)) == (409, "label_twice")
    unclear = [{"label": "A", "project_id": a, "building_id": "x"}, same[1]]
    assert code(job(ann, buildings=unclear)) == (422, "invalid_request")
    no_place = [same[0], {"label": "B", "building_id": "x"}]
    assert code(job(ann, buildings=no_place)) == (422, "no_place")
    assert ann.get("/api/groups").json() == []


def test_adding_and_taking_out(ann):
    a, b, c = (drawn_project(ann) for _ in range(3))
    group = job(ann, a, b).json()
    url = f"/api/groups/{group['id']}/buildings"
    more = ann.post(url, json={"buildings": [{"label": "Building 10", "project_id": c}]})
    assert [x["label"] for x in more.json()["items"]] == ["Building 1", "Building 2", "Building 10"]
    left = ann.delete(f"{url}/{b}").json()
    assert [x["project_id"] for x in left["items"]] == [a, c]
    assert ann.get(f"/api/projects/{b}").status_code == 200
    assert code(ann.delete(f"{url}/{b}")) == (404, "project_not_found")


def test_deleting_a_job_takes_its_files_too(ann, app):
    a, b, other = (drawn_project(ann) for _ in range(3))
    group = job(ann, a, b).json()["id"]
    confirm(ann, a)
    ann.post(f"/api/groups/{group}/reports")
    root = app.state.storage.root
    assert (root / "groups" / group).exists()
    assert ann.delete(f"/api/groups/{group}").status_code == 204
    assert [p.name for p in root.iterdir()] == [other]
    assert [p["id"] for p in ann.get("/api/projects").json()] == [other]


def test_company_b_sees_no_job_of_company_a(ann, app):
    a, b = drawn_project(ann), drawn_project(ann)
    group = job(ann, a, b).json()["id"]
    confirm(ann, a)
    report = ann.post(f"/api/groups/{group}/reports").json()["id"]
    bob = TestClient(app, raise_server_exceptions=False)
    sign_up(bob, "bob@example.com", "Birch Roofs")
    root = f"/api/groups/{group}"
    more = {"buildings": [{"label": "X", "project_id": a}]}
    for answer in (
        bob.get(root),
        bob.delete(root),
        bob.post(f"{root}/reports"),
        bob.post(f"{root}/buildings", json=more),
        bob.delete(f"{root}/buildings/{a}"),
    ):
        assert code(answer) == (404, "group_not_found")
    assert code(bob.get(f"/api/reports/{report}/download")) == (404, "not_found")
    assert bob.get("/api/groups").json() == []
    mine = [drawn_project(bob), a]
    assert code(job(bob, *mine)) == (404, "project_not_found")
    assert ann.get(root).json()["buildings"] == 2


# --- buildings picked on the photo --------------------------------------------------------------


def test_buildings_picked_on_the_photo(client_for, engine):  # noqa: F811
    client = client_for()
    try:
        found = near(client).json()["buildings"]
        place = {"label": "12 E Sample St", "match": "exact", "lon": LON, "lat": LAT}
        body = {
            "name": "Sample Court",
            "place": place,
            "customer": "Dana",
            "buildings": [
                {"label": "House", "building_id": found[0]["id"]},
                {"label": "Garage", "building_id": found[1]["id"]},
                {"label": "Shed", "x": 300, "y": 400},
            ],
        }
        group = client.post("/api/groups", json=body)
        assert group.status_code == 201, group.text
        group = group.json()
        assert group["address"] == "12 E Sample St"
        assert {x["state"] for x in group["items"]} == {"preparing"}
        with Session(engine) as s:
            rows = s.execute(
                select(Project.name, Project.customer_name, Location.building_id)
                .join(Location, Location.project_id == Project.id)
                .order_by(Project.group_label)
            ).all()
        assert [tuple(r) for r in rows] == [
            ("Sample Court - Garage", "Dana", found[1]["id"]),
            ("Sample Court - House", "Dana", found[0]["id"]),
            ("Sample Court - Shed", "Dana", None),
        ]
        twice = body | {"buildings": [body["buildings"][0], body["buildings"][0] | {"label": "B"}]}
        assert code(client.post("/api/groups", json=twice)) == (409, "building_twice")
        gone = body | {"buildings": [body["buildings"][0], {"label": "B", "building_id": "gone"}]}
        assert code(client.post("/api/groups", json=gone)) == (404, "building_not_found")
        assert len(client.get("/api/groups").json()) == 1
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM building_groups"))


# --- many ------------------------------------------------------------------------------------


def test_many_buildings_need_a_second_overview(ann):

    first = [drawn_project(ann) for _ in range(20)]
    for p in first:
        assert confirm(ann, p).status_code == 201
    group = job(ann, *first).json()["id"]
    start = time.perf_counter()
    report = ann.post(f"/api/groups/{group}/reports")
    took = time.perf_counter() - start
    assert report.status_code == 201
    got = pages(ann.get(f"/api/reports/{report.json()['id']}/download").content)
    assert len(got) == 1 + 2 + 20 and "Total" in got[2]
    assert took < 40, f"{took:.1f} s for 20 buildings"


# --- for the page of a job (UI-19) -----------------------------------------------------------


def test_the_job_has_a_picture_the_work_left_and_the_totals_with_waste(ann):
    a, b, c = (drawn_project(ann) for _ in range(3))
    assert confirm(ann, a).status_code == 201
    open_roof = seen(HIP)
    open_roof["sections"][0]["pitch12"] = None
    ann.put(f"/api/projects/{b}/outline", json={"revision": 1, "outline": open_roof})
    ann.put(f"/api/projects/{c}/outline", json={"revision": 1, "outline": {}})
    group = job(ann, a, b, c).json()
    done, half, empty = group["items"]
    assert (done["left_to_do"], done["draft_area_m2"]) == (0, None)
    assert len(done["shape"]) == 2 and all(len(points) == 4 for points in done["shape"])
    assert half["state"] == "open" and half["left_to_do"] > 0 and half["area_m2"] is None
    assert empty["shape"] == [] and empty["draft_area_m2"] is None
    assert group["display_units"] == ann.get(f"/api/projects/{a}").json()["display_units"]
    assert group["waste_pct"] == 10
    assert group["area_with_waste_m2"] == pytest.approx(group["area_m2"] * 1.1, abs=0.02)


def test_different_waste_has_no_single_percentage(ann):
    a, b = drawn_project(ann), drawn_project(ann)
    other = ann.get(f"/api/projects/{b}").json()["outline"] | {"waste_pct": 20}
    ann.put(f"/api/projects/{b}/outline", json={"revision": 1, "outline": other})
    assert confirm(ann, a).status_code == confirm(ann, b, 2).status_code == 201
    group = job(ann, a, b).json()
    assert group["waste_pct"] is None
    assert group["area_with_waste_m2"] == pytest.approx(89.44 * (1.1 + 1.2), abs=0.05)


def test_a_project_names_its_job(ann):
    a, b = drawn_project(ann), drawn_project(ann)
    assert ann.get(f"/api/projects/{a}").json()["group"] is None
    group = job(ann, a, b).json()
    named = ann.get(f"/api/projects/{b}").json()["group"]
    assert named == {"id": group["id"], "name": "Oak Court", "label": "Building 2"}
    ann.delete(f"/api/groups/{group['id']}/buildings/{b}")
    assert ann.get(f"/api/projects/{b}").json()["group"] is None
