"""Problems that somebody has to look at (DB-13)."""

import uuid
from typing import Any

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Alert


def raise_alert(session: Session, source: str, detail: dict[str, Any]) -> uuid.UUID:
    """Open an alert, or bring the open one of this source up to date. One statement, so
    two workers that see the same problem never open two."""
    new = insert(Alert).values(source=source, detail=detail)
    return session.execute(
        new.on_conflict_do_update(
            index_elements=["source"],
            index_where=text("closed_at IS NULL"),
            set_={"detail": new.excluded.detail, "last_seen": func.now()},
        ).returning(Alert.id)
    ).scalar_one()
