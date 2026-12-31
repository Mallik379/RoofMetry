"""API-6: saving the outline."""

import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Company, Measurement, Outline, Project
from app.projects import create_project
from app.storage import LocalStorage
from tests.roofs import GABLE, outline


@pytest.fixture
def client(engine, tmp_path, sign_in):
    yield sign_in(
        TestClient(
            create_app(engine, LocalStorage(tmp_path / "data")), raise_server_exceptions=False
        )
    )
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))
        conn.execute(
            text("DELETE FROM companies WHERE id <> '00000000-0000-0000-0000-000000000001'")
        )


@pytest.fixture
def project_id(engine) -> str:
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Lot 7")
        s.commit()
        return str(project.id)


def save(client, project_id, data, revision=0):
    return client.put(
        f"/api/projects/{project_id}/outline", json={"revision": revision, "outline": data}
    )


def refused(response, status, code) -> str:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"code", "message"} and body["code"] == code
    return body["message"]


# --- Done when: the saved corners equal the sent corners --------------------------------


def test_saved_corners_equal_sent_corners(client, engine, project_id):
    data = outline(GABLE)
    awkward = {
        "c1": {"x": 100, "y": 100},  # whole numbers stay whole numbers
        "c2": {"x": 300.123456789012, "y": 0.1 + 0.2},  # 0.30000000000000004
        "c3": {"x": 300.0, "y": 180.5},
        "c4": {"x": 1e-7, "y": 180.5},
        "c5": {"x": 299.99999999999994, "y": 260},
        "c6": {"x": 100, "y": 260.25},
    }
    data["corners"] = awkward
    response = save(client, project_id, data)
    assert response.status_code == 200, response.text

    stored = client.get(f"/api/projects/{project_id}").json()["outline"]["corners"]
    assert stored == awkward
    for cid, point in awkward.items():
        for axis in ("x", "y"):
            assert type(stored[cid][axis]) is type(point[axis])  # 100 stays 100, not 100.0
            assert repr(stored[cid][axis]) == repr(point[axis])  # every digit kept
    with Session(engine) as s:
        assert s.get(Outline, uuid.UUID(project_id)).data["corners"] == awkward


# --- Done when: saving a 50-section roof takes under 300 ms -----------------------------


def fifty_sections() -> dict:
    """25 gables of 10 × 8 m side by side (50 sections), at 0.05 m per pixel."""
    corners = {f"x{i}y{j}": {"x": i * 200, "y": j * 80} for i in range(26) for j in range(3)}
    sections = []
    for i in range(25):
        north = [f"x{i}y0", f"x{i + 1}y0", f"x{i + 1}y1", f"x{i}y1"]
        south = [f"x{i}y1", f"x{i + 1}y1", f"x{i + 1}y2", f"x{i}y2"]
        sections.append(
            {"id": f"n{i}", "label": f"N{i}", "corners": north, "pitch12": 6, "low_edge": north[:2]}
        )
        sections.append(
            {"id": f"s{i}", "label": f"S{i}", "corners": south, "pitch12": 6, "low_edge": south[2:]}
        )
    return {
        "references": [
            {"id": "r1", "a": {"x": 0, "y": 300}, "b": {"x": 200, "y": 300}, "length_m": 10},
            {"id": "r2", "a": {"x": -40, "y": 0}, "b": {"x": -40, "y": 200}, "length_m": 10},
        ],
        "corners": corners,
        "sections": sections,
        "waste_pct": 10,
    }


def test_saving_a_50_section_roof_takes_under_300_ms(client, project_id):
    data = fifty_sections()
    assert len(data["sections"]) == 50
    first = save(client, project_id, data, revision=0)  # warm up
    assert first.status_code == 200
    timings = []
    for revision in (1, 2, 3):
        start = time.perf_counter()
        response = save(client, project_id, data, revision=revision)
        timings.append(time.perf_counter() - start)
        assert response.status_code == 200
    result = response.json()["result"]
    assert result["totals"]["plan_area_m2"] == 2000.0
    assert result["totals"]["area_m2"] == pytest.approx(2236.07, abs=0.01)
    print(f"50 sections saved in {min(timings) * 1000:.0f} to {max(timings) * 1000:.0f} ms")
    assert max(timings) < 0.300


# --- saving -------------------------------------------------------------------------------


def test_save_returns_the_new_revision_result_and_status(client, project_id):
    response = save(client, project_id, outline(GABLE))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"revision", "result", "status"}
    assert body["revision"] == 1 and body["status"] == "draft"
    assert body["result"]["totals"]["area_m2"] == 89.44  # measured by the server
    assert body["result"]["totals"]["lengths"]["ridge"]["length_m"] == 10.0

    opened = client.get(f"/api/projects/{project_id}").json()
    assert opened["revision"] == 1
    assert opened["result"] == body["result"]
    assert opened["outline"]["sections"][0]["label"] == "A"
    listed = client.get("/api/projects").json()
    assert listed[0]["area_m2"] == 89.44


def test_next_save_uses_the_new_revision(client, project_id):
    assert save(client, project_id, outline(GABLE), revision=0).json()["revision"] == 1
    assert save(client, project_id, outline(GABLE, pitch12=12), revision=1).json()["revision"] == 2


def test_old_revision_is_a_conflict_and_changes_nothing(client, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    message = refused(
        save(client, project_id, outline(GABLE, pitch12=12), revision=0), 409, "revision_conflict"
    )
    assert "Reload" in message
    opened = client.get(f"/api/projects/{project_id}").json()
    assert opened["revision"] == 1
    assert opened["outline"]["sections"][0]["pitch12"] == 6


def test_saving_updates_the_project_time(client, project_id):
    before = client.get(f"/api/projects/{project_id}").json()["updated_at"]
    save(client, project_id, outline(GABLE))
    assert client.get(f"/api/projects/{project_id}").json()["updated_at"] > before


def test_saving_a_confirmed_project_makes_it_a_draft_and_keeps_its_history(
    client, engine, project_id
):
    save(client, project_id, outline(GABLE))
    with Session(engine) as s:
        s.add(
            Measurement(
                project_id=uuid.UUID(project_id),
                version=1,
                engine_version="0.5.0",
                outline={"saved": "before"},
                result={"totals": {}},
                plan_area_m2=80.0,
                area_m2=89.44,
                estimated_share=0.0,
            )
        )
        s.get(Project, uuid.UUID(project_id)).status = "confirmed"
        s.commit()

    response = save(client, project_id, outline(GABLE, pitch12=12), revision=1)
    assert response.json()["status"] == "draft"
    assert client.get(f"/api/projects/{project_id}").json()["status"] == "draft"
    with Session(engine) as s:
        [kept] = s.execute(select(Measurement)).scalars().all()
        assert (kept.version, kept.outline, kept.area_m2) == (1, {"saved": "before"}, 89.44)


def test_an_empty_drawing_can_be_saved(client, project_id):
    response = save(client, project_id, {})
    assert response.status_code == 200
    codes = {i["code"] for i in response.json()["result"]["issues"]}
    assert codes == {"no_scale", "no_sections"}


def test_drawing_with_problems_is_saved_with_its_issues(client, project_id):
    data = outline(GABLE)
    data["sections"][0]["pitch12"] = None
    body = save(client, project_id, data).json()
    assert body["result"]["can_confirm"] is False
    assert "no_pitch" in {i["code"] for i in body["result"]["issues"]}


def test_page_change_is_refused_after_a_save(client, engine, tmp_path):
    from tests import files

    created = client.post(
        "/api/projects",
        data={"name": "Plan", "source_kind": "drawing"},
        files={"file": ("plan.pdf", files.pdf(pages=2))},
    ).json()
    save(client, created["id"], outline(GABLE))
    refused(
        client.put(f"/api/projects/{created['id']}/page", json={"page": 2}), 409, "already_drawn"
    )


# --- refused outlines -----------------------------------------------------------------------


def test_unknown_corner_ids_are_refused(client, project_id):
    data = outline(GABLE)
    data["sections"][0]["corners"] = ["c1", "c2", "c3", "c99"]
    assert "'c99'" in refused(save(client, project_id, data), 422, "invalid_outline")


def test_repeated_section_ids_are_refused(client, project_id):
    data = outline(GABLE)
    data["sections"][1]["id"] = data["sections"][0]["id"]
    assert "used twice" in refused(save(client, project_id, data), 422, "invalid_outline")


@pytest.mark.parametrize("low_edge", [["c1", "c3"], ["c1", "c1"], ["c5", "c6"]])
def test_low_edge_that_is_not_a_side_is_refused(client, project_id, low_edge):
    data = outline(GABLE)
    data["sections"][0]["low_edge"] = low_edge  # a diagonal, one corner, or another section's
    assert "not one of its sides" in refused(save(client, project_id, data), 422, "invalid_outline")


def test_low_edge_in_either_direction_is_fine(client, project_id):
    data = outline(GABLE)
    data["sections"][0]["low_edge"] = ["c2", "c1"]
    assert save(client, project_id, data).status_code == 200


@pytest.mark.parametrize("value", ["12", True, None, [1], {"v": 1}])
def test_positions_that_are_not_numbers_are_refused(client, project_id, value):
    data = outline(GABLE)
    data["corners"]["c1"]["x"] = value
    assert "'outline.corners.c1.x'" in refused(
        save(client, project_id, data), 422, "invalid_request"
    )


@pytest.mark.parametrize("word", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_infinity_are_refused(client, project_id, word):
    data = outline(GABLE)
    body = json.dumps({"revision": 0, "outline": data}).replace(
        json.dumps(data["corners"]["c1"]["x"]), word, 1
    )
    assert word in body
    response = client.put(
        f"/api/projects/{project_id}/outline",
        content=body,
        headers={"content-type": "application/json"},
    )
    refused(response, 422, "invalid_request")


def test_reference_positions_must_be_numbers_too(client, project_id):
    data = outline(GABLE)
    data["references"][0]["a"]["y"] = "460"
    refused(save(client, project_id, data), 422, "invalid_request")


def test_more_than_300_sections_is_refused(client, project_id):
    corners = {"a": {"x": 0, "y": 0}, "b": {"x": 10, "y": 0}, "c": {"x": 0, "y": 10}}
    data = {
        "corners": corners,
        "sections": [{"id": f"s{i}", "corners": ["a", "b", "c"]} for i in range(301)],
    }
    assert "at most 300 sections" in refused(save(client, project_id, data), 422, "invalid_outline")


def test_300_sections_are_allowed(client, project_id):
    corners = {f"c{i}": {"x": i * 10, "y": (i % 2) * 10} for i in range(302)}
    data = {
        "corners": corners,
        "sections": [
            {"id": f"s{i}", "corners": [f"c{i}", f"c{i + 1}", f"c{i + 2}"], "pitch12": 0}
            for i in range(300)
        ],
    }
    assert save(client, project_id, data).status_code == 200


def test_more_than_1000_corners_is_refused(client, project_id):
    data = {"corners": {f"c{i}": {"x": i, "y": 0} for i in range(1001)}}
    assert "at most 1000 corners" in refused(save(client, project_id, data), 422, "invalid_outline")


def test_low_edge_and_downhill_together_are_refused(client, project_id):
    data = outline(GABLE)
    data["sections"][0]["downhill_deg"] = 0
    assert "both low_edge and downhill_deg" in refused(
        save(client, project_id, data), 422, "invalid_request"
    )


def test_unknown_fields_are_refused(client, project_id):
    data = outline(GABLE) | {"colour": "red"}
    refused(save(client, project_id, data), 422, "invalid_request")


def test_negative_revision_is_refused(client, project_id):
    refused(save(client, project_id, outline(GABLE), revision=-1), 422, "invalid_request")


def test_refused_outline_changes_nothing(client, project_id):
    save(client, project_id, outline(GABLE))
    data = outline(GABLE)
    data["sections"][0]["corners"] = ["c1", "c99", "c3"]
    refused(save(client, project_id, data, revision=1), 422, "invalid_outline")
    assert client.get(f"/api/projects/{project_id}").json()["revision"] == 1


# --- edge notes ------------------------------------------------------------------------------


def test_notes_on_edges_that_no_longer_exist_are_dropped(client, project_id):
    data = outline(GABLE)
    data["edge_notes"] = {
        "c3|c4": {"type": None, "review": "confirmed"},  # the ridge: still there
        "c1|c3": {"type": "hip", "review": None},  # a diagonal: no such edge
        "old|gone": {"type": None, "review": "estimated"},
    }
    body = save(client, project_id, data).json()
    stored = client.get(f"/api/projects/{project_id}").json()["outline"]["edge_notes"]
    assert stored == {"c3|c4": {"type": None, "review": "confirmed"}}
    ridge = next(e for e in body["result"]["edges"] if e["key"] == "c3|c4")
    assert ridge["review"] == "confirmed"


def test_notes_of_a_section_being_fixed_are_kept(client, project_id):
    """A section that crosses itself has no measured edges, but its notes stay."""
    data = outline(GABLE)
    data["sections"][0]["corners"] = ["c1", "c3", "c2", "c4"]  # crosses itself for now
    data["sections"][0]["low_edge"] = ["c1", "c3"]
    data["edge_notes"] = {"c1|c4": {"type": None, "review": "estimated"}}
    body = save(client, project_id, data).json()
    assert "bad_shape" in {i["code"] for i in body["result"]["issues"]}
    stored = client.get(f"/api/projects/{project_id}").json()["outline"]["edge_notes"]
    assert stored == {"c1|c4": {"type": None, "review": "estimated"}}


# --- whose project --------------------------------------------------------------------------


def test_unknown_project_is_404(client):
    refused(save(client, uuid.uuid4(), outline(GABLE)), 404, "project_not_found")


def test_other_companys_project_is_404(client, engine):
    with Session(engine) as s:
        other = Company(name="Other company")
        s.add(other)
        s.flush()
        theirs = create_project(s, other.id, "Their roof").id
        s.commit()
    refused(save(client, theirs, outline(GABLE)), 404, "project_not_found")
    with Session(engine) as s:
        assert s.get(Outline, theirs).revision == 0
