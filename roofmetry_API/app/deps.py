"""Request dependencies."""

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session


def get_db(request: Request) -> Iterator[Session]:
    """One database session per request, closed when the request is done."""
    with request.app.state.session_factory() as session:
        yield session
