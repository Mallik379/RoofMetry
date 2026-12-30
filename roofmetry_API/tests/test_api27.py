"""API-27: automatic results."""

import copy
from datetime import date

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app import automatic
from app.automatic import confirm_alone, reasons_to_wait
from app.models import (
    DEFAULT_COMPANY_ID,
    Image,
    Location,
    Measurement,
    Outline,
    Website,
)
from app.settings import get_settings
from tests.test_api12 import clear
from tests.test_api14 import (  # noqa: F401
    TODAY,
    client,
    confirm,
    get,
    new_project,
    prepare,
    put,
    storage,
)
from tests.test_api18 import pages


@pytest.fixture
def allowed(monkeypatch):
    settings = get_settings().model_copy(update={"AUTO_RESULTS_ALLOWED": True})
    monkeypatch.setattr(automatic, "get_settings", lambda: settings)
    monkeypatch.setattr("app.routes.websites.get_settings", lambda: settings)


@pytest.fixture
def switched_on(engine, allowed):
    def switch(on: bool):
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE companies SET auto_confirm = :on WHERE id = :id"),
                {"on": on, "id": DEFAULT_COMPANY_ID},
            )

    switch(True)
    yield
    switch(False)


@pytest.fixture
def no_trees(monkeypatch):
    """The made-up photos have no infrared band; here they do, with a bare roof on it."""
    real = automatic.reasons_to_wait

    def known(outline, result, draft, image, location, today):
        image.rating = {**image.rating, "trees": image.rating["trees"] or 0.0}
        return real(outline, result, draft, image, location, today)

    monkeypatch.setattr(automatic, "reasons_to_wait", known)


def with_ridge():
    """The clear photo, with one side of the roof darker than the other, like in the sun."""
    picture = clear()
    middle = picture.shape[0] // 2
    lower = picture[middle:]
    lower[lower[..., 0] > 130] -= 30
    return picture


def measured(engine) -> list[Measurement]:
    with Session(engine) as s:
        return list(s.execute(select(Measurement)).scalars())


# --- it works ---------------------------------------------------------------------------------


def test_a_clear_roof_is_confirmed_by_the_worker(client, engine, storage, switched_on, no_trees):  # noqa: F811
    project = new_project(engine)
    prepare(engine, storage, {2025: with_ridge()})
    body = get(client, project)
    assert (body["status"], body["revision"], body["waits_for_a_person"]) == ("confirmed", 1, [])
    [row] = measured(engine)
    assert row.automatic is True and row.confirmed_by is None
    assert float(row.area_m2) == pytest.approx(89.44, rel=0.01)
    [entry] = [
        e for e in client.get("/api/audit").json()["entries"]
        if e["action"] == "measurement_confirmed"
    ]  # fmt: skip
    assert entry["actor"] == "automatic"
    # The report says so on its first page.
    made = client.post(f"/api/projects/{project}/reports", json={}).json()
    pdf = pages(client.get(f"/api/reports/{made['id']}/download").content)
    assert "Automatic. Not checked by a person." in pdf[0]
    assert not any("Confirmed by" in page for page in pdf)


def test_a_person_can_check_it_afterwards(client, engine, storage, switched_on, no_trees):  # noqa: F811
    project = new_project(engine)
    prepare(engine, storage, {2025: with_ridge()})
    body = get(client, project)
    assert put(client, project, 1, body["outline"] | {"draft": "checked"}).status_code == 200
    answer = confirm(client, project, 2)
    assert answer.status_code == 201, answer.text
    first, second = sorted(measured(engine), key=lambda m: m.version)
    assert (first.automatic, second.automatic) == (True, False)
    assert second.confirmed_by is not None
    made = client.post(f"/api/projects/{project}/reports", json={}).json()
    assert "Automatic" not in "".join(
        pages(client.get(f"/api/reports/{made['id']}/download").content)
    )


# --- it is off at first ---------------------------------------------------------------------------


def test_off_unless_the_company_and_the_server_allow_it(client, engine, storage, no_trees):  # noqa: F811
    assert get_settings().AUTO_RESULTS_ALLOWED is False
    project = new_project(engine)
    prepare(engine, storage, {2025: with_ridge()})
    assert get(client, project)["status"] == "draft" and measured(engine) == []
    assert get(client, project)["waits_for_a_person"] == []  # nobody asked for it
    # The company alone is not enough.
    with engine.begin() as conn:
        conn.execute(text("UPDATE companies SET auto_confirm = true"))
    try:
        assert confirm_alone(sessionmaker(engine), storage, project, lambda: TODAY) is False
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE companies SET auto_confirm = false"))


def test_it_cannot_be_switched_on_before_the_comparison(client, engine):  # noqa: F811
    body = {"products": ["roof"], "auto_confirm": True}
    refused = client.put("/api/ordering", json=body)
    assert (refused.status_code, refused.json()["code"]) == (409, "not_compared_yet")
    assert client.get("/api/ordering").json()["auto_confirm_allowed"] is False
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM websites"))


def test_and_after_it_a_manager_can(client, engine, allowed):  # noqa: F811
    body = {"products": ["roof"], "auto_confirm": True}
    assert client.put("/api/ordering", json=body).json()["auto_confirm"] is True
    assert client.put("/api/ordering", json={"products": ["roof"]}).json()["auto_confirm"] is False
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM websites"))


# --- Done when: each condition alone makes the project wait ------------------------------------------


@pytest.fixture
def ready(client, engine, storage, allowed, no_trees):  # noqa: F811
    """A project the worker would confirm, prepared while the switch was still off."""
    project = new_project(engine)
    prepare(engine, storage, {2025: with_ridge()})
    with engine.begin() as conn:
        conn.execute(text("UPDATE companies SET auto_confirm = true"))
    yield project
    with engine.begin() as conn:
        conn.execute(text("UPDATE companies SET auto_confirm = false"))


def look(engine, storage, project, today=TODAY) -> bool:  # noqa: F811
    return confirm_alone(
        sessionmaker(engine, expire_on_commit=False), storage, project, lambda: today
    )


def test_with_nothing_broken_it_is_confirmed(engine, storage, ready):  # noqa: F811
    assert look(engine, storage, ready) is True
    assert look(engine, storage, ready) is False  # and only once
    assert len(measured(engine)) == 1


def rating(image, location, saved, **change):
    image.rating = {**image.rating, **change}


def reason(name):
    def change(image, location, saved):
        image.rating = {**image.rating, "reasons": [*image.rating["reasons"], name]}

    return change


def taken(first, last):
    def do(image, location, saved):
        image.captured_from, image.captured_to = date.fromisoformat(first), date.fromisoformat(last)

    return do


def without_faces(image, location, saved):
    location.heights = {**location.heights, "faces": []}


def both(change):
    """The automatic drawing itself, so that nobody has changed it."""

    def do(image, location, saved):
        data = copy.deepcopy(saved.data)
        change(data)
        location.draft = saved.data = data

    return do


def no_pitch(data):
    data["sections"][0]["pitch12"] = None


def steep(data):
    data["sections"][0]["pitch12"] = 30


def typed(data):
    data["sections"][0]["pitch_source"] = "person"


def by_a_person(image, location, saved):
    data = copy.deepcopy(saved.data)
    next(iter(data["corners"].values()))["x"] += 0.5
    saved.data = data


def shadow(storage, image, saved):  # noqa: F811
    """A deep shadow along the upper side of the roof only."""
    import cv2
    import numpy as np

    from app.measuring import working_key

    key = working_key(image)
    pixels = cv2.imdecode(np.frombuffer(storage.get(key), np.uint8), cv2.IMREAD_COLOR)
    pixels[: round(min(c["y"] for c in saved.data["corners"].values())) + 25] = 12
    image.storage_key += "-dark"
    storage.put(working_key(image), cv2.imencode(".png", pixels)[1].tobytes())


BROKEN = {
    "no height data": (without_faces, {"no_heights"}),
    "photo not usable": (lambda *a: rating(*a, usable=False), {"photo_not_usable"}),
    "photo incomplete": (reason("incomplete"), {"photo_not_usable"}),
    "only the rough photo": (reason("rough"), {"photo_not_usable"}),
    "a blocker": (both(no_pitch), {"blocker"}),
    "a warning": (both(steep), {"warning"}),
    "a pitch from a person": (both(typed), {"pitch_not_from_heights"}),
    "a border that is not clear": (None, {"unclear_border"}),
    "not aligned": (reason("not_aligned"), {"not_aligned"}),
    "too many trees": (lambda *a: rating(*a, trees=0.051), {"trees"}),
    "old heights": (lambda *_: None, {"old_heights"}),
    "photo and heights far apart": (taken("2022-12-01", "2022-12-01"), {"too_far_apart"}),
    "changed by a person": (by_a_person, {"not_automatic"}),
}


@pytest.mark.parametrize("name", BROKEN)
def test_one_broken_condition_waits_for_a_person(client, engine, storage, ready, name):  # noqa: F811
    change, codes = BROKEN[name]
    with Session(engine) as s:
        image = s.execute(select(Image).where(Image.selected)).scalar_one()
        location, saved = s.get(Location, ready), s.get(Outline, ready)
        if change:
            change(image, location, saved)
        else:
            shadow(storage, image, saved)
        s.commit()
    # The same photo and heights, six years and a month later: only their age counts then.
    today = date(2031, 4, 10) if name == "old heights" else TODAY
    assert look(engine, storage, ready, today) is False
    assert measured(engine) == [] and get(client, ready)["status"] == "draft"

    with Session(engine) as s:
        from app.engine import Outline as Shape
        from app.measuring import measure_on

        image = s.execute(select(Image).where(Image.selected)).scalar_one()
        location, saved = s.get(Location, ready), s.get(Outline, ready)
        result = measure_on(Shape.model_validate(saved.data), image, location, storage)
        found = automatic.reasons_to_wait(
            saved.data, result.model_dump(mode="json"), location.draft, image, location, today
        )
    got = {r.code for r in found}
    assert got == codes
    assert all(r.message.endswith(".") for r in found)


def test_what_is_not_known_waits(engine, client, storage, ready):  # noqa: F811
    with Session(engine) as s:
        image = s.execute(select(Image).where(Image.selected)).scalar_one()
        location, saved = s.get(Location, ready), s.get(Outline, ready)
        s.expunge_all()

    def why(image=image, location=location):
        # Without the stand-in for the infrared band.
        found = reasons_to_wait(saved.data, saved.result, location.draft, image, location, TODAY)
        return {r.code for r in found}

    assert why() == {"trees_unknown"}
    image.rating = {**image.rating, "trees": 0.05}
    assert why() == set()  # exactly 5% is allowed
    location.heights = {**location.heights, "captured_from": None, "captured_to": None}
    assert why() == {"old_heights", "too_far_apart"}
    assert "photo_not_usable" in why(image=None)


def test_the_reasons_are_told(client, engine, storage, switched_on):  # noqa: F811
    project = new_project(engine)
    prepare(engine, storage, {2025: with_ridge()})  # its photo has no infrared band
    body = get(client, project)
    assert body["status"] == "draft"
    assert [r["code"] for r in body["waits_for_a_person"]] == ["trees_unknown"]


def test_a_failure_here_leaves_the_project_ready(client, engine, storage, switched_on, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.automatic.measure_on", lambda *a: 1 / 0)
    project = new_project(engine)
    prepare(engine, storage, {2025: with_ridge()})
    body = get(client, project)
    assert (body["status"], body["location"]["prep"]["status"]) == ("draft", "ready")


# --- new requests prepare themselves -----------------------------------------------------------------


from tests.test_api25 import (  # noqa: F401
    client_for,
    company,
    db,
    follow,
    no_internet,
    only,
    overture,
    picture,
    price,
    release_root,
    send,
    team,
    token_of,
    visitor,
)


def test_a_new_request_makes_its_project(team, visitor, db):  # noqa: F811
    offers = {"products": ["roof", "drawing"], "auto_prepare": True}
    assert team.put("/api/ordering", json=offers).json()["auto_prepare"] is True
    token = token_of(send(visitor))
    row = only(team)
    assert row["state"] == "in_work" and row["project_id"]
    project = team.get(f"/api/projects/{row['project_id']}").json()
    assert project["location"]["prep"]["status"] == "queued" and project["status"] == "draft"
    assert follow(visitor, token).json()["state"] == "in_work"
    token_of(send(visitor, picture()))
    assert len(team.get("/api/projects").json()) == 2


def test_an_unpaid_request_is_not_prepared(team, visitor, db):  # noqa: F811
    db.query(Website).update({"auto_prepare": True})
    price(db, "roof", 4900)
    company(db, customer_payment=True)
    token_of(send(visitor))
    assert only(team)["state"] == "waiting_for_payment" and team.get("/api/projects").json() == []


def test_a_request_survives_when_preparing_fails(team, visitor, db, monkeypatch):  # noqa: F811
    db.query(Website).update({"auto_prepare": True})
    db.commit()
    monkeypatch.setattr("app.request_projects.project_of", lambda *a: 1 / 0)
    token_of(send(visitor))
    assert only(team)["state"] == "new"


def test_the_follow_page_says_that_nobody_checked_it(team, visitor, db, engine):  # noqa: F811
    from tests.test_api25 import draw, started

    token, project = started(team, visitor)
    confirm(team, project, draw(team, project))
    assert follow(visitor, token).json()["automatic"] is False
    # A newer one that nobody looked at. A stored measurement itself can never be changed.
    first = db.execute(select(Measurement)).scalar_one()
    names = [c.key for c in Measurement.__table__.columns if c.key not in ("id", "created_at")]
    values = {k: getattr(first, k) for k in names}
    values |= {"version": 2, "outline_revision": 99, "automatic": True, "confirmed_by": None}
    db.add(Measurement(**values))
    db.commit()
    got = follow(visitor, token).json()
    assert got["automatic"] is True and "Not checked by a person." in got["words"]
