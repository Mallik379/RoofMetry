"""Creating projects and saving their outline."""

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from app.errors import ApiError
from app.models import Outline, Project

# An outline nobody has drawn yet: empty objects, as in the shared contract.
EMPTY_OUTLINE: dict[str, Any] = {}
EMPTY_RESULT: dict[str, Any] = {}


def create_project(session: Session, company_id: uuid.UUID, name: str, **values: Any) -> Project:
    """Add a project and its empty outline in the same transaction.

    Nothing is committed here: the caller commits once, so either both rows are
    stored or neither is.
    """
    project = Project(company_id=company_id, name=name, **values)
    session.add(project)
    session.flush()  # gives the project its id
    session.add(Outline(project_id=project.id, data=EMPTY_OUTLINE, result=EMPTY_RESULT))
    session.flush()
    return project


def save_outline(
    session: Session,
    project_id: uuid.UUID,
    revision: int,
    data: dict[str, Any],
    result: dict[str, Any],
) -> int | None:
    """Save the outline if `revision` is still the current one.

    Returns the new revision. Returns None and changes nothing when the revision
    is old (someone else saved in between) or the project has no outline.
    This is one UPDATE statement, so two saves from the same revision can never
    both succeed, even at the same moment.
    """
    statement = (
        update(Outline)
        .where(Outline.project_id == project_id, Outline.revision == revision)
        .values(revision=Outline.revision + 1, data=data, result=result, updated_at=func.now())
        .returning(Outline.revision)
        .execution_options(synchronize_session=False)
    )
    new_revision = session.execute(statement).scalar_one_or_none()
    if new_revision is not None:
        session.expire_all()  # loaded Outline objects must not show old values
    return new_revision


def get_project(
    session: Session, company_id: uuid.UUID, project_id: uuid.UUID, *, for_update: bool = False
) -> Project:
    """The one way to look up a project. A project of another company answers 404,
    exactly like one that does not exist, so ids of other companies reveal nothing."""
    statement = select(Project).where(Project.id == project_id, Project.company_id == company_id)
    if for_update:
        statement = statement.with_for_update()
    project = session.execute(statement).scalar_one_or_none()
    if project is None:
        raise ApiError(404, "project_not_found", "This project does not exist.")
    return project
