"""DB-2: projects and images."""

import uuid

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models import DEFAULT_COMPANY_ID, Company, Image, Project


def make_project(session, **values) -> Project:
    project = Project(**{"company_id": DEFAULT_COMPANY_ID, "name": "Smith house", **values})
    session.add(project)
    session.flush()
    session.refresh(project)
    return project


def make_image(session, project: Project, **values) -> Image:
    image_id = uuid.uuid4()
    data = {
        "id": image_id,
        "project_id": project.id,
        "source_kind": "photo",
        "file_name": "roof.jpg",
        "storage_key": f"{project.id}/{image_id}",
        "sha256": "0" * 64,
        "width_px": 1200,
        "height_px": 800,
    }
    data.update(values)
    image = Image(**data)
    session.add(image)
    session.flush()
    session.refresh(image)
    return image


def test_project_defaults(session):
    project = make_project(session)
    assert project.address == ""
    assert project.display_units == "ft"
    assert project.status == "draft"
    assert project.created_at is not None and project.updated_at is not None


def test_image_defaults(session):
    image = make_image(session, make_project(session))
    assert image.page == 1
    assert image.page_count == 1
    assert image.quality == {}


def test_deleting_a_project_deletes_its_image(session):
    project = make_project(session)
    image_id = make_image(session, project).id
    # Delete with plain SQL, so the database itself (ON DELETE CASCADE) does the work.
    session.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project.id})
    session.expire_all()
    assert session.execute(select(Image).where(Image.id == image_id)).first() is None


def test_deleting_a_company_deletes_its_projects(session):
    company = Company(name="Other company")
    session.add(company)
    session.flush()
    project = Project(company_id=company.id, name="Other roof")
    session.add(project)
    session.flush()
    project_id = project.id
    session.execute(text("DELETE FROM companies WHERE id = :id"), {"id": company.id})
    session.expire_all()
    assert session.execute(select(Project).where(Project.id == project_id)).first() is None


@pytest.mark.parametrize("value", ["feet", "FT", "", "yd"])
def test_wrong_display_units_is_refused(session, value):
    with pytest.raises(IntegrityError, match="projects_display_units_check"):
        make_project(session, display_units=value)


@pytest.mark.parametrize("value", ["done", "Draft", ""])
def test_wrong_status_is_refused(session, value):
    with pytest.raises(IntegrityError, match="projects_status_check"):
        make_project(session, status=value)


@pytest.mark.parametrize("value", ["pdf", "Photo", ""])
def test_wrong_source_kind_is_refused(session, value):
    project = make_project(session)
    with pytest.raises(IntegrityError, match="images_source_kind_check"):
        make_image(session, project, source_kind=value)


@pytest.mark.parametrize("value", ["drawing", "photo"])
def test_right_source_kind_is_accepted(session, value):
    assert make_image(session, make_project(session), source_kind=value).source_kind == value


@pytest.mark.parametrize("value", ["ft", "m"])
def test_right_display_units_is_accepted(session, value):
    assert make_project(session, display_units=value).display_units == value


@pytest.mark.parametrize("name", ["", "x" * 201])
def test_project_name_length_is_checked(session, name):
    with pytest.raises(IntegrityError, match="projects_name_check"):
        make_project(session, name=name)


def test_project_needs_an_existing_company(session):
    with pytest.raises(IntegrityError, match="projects_company_id_fkey"):
        session.add(Project(company_id=uuid.uuid4(), name="Lost roof"))
        session.flush()


def test_one_selected_image_per_project(session):
    """DB-2 allowed one image per project. From DB-6 on, a project may have several
    photos, but still only one selected image is measured."""
    project = make_project(session)
    make_image(session, project)
    with pytest.raises(IntegrityError, match="images_one_selected"):
        make_image(session, project)


def test_storage_key_is_unique(session):
    first = make_image(session, make_project(session))
    with pytest.raises(IntegrityError, match="images_storage_key_key"):
        make_image(session, make_project(session), storage_key=first.storage_key)


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"page": 0}, "images_page_check"),
        ({"page": 3, "page_count": 2}, "images_page_count_check"),
        ({"width_px": 0}, "images_width_px_check"),
        ({"height_px": -5}, "images_height_px_check"),
    ],
)
def test_image_numbers_are_checked(session, values, constraint):
    with pytest.raises(IntegrityError, match=constraint):
        make_image(session, make_project(session), **values)


def test_projects_company_index(engine):
    indexes = {i["name"]: i for i in inspect(engine).get_indexes("projects")}
    assert "projects_company" in indexes
    with engine.connect() as conn:
        definition = conn.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'projects_company'")
        ).scalar_one()
    assert "(company_id, updated_at DESC)" in definition
