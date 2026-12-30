"""API-14: the automatic drawing."""

import math
import threading
import time
import uuid
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

import app.worker as worker_module
from app.drawing import draw, join_corners
from app.engine import Facts, PhotoScale, measure
from app.grid import Grid, grid_for
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Location, Measurement, Outline
from app.projects import create_project
from app.storage import LocalStorage
from app.worker import Worker
from tests import files
from tests.geophotos import CENTRE, building, geojson
from tests.made_heights import BOTH_FEET_WKT, GROUND_Z
from tests.roofs import ROOFS
from tests.test_api2 import upload
from tests.test_api5 import TABLE
from tests.test_api12 import M as M_PER_PX
from tests.test_api12 import RoofPhotos, clear, half_black, pick
from tests.test_api13 import FT, areas, ky, ky_index, ky_tile, usgs

TODAY = date(2026, 6, 30)
HOUSE = geojson(building(10, 8))
AREA = Grid(*CENTRE, 0.05, 1200, 1200)

# Height above the eaves of every corner of the test roofs (pitch 6 in 12).
TOPS = {
    "gable": {"c3": 2, "c4": 2},
    "hip": {"r1": 2, "r2": 2},
    "wing": {"r_e": 2, "r_w": 2, "w_top": 1, "w_s": 1},
}


def as_faces(name: str, wrong_by=0.0, seed=0, turn=0.0) -> list[dict]:
    """A test roof as API-13 would give it: each face with corners of its own, every one
    up to `wrong_by` metres off."""
    rng = np.random.default_rng(seed)
    roof, a = ROOFS[name], math.radians(turn)
    faces = []
    for ids in roof["sections"].values():
        true = np.array([roof["corners"][i] for i in ids], float) * [1, -1]  # y down: north up
        true = true @ np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])
        z = [TOPS[name].get(i, 0) for i in ids]
        plane, *_ = np.linalg.lstsq(np.column_stack([true, np.ones(len(ids))]), z, rcond=None)
        far, way = wrong_by * np.sqrt(rng.random(len(ids))), rng.uniform(0, 2 * np.pi, len(ids))
        given = true + np.column_stack([far * np.cos(way), far * np.sin(way)])
        faces.append(
            {
                "corners": given.tolist(),
                "pitch12": 12 * math.hypot(*plane[:2]),
                "downhill_deg": math.degrees(math.atan2(-plane[0], -plane[1])) % 360,
                "points": 300,
                "plane": plane.tolist(),
            }
        )
    return faces


def types(outline: dict) -> dict[str, tuple[int, float]]:
    result = measure(outline, photo_scale=PhotoScale(AREA.m_per_px))
    return {t: (v.count, v.length_m) for t, v in result.totals.lengths.items() if v.count}


def codes(result) -> dict[str, str]:
    return {i["code"]: i["level"] for i in result["issues"]}


# --- Done when: the three test roofs with corners up to 0.1 m off -------------------------


@pytest.mark.parametrize("turn", [0, 17])
@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("name", ROOFS)
def test_the_test_roofs_become_outlines(name, seed, turn):
    outline = draw(as_faces(name, 0.1, seed, turn), None, AREA, (0, 0))
    plan, area, *_ = TABLE[name]
    roof = ROOFS[name]
    assert len(outline["corners"]) == len(roof["corners"])  # every corner once, all shared
    assert [len(s["corners"]) for s in outline["sections"]] == [
        len(ids) for ids in roof["sections"].values()
    ]
    result = measure(outline, photo_scale=PhotoScale(AREA.m_per_px))
    assert result.totals.plan_area_m2 == pytest.approx(plan, rel=0.02)
    assert result.totals.area_m2 == pytest.approx(area, rel=0.02)
    exact = types(draw(as_faces(name, 0, 0, turn), None, AREA, (0, 0)))
    found = types(outline)
    assert {t: n for t, (n, _) in found.items()} == {t: n for t, (n, _) in exact.items()}
    expected = dict(zip(("ridge", "hip", "valley", "eave", "rake"), TABLE[name][2:], strict=True))
    for kind, (_, length) in exact.items():
        assert length == pytest.approx(expected[kind], abs=0.05)
        assert found[kind][1] == pytest.approx(length, abs=0.8)


@pytest.mark.parametrize("name", ROOFS)
def test_edge_types_hold_for_many_more_errors(name):
    right = {t: n for t, (n, _) in types(draw(as_faces(name), None, AREA, (0, 0))).items()}
    for seed in range(5, 60):
        outline = draw(as_faces(name, 0.1, seed), None, AREA, (0, 0))
        assert {t: n for t, (n, _) in types(outline).items()} == right, seed


def test_what_a_section_holds():
    outline = draw(as_faces("hip"), None, AREA, (0, 0))
    assert outline["draft"] == "unchecked"
    assert [s["label"] for s in outline["sections"]] == ["A", "B", "C", "D"]
    for section in outline["sections"]:
        assert section["pitch12"] == pytest.approx(6)
        assert section["pitch_source"] == "heights" and section["low_edge"] is None
    assert [round(s["downhill_deg"]) % 360 for s in outline["sections"]] == [0, 180, 270, 90]


def test_the_shift_of_the_photo_moves_every_corner():
    a = draw(as_faces("wing"), None, AREA, (0, 0))["corners"]
    b = draw(as_faces("wing"), None, AREA, (6, -4))["corners"]
    assert all(b[c]["x"] - a[c]["x"] == pytest.approx(6, abs=0.011) for c in a)
    assert all(b[c]["y"] - a[c]["y"] == pytest.approx(-4, abs=0.011) for c in a)


# --- joining corners ----------------------------------------------------------------------


def test_a_row_of_corners_does_not_collapse():
    row = [[(0.25 * i, 0.0), (0.25 * i, 5.0), (0.25 * i + 0.1, 9.0)] for i in range(9)]
    spots, shapes = join_corners(row)
    for face, shape in zip(row, shapes, strict=True):
        for n in shape:
            assert min(math.dist(spots[n], corner) for corner in face) < 0.3


def test_a_corner_of_the_building_stays_where_the_map_has_it():
    faces = [[(0, 0), (5, 0), (5, 4)], [(0.2, 0.1), (5, 4), (0, 4)]]
    spots, shapes = join_corners(faces, fixed=[(0, 0)])
    assert shapes[0][0] == shapes[1][0] and spots[shapes[0][0]] == (0, 0)


def test_a_corner_on_another_faces_side_is_added_to_it():
    big = [(0, 0), (10, 0), (10, 5), (0, 5)]
    left, right = [(0, 5.1), (4, 5.15), (4, 9), (0, 9)], [(4, 5.1), (10, 5), (10, 9), (4, 9)]
    _, shapes = join_corners([big, left, right])
    assert len(shapes[0]) == 5
    shared = set(shapes[0]) & set(shapes[1]) & set(shapes[2])
    assert len(shared) == 1  # all three meet in one corner


def test_a_face_smaller_than_the_joining_distance_disappears():
    tiny = as_faces("gable")
    tiny.append(tiny[0] | {"corners": [[20, 20], [20.1, 20], [20.1, 20.1]]})
    outline = draw(tiny, None, AREA, (0, 0))
    assert len(outline["sections"]) == 2 and len(outline["corners"]) == 6


def test_a_sliver_between_two_faces_leaves_no_crowded_edge():
    """Seen on a real row house: a strip along the ridge, 20 cm wide."""
    north, south = as_faces("gable")
    north["corners"] = [[0, 0], [10, 0], [10, -3.9], [0, -3.9]]
    south["corners"] = [[0, -4.1], [10, -4.1], [10, -8], [0, -8]]
    strip = north | {"corners": [[0, -3.9], [10, -3.9], [10, -4.1], [0, -4.1]]}
    outline = draw([north, south, strip], None, AREA, (0, 0))
    assert len(outline["sections"]) == 2 and len(outline["corners"]) == 6
    assert {t: n for t, (n, _) in types(outline).items()} == {"ridge": 1, "eave": 2, "rake": 4}
    # And no part of the roof is lost, also not with two slivers beside each other.
    low = strip | {"corners": [[0, -4.0], [10, -4.0], [10, -4.25], [0, -4.25]]}
    top = strip | {"corners": [[0, -3.75], [10, -3.75], [10, -4.0], [0, -4.0]]}
    north["corners"][2:] = [[10, -3.75], [0, -3.75]]
    south["corners"][:2] = [[0, -4.25], [10, -4.25]]
    outline = draw([north, low, top, south], None, AREA, (0, 0))
    result = measure(outline, photo_scale=PhotoScale(AREA.m_per_px))
    assert len(outline["sections"]) == 2
    assert result.totals.plan_area_m2 == pytest.approx(80, abs=0.01)


def test_a_flat_face_is_a_flat_section():
    """API-13 gives a nearly flat face a tiny pitch and no direction."""
    face = as_faces("gable")[0] | {"pitch12": 0.11, "downhill_deg": None, "plane": [0, 0.009, 3]}
    outline = draw([face], None, AREA, (0, 0))
    assert outline["sections"][0]["pitch12"] == 0
    result = measure(outline, photo_scale=PhotoScale(AREA.m_per_px))
    assert {i.code for i in result.issues} == {"draft_unchecked"}
    assert {e.type for e in result.edges} == {"flat_edge"}


# --- steps in height ----------------------------------------------------------------------


def lifted(faces, number, by):
    faces[number]["plane"][2] += by
    return faces


def test_a_step_in_height_becomes_flashing():
    assert draw(as_faces("gable"), None, AREA, (0, 0))["edge_notes"] == {}
    # One half of the gable 2 m higher: a wall along the level top of the lower half.
    notes = draw(lifted(as_faces("gable"), 0, 2.0), None, AREA, (9, 9))["edge_notes"]
    assert [n["type"] for n in notes.values()] == ["wall_flashing"]
    # Two sheds side by side, one higher: the wall climbs with the lower roof.
    shed = as_faces("gable")[0]
    west = shed | {"corners": [[0, 0], [5, 0], [5, -4], [0, -4]]}
    east = shed | {"corners": [[5, 0], [10, 0], [10, -4], [5, -4]], "plane": [*shed["plane"]]}
    outline = draw(lifted([west, east], 1, 1.5), None, AREA, (0, 0))
    assert [n["type"] for n in outline["edge_notes"].values()] == ["step_flashing"]
    result = measure(outline, photo_scale=PhotoScale(AREA.m_per_px))
    assert "planes_disagree" not in {i.code for i in result.issues}


@pytest.mark.parametrize("name", ROOFS)
def test_corners_that_are_a_little_off_are_no_step(name):
    for seed in range(30):
        assert draw(as_faces(name, 0.1, seed), None, AREA, (0, 0))["edge_notes"] == {}


# --- without heights ----------------------------------------------------------------------


def test_only_a_map_outline_gives_one_section_without_a_pitch():
    grid = grid_for(*CENTRE, HOUSE)
    outline = draw([], HOUSE, grid, (3, 2))
    [section] = outline["sections"]
    assert section["pitch12"] is None and section["pitch_source"] is None
    assert len(section["corners"]) == 4 and outline["draft"] == "unchecked"
    result = measure(outline, photo_scale=PhotoScale(grid.m_per_px))
    assert result.totals.plan_area_m2 == pytest.approx(80, abs=0.05)
    assert result.totals.area_m2 is None
    assert "no_pitch" in {i.code for i in result.issues}


def test_neither_gives_nothing():
    assert draw([], None, AREA, (0, 0)) is None


def test_a_building_of_two_parts_gives_two_sections():
    a = building(10, 8)
    b = [(lon + 0.0003, lat) for lon, lat in a]
    both = {"type": "MultiPolygon", "coordinates": [[[*r, r[0]]] for r in (a, b)]}
    outline = draw([], both, grid_for(*CENTRE, both), (0, 0))
    assert [len(s["corners"]) for s in outline["sections"]] == [4, 4]
    assert len(outline["corners"]) == 8


# --- issues -------------------------------------------------------------------------------

DAY = ("2024-03-01", "2024-03-02")
LATER = ("2025-01-01", "2025-12-31")


@pytest.mark.parametrize(
    ("photo", "heights", "found"),
    [
        (LATER, DAY, "photo_newer_than_heights"),
        (DAY, LATER, "heights_newer_than_photo"),
        (("2025-01-01", "2025-12-31"), ("2025-03-10", "2025-03-10"), None),  # may be one day
        (None, DAY, None),
        (DAY, None, None),
    ],
)
def test_photo_and_heights_of_different_dates(photo, heights, found):
    outline = draw(as_faces("gable"), None, AREA, (0, 0))
    facts = Facts(photo=photo, heights=heights)

    def dates(data):
        issues = measure(data, photo_scale=PhotoScale(0.05), facts=facts).issues
        return {i.code: i.level for i in issues if "newer" in i.code}

    assert dates(outline) == ({found: "warning"} if found else {})
    # With every pitch typed by a person, the heights do not matter any more.
    for section in outline["sections"]:
        section["pitch_source"] = "person"
    assert dates(outline) == {}


def test_unchecked_and_not_aligned():
    outline = draw(as_faces("gable"), None, AREA, (0, 0))

    def found(draft, aligned):
        data = outline | {"draft": draft}
        issues = measure(data, photo_scale=PhotoScale(0.05), facts=Facts(aligned=aligned)).issues
        return {i.code: i.level for i in issues}

    assert found("unchecked", True) == {"draft_unchecked": "blocker"}
    assert found("unchecked", False) == {
        "draft_unchecked": "blocker",
        "building_not_aligned": "warning",
    }
    assert found("checked", False) == {} and found(None, True) == {}


# --- the worker and the endpoints ---------------------------------------------------------


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture
def client(engine, storage, sign_in):
    yield sign_in(TestClient(create_app(engine, storage), raise_server_exceptions=False))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def new_project(engine, house=HOUSE) -> uuid.UUID:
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


def with_heights():
    return ky({"/query": ky_index(p3=2025), "p3.copc.laz": ky_tile(FT, BOTH_FEET_WKT)})


def prepare(engine, storage, pictures=None, heights=None, **photos):
    Worker(
        sessionmaker(engine, expire_on_commit=False),
        storage,
        [RoofPhotos(pictures=pictures or {2025: clear()}, **photos)],
        waits=(0,),
        today=lambda: TODAY,
        height_sources=[heights or with_heights()],
        elevation=lambda lon, lat: GROUND_Z,
    ).work_one()


def get(client, project_id) -> dict:
    return client.get(f"/api/projects/{project_id}").json()


def put(client, project_id, revision, outline):
    body = {"revision": revision, "outline": outline}
    return client.put(f"/api/projects/{project_id}/outline", json=body)


def back(client, project_id, revision):
    return client.post(f"/api/projects/{project_id}/draft", json={"revision": revision})


def confirm(client, project_id, revision):
    return client.post(f"/api/projects/{project_id}/confirm", json={"revision": revision})


def stored_draft(engine, project_id):
    with Session(engine) as s:
        return s.get(Location, project_id).draft


def middle(outline) -> tuple[float, float]:
    ring = [(c["x"], c["y"]) for c in outline["corners"].values()]
    return tuple(np.mean(ring, axis=0))


def test_an_address_becomes_a_measured_drawing(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage, {2025: clear((6, -4))})
    body = get(client, project_id)
    assert body["location"]["prep"] == {"status": "ready", "step": "", "error": None}
    assert (body["revision"], body["status"]) == (1, "draft")
    outline, result = body["outline"], body["result"]
    assert outline["draft"] == "unchecked" and len(outline["sections"]) == 2
    assert outline == stored_draft(engine, project_id)
    assert result["totals"]["plan_area_m2"] == pytest.approx(80, abs=0.5)
    assert result["totals"]["area_m2"] == pytest.approx(89.44, rel=0.01)
    assert result["scale"]["source"] == "map"
    assert {e["type"] for e in result["edges"]} == {"ridge", "eave", "rake"}
    # It lies where this photo shows the roof, so its borders are clear there.
    x, y = body["images"][0]["rating"]["shift_px"]
    assert abs(x - 6) <= 1 and abs(y + 4) <= 1
    outer = [e for e in result["edges"] if len(e["sections"]) == 1]
    assert all(e["unclear"] is None for e in outer)
    assert codes(result)["draft_unchecked"] == "blocker"


def test_an_unchecked_drawing_cannot_be_confirmed(client, engine, storage):
    """Done when: not even with every edge decided."""
    project_id = new_project(engine)
    prepare(engine, storage)
    refused = confirm(client, project_id, 1)
    assert refused.status_code == 409 and refused.json()["code"] == "not_ready"
    assert "draft_unchecked" in {b["code"] for b in refused.json()["blockers"]}

    body = get(client, project_id)
    outline = body["outline"]
    outline["edge_notes"] = {
        e["key"]: {"type": None, "review": "confirmed"} for e in body["result"]["edges"]
    }
    saved = put(client, project_id, 1, outline).json()
    blockers = [i["code"] for i in saved["result"]["issues"] if i["level"] == "blocker"]
    assert blockers == ["draft_unchecked"] and saved["result"]["can_confirm"] is False
    assert confirm(client, project_id, 2).status_code == 409

    outline["draft"] = "checked"
    assert put(client, project_id, 2, outline).json()["result"]["can_confirm"] is True
    assert confirm(client, project_id, 3).status_code == 201


def test_confirming_keeps_the_sources(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage)
    body = get(client, project_id)
    notes = {e["key"]: {"type": None, "review": "confirmed"} for e in body["result"]["edges"]}
    checked = body["outline"] | {"draft": "checked", "edge_notes": notes}
    put(client, project_id, 1, checked)
    answer = confirm(client, project_id, 2).json()
    assert answer["source"] == {
        "photo": {
            "provider": "Fake state",
            "captured_from": "2025-03-01",
            "captured_to": "2025-03-01",
            "m_per_px": M_PER_PX,
            "source_m_per_px": body["images"][0]["source_m_per_px"],
            "attribution": "Fake state imagery",
        },
        "heights": body["location"]["heights"],
    }
    assert answer["source"]["heights"]["provider"] == "kyfromabove-lidar-p3"
    with Session(engine) as s:
        assert s.execute(select(Measurement.source)).scalar_one() == answer["source"]

    # Typed pitches do not come from the heights any more.
    for section in checked["sections"]:
        section |= {"pitch12": 7, "pitch_source": "person"}
    put(client, project_id, 2, checked)
    assert confirm(client, project_id, 3).json()["source"]["heights"] is None


def test_without_heights_the_building_is_one_section(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage, heights=usgs({"resources.geojson": areas()}))
    body = get(client, project_id)
    [section] = body["outline"]["sections"]
    assert section["pitch12"] is None and body["revision"] == 1
    assert {"no_pitch", "draft_unchecked"} <= set(codes(body["result"]))
    assert confirm(client, project_id, 1).status_code == 409


def test_with_neither_the_outline_stays_empty(client, engine, storage):
    project_id = new_project(engine, house=None)
    prepare(engine, storage, heights=usgs({"resources.geojson": areas()}), pixel=0.2)
    body = get(client, project_id)
    assert (body["revision"], body["outline"], body["result"]) == (0, {}, {})
    if body["image"] is None:
        pick(client, project_id, body["images"][0]["id"], 0)
    refused = back(client, project_id, 0)
    assert (refused.status_code, refused.json()["code"]) == (409, "no_automatic_drawing")
    assert get(client, project_id)["revision"] == 0


# --- Done when: a person's edit is never overwritten ---------------------------------------


def test_an_edit_saved_while_the_worker_runs_stays_untouched(client, engine, storage):
    project_id = new_project(engine)
    mine = {
        "corners": {"a": {"x": 1.5, "y": 2}, "b": {"x": 300, "y": 2}, "c": {"x": 300, "y": 200}},
        "sections": [{"id": "mine", "label": "A", "corners": ["a", "b", "c"], "pitch12": 3}],
    }
    source = with_heights()
    listing = source.list_surveys
    seen = []

    def meanwhile(lon, lat):
        # The photos are there and the heights are being read: the person draws and saves.
        body = get(client, project_id)
        seen.append((body["location"]["prep"]["status"], body["location"]["prep"]["step"]))
        assert put(client, project_id, 0, mine).status_code == 200
        seen.append(get(client, project_id))
        return listing(lon, lat)

    source.list_surveys = meanwhile
    prepare(engine, storage, heights=source)
    assert seen[0] == ("running", "heights")
    after = get(client, project_id)
    assert after["location"]["prep"]["status"] == "ready"
    assert after["outline"] == seen[1]["outline"] and after["result"] == seen[1]["result"]
    assert after["revision"] == 1
    assert [s["id"] for s in after["outline"]["sections"]] == ["mine"]
    # The automatic drawing is kept beside it, and the person may ask for it.
    assert len(stored_draft(engine, project_id)["sections"]) == 2
    assert len(back(client, project_id, 1).json()["outline"]["sections"]) == 2


def test_even_an_empty_save_by_a_person_counts(client, engine, storage):
    project_id = new_project(engine)
    source = with_heights()
    listing = source.list_surveys

    def meanwhile(lon, lat):
        assert put(client, project_id, 0, {}).status_code == 200
        return listing(lon, lat)

    source.list_surveys = meanwhile
    prepare(engine, storage, heights=source)
    body = get(client, project_id)
    assert body["revision"] == 1 and body["outline"]["sections"] == []


def test_a_save_in_the_very_moment_of_drawing_is_not_lost_silently(
    client, engine, storage, monkeypatch
):
    """The person saves after the worker looked and before it stored. The save waits for the
    lock and is then told that the drawing has changed; nothing is overwritten."""
    project_id = new_project(engine)
    answers = []
    real = worker_module.measure_on

    def slow(*args, **kwargs):
        person = threading.Thread(
            target=lambda: answers.append(put(client, project_id, 0, {"waste_pct": 5}))
        )
        person.start()
        slow.person = person
        time.sleep(0.7)
        assert answers == []  # still waiting
        return real(*args, **kwargs)

    monkeypatch.setattr(worker_module, "measure_on", slow)
    prepare(engine, storage)
    slow.person.join(timeout=20)
    assert (answers[0].status_code, answers[0].json()["code"]) == (409, "revision_conflict")
    body = get(client, project_id)
    assert body["revision"] == 1 and body["outline"]["draft"] == "unchecked"


def test_preparing_again_never_draws_over_a_revision(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage)
    before = get(client, project_id)
    with engine.begin() as conn:
        conn.execute(text("UPDATE locations SET prep_status = 'queued', prep_step = 'heights'"))
    prepare(engine, storage)
    after = get(client, project_id)
    assert after["outline"] == before["outline"] and after["revision"] == 1


# --- switching photos -----------------------------------------------------------------------


def test_an_untouched_drawing_follows_the_photo(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage, {2025: clear(), 2024: clear((40, -30))})
    before = get(client, project_id)
    other = before["images"][1]
    x, y = np.subtract(other["rating"]["shift_px"], before["images"][0]["rating"]["shift_px"])
    assert abs(x) > 30 and abs(y) > 20
    after = pick(client, project_id, other["id"], 1).json()
    moved = np.subtract(middle(after["outline"]), middle(before["outline"]))
    assert moved == pytest.approx([x, y], abs=0.02)
    assert after["revision"] == 2 and after["outline"]["draft"] == "unchecked"
    assert after["outline"] == stored_draft(engine, project_id)
    assert after["result"]["totals"]["area_m2"] == pytest.approx(
        before["result"]["totals"]["area_m2"], abs=0.05
    )
    # Still untouched, so it follows again.
    again = pick(client, project_id, before["images"][0]["id"], 2).json()
    assert again["outline"] == before["outline"]


@pytest.mark.parametrize("change", ["corner", "checked", "review"])
def test_a_drawing_a_person_changed_keeps_its_corners(client, engine, storage, change):
    project_id = new_project(engine)
    prepare(engine, storage, {2025: clear(), 2024: clear((40, -30))})
    body = get(client, project_id)
    outline = body["outline"]
    if change == "corner":
        outline["corners"]["c1"]["x"] += 1.25
    elif change == "checked":
        outline["draft"] = "checked"
    else:
        key = body["result"]["edges"][0]["key"]
        outline["edge_notes"][key] = {"type": None, "review": "confirmed"}
    put(client, project_id, 1, outline)
    after = pick(client, project_id, body["images"][1]["id"], 2).json()
    assert after["outline"]["corners"] == outline["corners"]
    assert after["outline"]["draft"] == outline["draft"]
    assert all(e["review"] is None for e in after["result"]["edges"])


def test_a_poor_photo_is_drawn_on_and_measured_too(client, engine, storage):
    """No photo is good enough: the best one is used, and its quality is told."""
    project_id = new_project(engine)
    prepare(engine, storage, {2025: clear(), 2024: clear()}, pixel=0.5)
    body = get(client, project_id)
    assert body["image"] and body["revision"] == 1 and len(body["outline"]["sections"]) == 2
    assert body["result"]["totals"]["area_m2"] > 0
    assert body["result"]["photo_quality"]["level"] == "poor"
    assert "coarse" in body["result"]["photo_quality"]["reasons"]


def test_the_photo_is_judged_again_after_every_edit(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage)
    body = get(client, project_id)
    first = body["result"]["photo_quality"]
    assert first["checked_on"] == "drawing" and first["border_visible"] > 0.9
    assert first["level"] == "good"
    rating, order = body["images"][0]["rating"], [i["id"] for i in body["images"]]

    # Every corner moved to where the photo shows no border.
    moved = get(client, project_id)["outline"]
    for corner in moved["corners"].values():
        corner["x"] += 45
        corner["y"] += 45
    worse = put(client, project_id, 1, moved).json()["result"]["photo_quality"]
    assert worse["border_visible"] < 0.5 and worse["score"] < first["score"]
    assert worse["level"] == "poor" and "borders_hidden" in worse["reasons"]

    # And corrected: good again. The stored rating and the order of the photos never change.
    assert put(client, project_id, 2, body["outline"]).json()["result"]["photo_quality"] == first
    after = get(client, project_id)
    assert after["images"][0]["rating"] == rating and [i["id"] for i in after["images"]] == order


def test_marking_an_edge_does_not_make_the_photo_better(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage, {2025: half_black()})
    body = get(client, project_id)
    before = body["result"]["photo_quality"]
    assert before["level"] == "poor" and "borders_hidden" in before["reasons"]
    notes = {e["key"]: {"type": None, "review": "confirmed"} for e in body["result"]["edges"]}
    after = put(client, project_id, 1, body["outline"] | {"edge_notes": notes})
    assert after.json()["result"]["photo_quality"] == before


# --- going back -----------------------------------------------------------------------------


def test_going_back_to_the_automatic_drawing(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage, {2025: clear(), 2024: clear((40, -30))})
    first = get(client, project_id)
    outline = get(client, project_id)["outline"]
    outline["corners"]["c1"]["x"] += 50
    outline |= {"draft": "checked", "waste_pct": 12}
    put(client, project_id, 1, outline)
    pick(client, project_id, first["images"][1]["id"], 2)

    answer = back(client, project_id, 3)
    assert answer.status_code == 200
    body = answer.json()
    assert body == get(client, project_id) and body["revision"] == 4
    assert body["outline"]["draft"] == "unchecked" and body["outline"]["waste_pct"] == 12
    # With the shift of the photo that is selected now.
    x, y = body["images"][0]["rating"]["shift_px"]
    assert body["images"][0]["id"] == first["images"][1]["id"]
    x0, y0 = first["images"][0]["rating"]["shift_px"]
    moved = np.subtract(middle(body["outline"]), middle(first["outline"]))
    assert moved == pytest.approx([x - x0, y - y0], abs=0.02)
    # It counts as untouched again.
    again = pick(client, project_id, first["images"][0]["id"], 4).json()
    assert again["outline"]["corners"] == first["outline"]["corners"]


def test_going_back_reopens_a_confirmed_project_and_keeps_its_history(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage)
    body = get(client, project_id)
    notes = {e["key"]: {"type": None, "review": "confirmed"} for e in body["result"]["edges"]}
    put(client, project_id, 1, body["outline"] | {"draft": "checked", "edge_notes": notes})
    assert confirm(client, project_id, 2).status_code == 201
    assert back(client, project_id, 2).json()["status"] == "draft"
    history = client.get(f"/api/projects/{project_id}/measurements").json()
    assert [h["version"] for h in history] == [1]


def test_when_going_back_is_refused(client, engine, storage):
    def code(response):
        return response.status_code, response.json()["code"]

    uploaded = upload(client, files.picture("PNG")).json()["id"]
    assert code(back(client, uploaded, 0)) == (409, "not_an_address_project")
    assert code(back(client, uuid.uuid4(), 0)) == (404, "project_not_found")
    project_id = new_project(engine)
    assert code(back(client, project_id, 0)) == (409, "still_preparing")
    prepare(engine, storage)
    before = get(client, project_id)
    assert code(back(client, project_id, 0)) == (409, "revision_conflict")
    assert get(client, project_id) == before


def test_an_upload_never_gets_an_automatic_drawing_or_sources(client, engine):
    project_id = upload(client, files.picture("PNG")).json()["id"]
    body = get(client, project_id)
    assert (body["revision"], body["outline"]) == (0, {})


def test_odd_geometry_leaves_the_person_an_empty_outline(client, engine, storage, monkeypatch):
    def fail(*args):
        raise ValueError("odd")

    monkeypatch.setattr("app.measuring.draw", fail)
    project_id = new_project(engine)
    prepare(engine, storage)
    body = get(client, project_id)
    assert body["location"]["prep"]["status"] == "ready"
    assert (body["revision"], body["outline"]) == (0, {})
    with Session(engine) as s:
        assert s.get(Outline, project_id).revision == 0


def test_faces_fill_the_building_after_joining(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage)
    outline = get(client, project_id)["outline"]
    shapes = [
        Polygon([(outline["corners"][c]["x"], outline["corners"][c]["y"]) for c in s["corners"]])
        for s in outline["sections"]
    ]
    assert all(s.is_valid for s in shapes)
    assert sum(s.area for s in shapes) * M_PER_PX**2 == pytest.approx(80, abs=0.1)
