"""DB-9: gutters, fascia, siding, commercial roofs and several buildings."""

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    DEFAULT_COMPANY_ID,
    BuildingGroup,
    Company,
    Outline,
    Project,
    Report,
    Takeoff,
)
from app.projects import create_project
from tests.conftest import alembic_config
from tests.test_db5 import add_measurement
from tests.test_db8 import add, report


@pytest.fixture
def group(session) -> BuildingGroup:
    return add(session, BuildingGroup(company_id=DEFAULT_COMPANY_ID, name="Oak Court"))


def building(session, group, label, name="House") -> Project:
    return create_project(
        session, DEFAULT_COMPANY_ID, name, group_id=group and group.id, group_label=label
    )


# --- Done when: labels in a group, and deleting a group -------------------------------------


def test_the_same_label_twice_in_a_group_is_refused(session, group):
    building(session, group, "A")
    building(session, group, "B")
    with pytest.raises(IntegrityError, match="projects_group_label"):
        building(session, group, "A", name="Another house")


def test_the_same_label_is_fine_elsewhere(session, group):
    other = add(session, BuildingGroup(company_id=DEFAULT_COMPANY_ID, name="Elm Court"))
    building(session, group, "A")
    building(session, other, "A")
    # Projects without a group all have the empty label.
    building(session, None, "")
    building(session, None, "")


def test_deleting_a_group_deletes_its_buildings(session, group):
    inside = [building(session, group, label).id for label in "AB"]
    alone = building(session, None, "").id
    add_measurement(session, inside[0], confirmed_by=None)
    add(session, report(None, None, group_id=group.id))
    session.execute(text("DELETE FROM building_groups WHERE id = :id"), {"id": group.id})
    session.expire_all()
    assert session.execute(select(Project.id)).scalars().all() == [alone]
    assert session.execute(select(Outline.project_id)).scalars().all() == [alone]
    assert session.execute(select(Report)).first() is None


def test_deleting_one_building_keeps_the_others(session, group):
    first, second = building(session, group, "A"), building(session, group, "B")
    session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": first.id})
    session.expire_all()
    assert session.execute(select(Project.id)).scalars().all() == [second.id]
    assert session.get(BuildingGroup, group.id) is not None


# --- takeoffs ---------------------------------------------------------------------------------


def test_one_takeoff_per_product_of_a_confirmed_roof(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    m = add_measurement(session, project.id, confirmed_by=None)
    first = add(session, Takeoff(measurement_id=m.id, product="gutter", result={"length_m": 20}))
    assert first.options == {}
    add(session, Takeoff(measurement_id=m.id, product="fascia", result={}))
    nested = session.begin_nested()
    with pytest.raises(IntegrityError, match="takeoffs_measurement_id_product_key"):
        add(session, Takeoff(measurement_id=m.id, product="gutter", result={}))
    nested.rollback()
    nested = session.begin_nested()
    with pytest.raises(IntegrityError, match="takeoffs_product_check"):
        add(session, Takeoff(measurement_id=m.id, product="roof", result={}))
    nested.rollback()
    with pytest.raises(IntegrityError, match="measurement_id"):
        add(session, Takeoff(measurement_id=None, product="siding", result={}))


# --- reports of a group -------------------------------------------------------------------------


def test_a_report_has_exactly_one_owner(session, group):
    project = building(session, group, "A")
    m = add_measurement(session, project.id, confirmed_by=None)
    add(session, report(project.id, m.id))
    add(session, report(None, None, group_id=group.id))
    for wrong in (
        report(None, None),
        report(project.id, None),  # still no report without a confirmed measurement
        report(None, m.id),
        report(project.id, m.id, group_id=group.id),
        report(project.id, None, group_id=group.id),
    ):
        nested = session.begin_nested()
        with pytest.raises(IntegrityError, match="reports_one_owner"):
            add(session, wrong)
        nested.rollback()
    with pytest.raises(IntegrityError, match="reports_group_version"):
        add(session, report(None, None, group_id=group.id))


def test_deleting_a_company_deletes_its_groups(session):
    company = add(session, Company(name="Closing company"))
    add(session, BuildingGroup(company_id=company.id, name="Theirs"))
    session.execute(text("DELETE FROM companies WHERE id = :id"), {"id": company.id})
    assert session.execute(select(BuildingGroup)).first() is None


# --- going down -----------------------------------------------------------------------------------


def test_going_down_keeps_the_buildings_and_drops_group_reports(engine, migrated_url):
    cfg = alembic_config(migrated_url)
    command.downgrade(cfg, "0009")
    try:
        with engine.begin() as conn:
            c = {"c": DEFAULT_COMPANY_ID}
            group = conn.execute(
                text(
                    "INSERT INTO building_groups (company_id, name) VALUES (:c, 'G') RETURNING id"
                ),
                c,
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO projects (company_id, name, group_id, group_label) "
                    "VALUES (:c, 'House', :g, 'A')"
                ),
                c | {"g": group},
            )
            conn.execute(
                text(
                    "INSERT INTO reports (group_id, product, version, storage_key, sha256, "
                    "size_bytes) VALUES (:g, 'roof', 1, 'k', 'x', 1)"
                ),
                {"g": group},
            )
        command.downgrade(cfg, "0008")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT name FROM projects")).scalars().all() == ["House"]
            assert conn.execute(text("SELECT count(*) FROM reports")).scalar_one() == 0
    finally:
        command.upgrade(cfg, "head")
        with Session(engine) as s:
            s.execute(text("DELETE FROM projects"))
            s.commit()
