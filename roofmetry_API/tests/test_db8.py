"""DB-8: branding, reports, side photos and values checked on site."""

import threading
import uuid
from datetime import date

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    DEFAULT_COMPANY_ID,
    CheckedValue,
    Company,
    Measurement,
    Project,
    Report,
    SidePhoto,
)
from app.projects import create_project
from app.side_photos import save_side_photo
from tests.test_db5 import add_measurement, add_user


@pytest.fixture
def project(session) -> Project:
    return create_project(session, DEFAULT_COMPANY_ID, "Lot 7")


@pytest.fixture
def measurement(session, project) -> Measurement:
    return add_measurement(session, project.id, confirmed_by=None)


def add(session, row):
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def report(project_id, measurement_id, **values) -> Report:
    data = {
        "project_id": project_id,
        "measurement_id": measurement_id,
        "product": "roof",
        "version": 1,
        "storage_key": f"reports/{uuid.uuid4()}.pdf",
        "sha256": "0" * 64,
        "size_bytes": 1000,
    }
    return Report(**data | values)


def checked(measurement_id, **values) -> CheckedValue:
    data = {
        "measurement_id": measurement_id,
        "key": "area_m2",
        "measured": 89.44,
        "value": 90.1,
        "unit": "m2",
        "note": "Measured with a tape",
    }
    return CheckedValue(**data | values)


# --- Done when: a second photo of the same side replaces the first ------------------------


def test_a_second_photo_of_a_side_replaces_the_first(session, project):
    assert save_side_photo(session, project.id, "north", "a", date(2026, 5, 1)) is None
    assert save_side_photo(session, project.id, "east", "b") is None
    # The key of the old file comes back, so it can be deleted.
    assert save_side_photo(session, project.id, "north", "c", date(2026, 6, 1)) == "a"
    rows = session.execute(
        select(SidePhoto.side, SidePhoto.storage_key, SidePhoto.taken_on).order_by(SidePhoto.side)
    ).all()
    assert rows == [("east", "b", None), ("north", "c", date(2026, 6, 1))]


def test_the_table_itself_holds_one_photo_per_side(session, project):
    add(session, SidePhoto(project_id=project.id, side="north", storage_key="a"))
    with pytest.raises(IntegrityError, match="side_photos_pkey"):
        session.execute(
            text(
                "INSERT INTO side_photos (project_id, side, storage_key) VALUES (:p, 'north', 'b')"
            ),
            {"p": project.id},
        )


def test_two_photos_of_a_side_at_the_same_moment(engine):
    with Session(engine) as s:
        project_id = create_project(s, DEFAULT_COMPANY_ID, "Lot 7").id
        s.commit()
    replaced = []
    start = threading.Barrier(5)

    def send(n):
        start.wait()
        with Session(engine) as s:
            replaced.append(save_side_photo(s, project_id, "west", f"photo {n}"))
            s.commit()

    threads = [threading.Thread(target=send, args=(n,)) for n in range(5)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    try:
        with Session(engine) as s:
            left = s.execute(select(SidePhoto.storage_key)).scalars().all()
        # One is left, and every other file was named exactly once for deleting.
        assert len(left) == 1
        assert sorted([*left, *(r for r in replaced if r)]) == [f"photo {n}" for n in range(5)]
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM projects"))


def test_an_unknown_side_is_refused(session, project):
    with pytest.raises(IntegrityError, match="side_photos_side_check"):
        save_side_photo(session, project.id, "roof", "a")


# --- Done when: no report without a confirmed measurement ----------------------------------


def test_a_report_needs_a_confirmed_measurement(session, project, measurement):
    for wrong in (None, uuid.uuid4()):
        nested = session.begin_nested()
        with pytest.raises(IntegrityError, match="measurement_id"):
            add(session, report(project.id, wrong))
        nested.rollback()
    add(session, report(project.id, measurement.id))


def test_report_versions(session, project, measurement):
    add(session, report(project.id, measurement.id))
    add(session, report(project.id, measurement.id, version=2))
    add(session, report(project.id, measurement.id, product="gutter"))
    with pytest.raises(IntegrityError, match="reports_project_id_product_version_key"):
        add(session, report(project.id, measurement.id))


@pytest.mark.parametrize(
    ("values", "rule"),
    [
        ({"product": "garden"}, "reports_product_check"),
        ({"version": 0}, "reports_version_check"),
        ({"size_bytes": 0}, "reports_size_bytes_check"),
    ],
)
def test_wrong_report_values_are_refused(session, project, measurement, values, rule):
    with pytest.raises(IntegrityError, match=rule):
        add(session, report(project.id, measurement.id, **values))


# --- values checked on site ----------------------------------------------------------------


def test_the_newest_checked_value_counts_and_the_old_one_stays(session, measurement):
    user = add_user(session)
    add(session, checked(measurement.id, checked_by=user.id))
    add(session, checked(measurement.id, value=91.0, note="Measured again"))
    rows = session.execute(
        select(CheckedValue.value, CheckedValue.measured)
        .where(CheckedValue.measurement_id == measurement.id, CheckedValue.key == "area_m2")
        .order_by(CheckedValue.id.desc())
    ).all()
    assert rows == [(91.0, 89.44), (90.1, 89.44)]
    # The person leaves; what they measured stays.
    session.execute(text("DELETE FROM users"))
    assert session.execute(select(CheckedValue.checked_by)).scalars().all() == [None, None]


@pytest.mark.parametrize(
    ("values", "rule"),
    [
        ({"value": -1}, "checked_values_value_check"),
        ({"unit": "ft"}, "checked_values_unit_check"),
        ({"note": "ok"}, "checked_values_note_check"),
        ({"note": "x" * 501}, "checked_values_note_check"),
    ],
)
def test_wrong_checked_values_are_refused(session, measurement, values, rule):
    with pytest.raises(IntegrityError, match=rule):
        add(session, checked(measurement.id, **values))


# --- branding --------------------------------------------------------------------------------


def test_a_company_starts_with_plain_branding(session):
    company = add(session, Company(name="Birch Roofs"))
    assert (company.brand_colour, company.contact, company.logo_key) == ("#1b1d1a", "", None)


@pytest.mark.parametrize("colour", ["red", "#12345", "#1234567", "#12345g", "#123456\n;"])
def test_a_wrong_colour_is_refused(session, colour):
    with pytest.raises(IntegrityError, match="companies_brand_colour_check"):
        add(session, Company(name="Birch Roofs", brand_colour=colour))


def test_deleting_a_project_deletes_all_of_it(session, project, measurement):
    add(session, report(project.id, measurement.id))
    add(session, checked(measurement.id))
    save_side_photo(session, project.id, "north", "a")
    session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project.id})
    for table in (Report, CheckedValue, SidePhoto):
        assert session.execute(select(table)).first() is None
