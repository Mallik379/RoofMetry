"""DB-4: confirmed measurements cannot be changed."""

import uuid

import pytest
from alembic import command
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from app.models import DEFAULT_COMPANY_ID, Measurement
from app.projects import create_project
from tests.conftest import alembic_config

FINAL = "confirmed measurements cannot be changed"


def make_measurement(session, project_id, **values) -> Measurement:
    data = {
        "project_id": project_id,
        "version": 1,
        "engine_version": "1.0.0",
        "outline": {"corners": {}, "sections": []},
        "result": {"can_confirm": True},
        "plan_area_m2": 80.0,
        "area_m2": 89.44,
        "estimated_share": 0.09,
    }
    data.update(values)
    m = Measurement(**data)
    session.add(m)
    session.flush()
    session.refresh(m)
    return m


@pytest.fixture
def stored(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    return make_measurement(session, project.id)


def row_values(session, measurement_id):
    return session.execute(
        text("SELECT version, area_m2, outline, result FROM measurements WHERE id = :id"),
        {"id": measurement_id},
    ).one()


@pytest.mark.parametrize(
    "assignment",
    [
        "area_m2 = 1000",
        "version = 2",
        "outline = '{}'",
        "result = '{}'",
        "engine_version = '9.9.9'",
        "estimated_share = 0",
        "created_at = now()",
        "area_m2 = area_m2",  # even an update that changes nothing
    ],
)
def test_update_on_a_confirmed_row_fails(session, stored, assignment):
    before = row_values(session, stored.id)
    nested = session.begin_nested()
    with pytest.raises(ProgrammingError, match=FINAL):
        session.execute(
            text(f"UPDATE measurements SET {assignment} WHERE id = :id"), {"id": stored.id}
        )
    nested.rollback()
    assert row_values(session, stored.id) == before


def test_update_through_the_model_fails(session, stored):
    stored.area_m2 = 1.0
    with pytest.raises(ProgrammingError, match=FINAL):
        session.flush()


def test_bulk_update_of_all_rows_fails(session, stored):
    with pytest.raises(ProgrammingError, match=FINAL):
        session.execute(text("UPDATE measurements SET engine_version = 'x'"))


def test_deleting_the_project_removes_its_measurements(session, stored):
    project_id = stored.project_id
    make_measurement(session, project_id, version=2)
    session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
    count = session.execute(
        select(func.count()).select_from(Measurement).where(Measurement.project_id == project_id)
    ).scalar_one()
    assert count == 0


def test_new_versions_are_added_beside_the_old(session, stored):
    second = make_measurement(session, stored.project_id, version=2, area_m2=95.0)
    rows = session.execute(
        select(Measurement.version, Measurement.area_m2)
        .where(Measurement.project_id == stored.project_id)
        .order_by(Measurement.version)
    ).all()
    assert rows == [(1, 89.44), (2, 95.0)]
    assert second.created_at is not None and isinstance(second.id, uuid.UUID)


def test_same_version_twice_is_refused(session, stored):
    with pytest.raises(IntegrityError, match="measurements_project_id_version_key"):
        make_measurement(session, stored.project_id, version=1)


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"version": 0}, "measurements_version_check"),
        ({"plan_area_m2": 0.0, "area_m2": 0.0}, "measurements_plan_area_m2_check"),
        ({"estimated_share": -0.01}, "measurements_estimated_share_check"),
        ({"estimated_share": 1.01}, "measurements_estimated_share_check"),
        ({"plan_area_m2": 80.0, "area_m2": 79.9}, "measurements_check"),
    ],
)
def test_wrong_values_are_refused(session, values, constraint):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    with pytest.raises(IntegrityError, match=constraint):
        make_measurement(session, project.id, **values)


@pytest.mark.parametrize("share", [0.0, 1.0])
def test_estimated_share_limits_are_allowed(session, share):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    assert make_measurement(session, project.id, estimated_share=share).estimated_share == share


def test_area_equal_to_plan_area_is_allowed(session):
    """A flat roof: area and plan area are the same, apart from rounding."""
    project = create_project(session, DEFAULT_COMPANY_ID, "Flat")
    m = make_measurement(session, project.id, plan_area_m2=50.0, area_m2=50.0 - 0.0000005)
    assert m.area_m2 < m.plan_area_m2


def test_downgrade_removes_trigger_and_function(engine, migrated_url):
    cfg = alembic_config(migrated_url)
    command.downgrade(cfg, "0003")
    try:
        with Session(engine) as s:
            fn = s.execute(
                text("SELECT count(*) FROM pg_proc WHERE proname = 'measurements_are_final'")
            ).scalar_one()
        assert fn == 0
    finally:
        command.upgrade(cfg, "head")
    with Session(engine) as s:
        trigger = s.execute(
            text("SELECT count(*) FROM pg_trigger WHERE tgname = 'measurements_no_update'")
        ).scalar_one()
    assert trigger == 1
