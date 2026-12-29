"""Request dependencies."""

import uuid
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import DEFAULT_COMPANY_ID
from app.storage import LocalStorage


def get_db(request: Request) -> Iterator[Session]:
    """One database session per request, closed when the request is done."""
    with request.app.state.session_factory() as session:
        yield session


def get_storage(request: Request) -> LocalStorage:
    return request.app.state.storage


def current_company_id() -> uuid.UUID:
    """The company of the person asking. Until API-9 adds sign-in, the default company."""
    return DEFAULT_COMPANY_ID
