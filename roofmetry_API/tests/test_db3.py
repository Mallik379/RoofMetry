"""DB-3: outlines."""

import threading
import uuid

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import DEFAULT_COMPANY_ID, Outline, Project
from app.projects import create_project, save_outline
from tests.conftest import alembic_config

DRAWING_A = {"corners": {"c1": {"x": 1, "y": 1}}, "sections": [], "waste_pct": 10}
DRAWING_B = {"corners": {"c1": {"x": 9, "y": 9}}, "sections": [], "waste_pct": 15}


def test_new_project_gets_empty_outline(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    outline = session.get(Outline, project.id)
    assert outline is not None
    assert outline.revision == 0
    assert outline.data == {} and outline.result == {}


def test_two_saves_from_the_same_revision(session):
    """Done when: one succeeds and the other changes nothing."""
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")

    first = save_outline(session, project.id, 0, DRAWING_A, {"can_confirm": False})
    second = save_outline(session, project.id, 0, DRAWING_B, {"can_confirm": True})

    assert first == 1
    assert second is None
    outline = session.get(Outline, project.id)
    assert outline.revision == 1
    assert outline.data == DRAWING_A
    assert outline.result == {"can_confirm": False}


def test_next_save_uses_the_new_revision(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    assert save_outline(session, project.id, 0, DRAWING_A, {}) == 1
    assert save_outline(session, project.id, 1, DRAWING_B, {}) == 2
    assert session.get(Outline, project.id).data == DRAWING_B


def test_save_for_unknown_project_changes_nothing(session):
    assert save_outline(session, uuid.uuid4(), 0, DRAWING_A, {}) is None


@pytest.fixture
def committed_project(engine):
    """A project that is really committed, for tests with several connections."""
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Two tabs")
        s.commit()
        project_id = project.id
    yield project_id
    with Session(engine) as s:
        s.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
        s.commit()


def test_two_tabs_saving_at_the_same_moment(engine, committed_project):
    """Two connections both start from revision 0. The second waits, then changes nothing."""
    results: dict[str, int | None] = {}

    tab_a = Session(engine)
    results["a"] = save_outline(tab_a, committed_project, 0, DRAWING_A, {})  # holds the row

    def tab_b_saves():
        with Session(engine) as tab_b:
            results["b"] = save_outline(tab_b, committed_project, 0, DRAWING_B, {})
            tab_b.commit()

    thread = threading.Thread(target=tab_b_saves)
    thread.start()
    thread.join(timeout=1)
    assert thread.is_alive(), "tab B should wait while tab A has not committed"

    tab_a.commit()
    tab_a.close()
    thread.join(timeout=10)
    assert not thread.is_alive()

    assert results == {"a": 1, "b": None}
    with Session(engine) as s:
        outline = s.get(Outline, committed_project)
        assert outline.revision == 1
        assert outline.data == DRAWING_A


def test_failed_project_creation_leaves_no_outline(engine):
    name = f"Rolled back {uuid.uuid4()}"
    with Session(engine) as s:
        project_id = create_project(s, DEFAULT_COMPANY_ID, name).id
        s.rollback()
    with Session(engine) as s:
        assert s.get(Project, project_id) is None
        assert s.get(Outline, project_id) is None


def test_project_and_outline_are_stored_together(engine):
    """A project whose outline cannot be stored is not stored either."""
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Broken")
        project_id = project.id
        with pytest.raises(IntegrityError):
            s.execute(
                text("UPDATE outlines SET revision = -1 WHERE project_id = :id"), {"id": project_id}
            )
        s.rollback()
    with Session(engine) as s:
        assert s.get(Project, project_id) is None


def test_revision_cannot_be_negative(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    with pytest.raises(IntegrityError, match="outlines_revision_check"):
        session.execute(
            text("UPDATE outlines SET revision = -1 WHERE project_id = :id"), {"id": project.id}
        )


def test_outline_needs_a_project(session):
    with pytest.raises(IntegrityError, match="outlines_project_id_fkey"):
        session.add(Outline(project_id=uuid.uuid4(), data={}, result={}))
        session.flush()


def test_deleting_a_project_deletes_its_outline(session):
    project_id = create_project(session, DEFAULT_COMPANY_ID, "Lot 7").id
    session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
    session.expire_all()
    assert session.execute(select(Outline).where(Outline.project_id == project_id)).first() is None


def test_migration_gives_existing_projects_an_empty_outline(engine, migrated_url):
    cfg = alembic_config(migrated_url)
    command.downgrade(cfg, "0002")
    try:
        with engine.begin() as conn:
            project_id = conn.execute(
                text("INSERT INTO projects (company_id, name) VALUES (:c, 'Old') RETURNING id"),
                {"c": DEFAULT_COMPANY_ID},
            ).scalar_one()
        command.upgrade(cfg, "head")
        with Session(engine) as s:
            outline = s.get(Outline, project_id)
            assert outline is not None
            assert (outline.revision, outline.data, outline.result) == (0, {}, {})
    finally:
        command.upgrade(cfg, "head")
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM projects WHERE name = 'Old'"))
