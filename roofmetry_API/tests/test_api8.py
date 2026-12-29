"""API-8: confirming."""

import threading
import time
import uuid

import cv2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Company, Measurement, Project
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


def save(client, project_id, data, revision):
    response = client.put(
        f"/api/projects/{project_id}/outline", json={"revision": revision, "outline": data}
    )
    assert response.status_code == 200, response.text
    return response.json()


def confirm(client, project_id, revision):
    return client.post(f"/api/projects/{project_id}/confirm", json={"revision": revision})


def stored(engine, project_id) -> list[dict]:
    """Every measurement row of the project, read straight from the table."""
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM measurements WHERE project_id = :p ORDER BY version"),
            {"p": project_id},
        ).mappings()
        return [dict(r) for r in rows]


def status(engine, project_id) -> str:
    with Session(engine) as s:
        return s.get(Project, uuid.UUID(project_id)).status


# --- confirming ----------------------------------------------------------------------------


def test_confirm_stores_version_1_and_confirms_the_project(client, engine, project_id):
    saved = save(client, project_id, outline(GABLE), revision=0)
    response = confirm(client, project_id, 1)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["version"] == 1 and body["outline_revision"] == 1
    assert body["area_m2"] == 89.44 and body["plan_area_m2"] == 80.0
    assert body["estimated_share"] == 0.0
    assert body["result"] == saved["result"]  # measured again, same answer
    assert body["outline"]["sections"][0]["label"] == "A"
    assert status(engine, project_id) == "confirmed"
    assert client.get(f"/api/projects/{project_id}").json()["status"] == "confirmed"
    [row] = stored(engine, project_id)
    assert row["engine_version"] == body["engine_version"]


def test_confirming_the_same_revision_twice_returns_the_first_row(client, engine, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    first = confirm(client, project_id, 1)
    again = confirm(client, project_id, 1)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    assert len(stored(engine, project_id)) == 1


def test_estimated_edges_are_stored_with_their_share(client, engine, project_id):
    data = outline(GABLE)
    data["edge_notes"] = {"c3|c4": {"type": None, "review": "estimated"}}
    save(client, project_id, data, revision=0)
    body = confirm(client, project_id, 1).json()
    assert body["estimated_share"] == pytest.approx(10 / 46, abs=1e-4)
    assert stored(engine, project_id)[0]["estimated_share"] == body["estimated_share"]


# --- Done when: confirming with a blocker --------------------------------------------------


def test_confirming_with_a_blocker_is_not_ready_and_stores_nothing(client, engine, project_id):
    data = outline(GABLE)
    data["sections"][1]["pitch12"] = None
    save(client, project_id, data, revision=0)
    response = confirm(client, project_id, 1)
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "not_ready"
    assert "Section B has no pitch" in body["message"]
    assert [(b["code"], b["level"], b["section_id"]) for b in body["blockers"]] == [
        ("no_pitch", "blocker", data["sections"][1]["id"])
    ]
    assert stored(engine, project_id) == []
    assert status(engine, project_id) == "draft"


def test_every_blocker_is_listed(client, project_id):
    data = outline(GABLE)
    data["references"] = data["references"][:1]  # one length: enough to see, not to confirm
    data["sections"][0]["pitch12"] = None
    save(client, project_id, data, revision=0)
    body = confirm(client, project_id, 1).json()
    assert {b["code"] for b in body["blockers"]} == {"one_reference", "no_pitch"}


def test_an_empty_drawing_is_not_ready(client, project_id):
    body = confirm(client, project_id, 0).json()
    assert body["code"] == "not_ready"
    assert {b["code"] for b in body["blockers"]} == {"no_scale", "no_sections"}


def test_an_unclear_edge_on_a_photo_blocks_until_it_is_decided(client, engine):
    from tests.test_api7 import TOP, leaves_over_top, roof

    png = cv2.imencode(".png", cv2.cvtColor(leaves_over_top(), cv2.COLOR_GRAY2BGR))[1]
    created = client.post(
        "/api/projects",
        data={"name": "Roof", "source_kind": "photo"},
        files={"file": ("roof.png", png.tobytes(), "image/png")},
    ).json()
    save(client, created["id"], roof(), revision=0)
    body = confirm(client, created["id"], 1).json()
    assert body["code"] == "not_ready"
    assert [(b["code"], b["edge_key"]) for b in body["blockers"]] == [("unclear_edge", TOP)]

    decided = roof() | {"edge_notes": {TOP: {"type": None, "review": "estimated"}}}
    save(client, created["id"], decided, revision=1)
    response = confirm(client, created["id"], 2)
    assert response.status_code == 201
    assert response.json()["estimated_share"] == 0.25


# --- old revision ----------------------------------------------------------------------------


def test_an_old_revision_is_a_conflict(client, engine, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    save(client, project_id, outline(GABLE, pitch12=8), revision=1)
    response = confirm(client, project_id, 1)  # revision 1 was never confirmed; 2 is current
    assert response.status_code == 409
    assert response.json()["code"] == "revision_conflict"
    assert set(response.json()) == {"code", "message"}
    assert stored(engine, project_id) == []


def test_a_revision_from_the_future_is_a_conflict(client, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    assert confirm(client, project_id, 7).json()["code"] == "revision_conflict"


def test_negative_revision_is_refused(client, project_id):
    assert confirm(client, project_id, -1).json()["code"] == "invalid_request"


# --- Done when: two confirms at the same moment -------------------------------------------


def test_two_confirms_at_the_same_moment_store_one_row(client, engine, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    answers: list = [None, None]

    def send(i: int) -> None:
        answers[i] = confirm(client, project_id, 1)

    # Hold the project's lock so both requests are waiting at the same moment.
    with engine.connect() as holder:
        holder.execute(text("SELECT 1 FROM projects WHERE id = :p FOR UPDATE"), {"p": project_id})
        threads = [threading.Thread(target=send, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with engine.connect() as probe:
                waiting = probe.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                        "AND query LIKE '%FOR UPDATE%' AND datname = current_database()"
                    )
                ).scalar_one()
            if waiting == 2:
                break
            time.sleep(0.02)
        assert waiting == 2, "both confirms should be waiting for the lock"
        holder.rollback()  # let them go
    for t in threads:
        t.join(timeout=20)

    codes = sorted(a.status_code for a in answers)
    assert codes == [200, 201]  # one stored the row, the other got that same row
    assert answers[0].json() == answers[1].json()
    rows = stored(engine, project_id)
    assert [r["version"] for r in rows] == [1]


def test_the_database_refuses_a_second_row_for_one_revision(engine, project_id):
    """Even without the lock, the unique rule keeps one row per confirmed revision."""

    def row(version: int) -> Measurement:
        return Measurement(
            project_id=uuid.UUID(project_id),
            version=version,
            outline_revision=3,
            engine_version="0.7.0",
            outline={},
            result={},
            plan_area_m2=10,
            area_m2=10,
            estimated_share=0,
        )

    with Session(engine) as s:
        s.add(row(1))
        s.commit()
        s.add(row(2))
        with pytest.raises(IntegrityError, match="outline_revision"):
            s.commit()


# --- Done when: editing afterwards leaves the first version unchanged ----------------------


def test_editing_afterwards_leaves_the_first_version_unchanged(client, engine, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    first = confirm(client, project_id, 1).json()
    [version_1] = stored(engine, project_id)

    # Change the roof: steeper pitch, and a corner moved.
    changed = outline(GABLE, pitch12=12)
    changed["corners"]["c1"]["x"] += 40
    after = save(client, project_id, changed, revision=1)
    assert after["status"] == "draft"
    assert status(engine, project_id) == "draft"
    assert stored(engine, project_id) == [version_1]  # every column, unchanged

    second = confirm(client, project_id, 2)
    assert second.status_code == 201
    assert second.json()["version"] == 2
    assert second.json()["area_m2"] != first["area_m2"]
    rows = stored(engine, project_id)
    assert rows[0] == version_1  # still exactly as confirmed
    assert rows[1]["outline"]["corners"]["c1"] == changed["corners"]["c1"]
    assert status(engine, project_id) == "confirmed"

    # The first version can still be fetched as it was.
    assert confirm(client, project_id, 1).json() == first


def test_history_lists_versions_newest_first(client, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    confirm(client, project_id, 1)
    save(client, project_id, outline(GABLE, pitch12=12), revision=1)
    confirm(client, project_id, 2)
    history = client.get(f"/api/projects/{project_id}/measurements").json()
    assert [(m["version"], m["outline_revision"]) for m in history] == [(2, 2), (1, 1)]
    assert set(history[0]) == {
        "id",
        "version",
        "outline_revision",
        "engine_version",
        "plan_area_m2",
        "area_m2",
        "estimated_share",
        "created_at",
    }
    assert history[0]["area_m2"] > history[1]["area_m2"]


def test_history_of_a_new_project_is_empty(client, project_id):
    assert client.get(f"/api/projects/{project_id}/measurements").json() == []


# --- whose project ------------------------------------------------------------------------


def test_other_companys_project_is_404_for_both(client, engine):
    with Session(engine) as s:
        other = Company(name="Other company")
        s.add(other)
        s.flush()
        theirs = create_project(s, other.id, "Their roof").id
        s.commit()
    assert confirm(client, theirs, 0).json()["code"] == "project_not_found"
    assert client.get(f"/api/projects/{theirs}/measurements").json()["code"] == "project_not_found"
    with Session(engine) as s:
        assert s.execute(select(Measurement)).scalars().all() == []


def test_deleting_a_project_deletes_its_measurements(client, engine, project_id):
    save(client, project_id, outline(GABLE), revision=0)
    confirm(client, project_id, 1)
    assert client.delete(f"/api/projects/{project_id}").status_code == 204
    assert stored(engine, project_id) == []


def test_a_confirm_that_loses_to_the_database_rule_answers_with_the_first_row(
    client, engine, project_id, monkeypatch
):
    """If a second confirm ever got past the lock, it still returns the first row."""
    from app.routes import projects as routes

    save(client, project_id, outline(GABLE), revision=0)
    first = confirm(client, project_id, 1).json()
    real_execute = Session.execute
    calls = {"n": 0}

    def hide_the_first_row_once(self, statement, *args, **kwargs):
        result = real_execute(self, statement, *args, **kwargs)
        if "outline_revision" in str(statement) and calls["n"] == 0:
            calls["n"] += 1
            return real_execute(self, select(Measurement).where(text("false")))
        return result

    monkeypatch.setattr(Session, "execute", hide_the_first_row_once)
    assert routes.IntegrityError  # the route handles the database's refusal
    again = confirm(client, project_id, 1)
    assert again.status_code == 200
    assert again.json() == first
    assert len(stored(engine, project_id)) == 1
