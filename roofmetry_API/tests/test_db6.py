"""DB-6: address, building and several photos to choose from."""

import threading
import time
import uuid
from datetime import date, timedelta

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import DEFAULT_COMPANY_ID, Image, Location, Measurement, Project
from app.preparation import claim_next_location
from app.projects import create_project
from tests.conftest import alembic_config


def add_image(session, project_id, **values) -> Image:
    image_id = uuid.uuid4()
    data = {
        "id": image_id,
        "project_id": project_id,
        "source_kind": "photo",
        "file_name": "photo.jpg",
        "storage_key": f"{project_id}/{image_id}",
        "sha256": "0" * 64,
        "width_px": 2000,
        "height_px": 2000,
    }
    data.update(values)
    image = Image(**data)
    session.add(image)
    session.flush()
    session.refresh(image)
    return image


ADDRESS_PHOTO = {
    "origin": "address",
    "m_per_px": 0.075,
    "source_m_per_px": 0.15,
    "provider": "Free aerial photos",
    "attribution": "Photo (c) example source",
}


def add_location(session, project_id, **values) -> Location:
    data = {
        "project_id": project_id,
        "label": "1 Main Street",
        "lon": 7.44,
        "lat": 46.95,
        "match": "exact",
        "geocoder": "test",
    }
    data.update(values)
    location = Location(**data)
    session.add(location)
    session.flush()
    session.refresh(location)
    return location


# --- Done when: two selected photos and an address photo without pixel size -----


def test_two_selected_photos_are_refused(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    add_image(session, project.id, **ADDRESS_PHOTO)
    with pytest.raises(IntegrityError, match="images_one_selected"):
        add_image(session, project.id, **ADDRESS_PHOTO)


def test_several_photos_with_one_selected_are_allowed(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    add_image(session, project.id, **ADDRESS_PHOTO)
    add_image(session, project.id, **ADDRESS_PHOTO, selected=False)
    add_image(session, project.id, **ADDRESS_PHOTO, selected=False)
    selected = (
        session.execute(select(Image.selected).where(Image.project_id == project.id))
        .scalars()
        .all()
    )
    assert sorted(selected) == [False, False, True]


@pytest.mark.parametrize("missing", ["m_per_px", "source_m_per_px", "provider", "attribution"])
def test_address_photo_without_its_facts_is_refused(session, missing):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    with pytest.raises(IntegrityError, match="images_address_facts"):
        add_image(session, project.id, **{**ADDRESS_PHOTO, missing: None})


def test_address_image_must_be_a_photo(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    with pytest.raises(IntegrityError, match="images_address_facts"):
        add_image(session, project.id, **ADDRESS_PHOTO, source_kind="drawing")


def test_upload_needs_no_pixel_size(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Upload roof")
    image = add_image(session, project.id, source_kind="drawing")
    assert (image.origin, image.selected, image.m_per_px, image.rating) == (
        "upload",
        True,
        None,
        {},
    )


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({**ADDRESS_PHOTO, "origin": "scan"}, "images_origin_check"),
        ({"m_per_px": 0.0}, "images_m_per_px_check"),
        ({"source_m_per_px": -1.0}, "images_source_m_per_px_check"),
        (
            {"captured_from": date(2024, 5, 2), "captured_to": date(2024, 5, 1)},
            "images_dates",
        ),
    ],
)
def test_wrong_image_values_are_refused(session, values, constraint):
    project = create_project(session, DEFAULT_COMPANY_ID, "Roof")
    with pytest.raises(IntegrityError, match=constraint):
        add_image(session, project.id, **values)


# --- locations ------------------------------------------------------------------


def test_location_defaults(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    location = add_location(session, project.id)
    assert location.prep_status == "queued"
    assert (location.prep_step, location.prep_attempts, location.prep_error) == ("", 0, None)
    assert (location.heights, location.building, location.draft) == ({}, None, None)
    assert location.building_source == ""


def test_location_keeps_building_as_geojson(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    polygon = {
        "type": "Polygon",
        "coordinates": [[[7.44, 46.95], [7.441, 46.95], [7.441, 46.951], [7.44, 46.95]]],
    }
    location = add_location(session, project.id, building=polygon, building_id="osm/1")
    assert location.building == polygon


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"lon": 180.5}, "locations_lon_check"),
        ({"lat": -85.1}, "locations_lat_check"),
        ({"match": "close"}, "locations_match_check"),
        ({"prep_status": "done"}, "locations_prep_status_check"),
    ],
)
def test_wrong_location_values_are_refused(session, values, constraint):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    with pytest.raises(IntegrityError, match=constraint):
        add_location(session, project.id, **values)


def test_deleting_a_project_deletes_its_location_and_photos(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Address roof")
    project_id = project.id
    add_location(session, project_id)
    add_image(session, project_id, **ADDRESS_PHOTO)
    add_image(session, project_id, **ADDRESS_PHOTO, selected=False)
    session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
    assert (
        session.execute(select(Location).where(Location.project_id == project_id)).first() is None
    )
    assert session.execute(select(Image).where(Image.project_id == project_id)).first() is None


def test_measurement_source_defaults_to_empty(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Roof")
    m = Measurement(
        project_id=project.id,
        version=1,
        engine_version="1.0.0",
        outline={},
        result={},
        plan_area_m2=10.0,
        area_m2=11.0,
        estimated_share=0.0,
    )
    session.add(m)
    session.flush()
    session.refresh(m)
    assert m.source == {}


# --- Done when: projects made before this migration still open -------------------


def test_older_projects_keep_their_one_image_selected(engine, migrated_url):
    cfg = alembic_config(migrated_url)
    command.downgrade(cfg, "0004")
    try:
        with engine.begin() as conn:
            project_id = conn.execute(
                text(
                    "INSERT INTO projects (company_id, name) VALUES (:c, 'Before DB-6') "
                    "RETURNING id"
                ),
                {"c": DEFAULT_COMPANY_ID},
            ).scalar_one()
            conn.execute(
                text("INSERT INTO outlines (project_id, data, result) VALUES (:p, '{}', '{}')"),
                {"p": project_id},
            )
            conn.execute(
                text(
                    "INSERT INTO images (project_id, source_kind, file_name, storage_key, "
                    "sha256, width_px, height_px) VALUES (:p, 'drawing', 'plan.pdf', :k, "
                    "'abc', 1000, 800)"
                ),
                {"p": project_id, "k": f"{project_id}/old"},
            )
        command.upgrade(cfg, "head")
        with Session(engine) as s:
            project = s.get(Project, project_id)
            assert project is not None and project.name == "Before DB-6"
            images = s.execute(select(Image).where(Image.project_id == project_id)).scalars().all()
            assert len(images) == 1
            image = images[0]
            assert image.selected is True
            assert image.origin == "upload"
            assert image.file_name == "plan.pdf"
            assert image.rating == {}
    finally:
        command.upgrade(cfg, "head")
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM projects WHERE name = 'Before DB-6'"))


def test_going_down_deletes_unselected_photos_first(engine, migrated_url):
    cfg = alembic_config(migrated_url)
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Down again")
        project_id = project.id
        kept = add_image(s, project_id, **ADDRESS_PHOTO).id
        add_image(s, project_id, **ADDRESS_PHOTO, selected=False)
        add_image(s, project_id, **ADDRESS_PHOTO, selected=False)
        s.commit()
    try:
        command.downgrade(cfg, "0004")
        with engine.connect() as conn:
            ids = (
                conn.execute(text("SELECT id FROM images WHERE project_id = :p"), {"p": project_id})
                .scalars()
                .all()
            )
            assert ids == [kept]
            # The old one-image rule is back.
            with pytest.raises(IntegrityError, match="images_project_id_key"):
                conn.execute(
                    text(
                        "INSERT INTO images (project_id, source_kind, file_name, "
                        "storage_key, sha256, width_px, height_px) "
                        "VALUES (:p, 'photo', 'x.jpg', 'x', 'x', 1, 1)"
                    ),
                    {"p": project_id},
                )
    finally:
        command.upgrade(cfg, "head")
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project_id})


# --- Done when: two workers never prepare the same project -----------------------


@pytest.fixture
def queued_projects(engine):
    """Address projects waiting to be prepared, committed so other connections see them."""
    made: list[uuid.UUID] = []

    def make(count: int) -> list[uuid.UUID]:
        with Session(engine) as s:
            # Clear the queue of earlier tests, so only these rows are waiting.
            s.execute(text("UPDATE locations SET prep_status = 'ready'"))
            for i in range(count):
                project = create_project(s, DEFAULT_COMPANY_ID, f"Queued {i}")
                add_location(s, project.id)
                made.append(project.id)
            s.commit()
        return list(made)

    yield make
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects WHERE id = ANY(:ids)"), {"ids": made})


def test_second_worker_skips_the_project_the_first_holds(engine, queued_projects):
    [only] = queued_projects(1)
    worker_a, worker_b = Session(engine), Session(engine)
    try:
        assert claim_next_location(worker_a) == only  # not committed yet: row is locked
        assert claim_next_location(worker_b) is None  # skips it instead of waiting
        worker_a.commit()
        worker_b.rollback()
        assert claim_next_location(worker_b) is None  # it is running now, not queued
    finally:
        worker_a.close()
        worker_b.close()
    with Session(engine) as s:
        location = s.get(Location, only)
        assert (location.prep_status, location.prep_attempts) == ("running", 1)


def test_two_workers_started_together_never_share_a_project(engine, queued_projects):
    projects = queued_projects(30)
    claimed: dict[str, list[uuid.UUID]] = {"a": [], "b": []}
    start = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker(name: str) -> None:
        try:
            with Session(engine) as s:
                s.connection()  # connect first, so both really start at the same moment
                start.wait(timeout=10)
                while (project_id := claim_next_location(s)) is not None:
                    claimed[name].append(project_id)
                    time.sleep(0.02)  # "prepare" while holding the row, so the workers overlap
                    s.commit()
        except BaseException as error:  # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(n,)) for n in claimed]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert errors == []
    a, b = set(claimed["a"]), set(claimed["b"])
    assert len(a) == len(claimed["a"]) and len(b) == len(claimed["b"])  # no repeats
    assert a.isdisjoint(b)
    assert a | b == set(projects)
    assert a and b, "both workers should have done some of the work, or they did not overlap"
    print(f"worker a: {len(a)}, worker b: {len(b)}")


def test_a_stuck_running_project_is_taken_again(engine, queued_projects):
    [only] = queued_projects(1)
    with Session(engine) as s:
        assert claim_next_location(s) == only
        s.commit()
        assert claim_next_location(s) is None  # still fresh, so nobody else takes it
        s.execute(
            text(
                "UPDATE locations SET prep_changed_at = now() - interval '1 hour' "
                "WHERE project_id = :p"
            ),
            {"p": only},
        )
        s.commit()
        assert claim_next_location(s, stale_after=timedelta(minutes=10)) == only
        s.commit()
        assert s.get(Location, only).prep_attempts == 2


def test_oldest_waiting_project_comes_first(engine, queued_projects):
    first, second = queued_projects(2)
    with Session(engine) as s:
        s.execute(
            text(
                "UPDATE locations SET prep_changed_at = now() - interval '5 minutes' "
                "WHERE project_id = :p"
            ),
            {"p": second},
        )
        s.commit()
        assert claim_next_location(s) == second
        assert claim_next_location(s) == first
        s.commit()
