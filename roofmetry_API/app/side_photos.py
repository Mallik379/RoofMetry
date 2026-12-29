"""The photos of the four sides of a building (DB-8)."""

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Project, SidePhoto


def save_side_photo(
    session: Session,
    project_id: uuid.UUID,
    side: str,
    storage_key: str,
    taken_on: date | None = None,
) -> str | None:
    """Store the photo of one side. A photo that was there before is replaced; the storage
    key of its file is returned, so the caller can delete the file after the commit."""
    # The project is locked: of two photos sent at once, each knows which one it replaced.
    session.execute(select(Project.id).where(Project.id == project_id).with_for_update())
    before = session.execute(
        select(SidePhoto.storage_key).where(
            SidePhoto.project_id == project_id, SidePhoto.side == side
        )
    ).scalar_one_or_none()
    new = insert(SidePhoto).values(
        project_id=project_id, side=side, storage_key=storage_key, taken_on=taken_on
    )
    session.execute(
        new.on_conflict_do_update(
            index_elements=["project_id", "side"],
            set_={
                "storage_key": new.excluded.storage_key,
                "taken_on": new.excluded.taken_on,
                "created_at": func.now(),
            },
        ).execution_options(populate_existing=True)
    )
    return before if before != storage_key else None
