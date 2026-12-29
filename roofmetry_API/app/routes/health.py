"""GET /api/health: is the app and its database up."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import explain_connection_error
from app.deps import get_db
from app.errors import DATABASE_DOWN_MESSAGE, ApiError

log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/health", summary="Is the app and its database up")
def health(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except DBAPIError as error:
        url = db.get_bind().url.render_as_string(hide_password=True)
        log.error("health: %s", explain_connection_error(url, error))
        raise ApiError(503, "database_down", DATABASE_DOWN_MESSAGE) from None
    return {"status": "ok", "database": "up"}
