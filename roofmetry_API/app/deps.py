"""Request dependencies."""

import uuid
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.accounts import COOKIE, SignedIn, who_is
from app.errors import ApiError
from app.storage import LocalStorage


def get_db(request: Request) -> Iterator[Session]:
    """One database session per request, closed when the request is done."""
    with request.app.state.session_factory() as session:
        yield session


Db = Annotated[Session, Depends(get_db)]


def get_storage(request: Request) -> LocalStorage:
    return request.app.state.storage


def current_user(request: Request) -> SignedIn:
    """The signed-in person. Everything except health, sign-up and login needs one."""
    token = request.cookies.get(COOKIE)
    if not token:
        raise ApiError(401, "not_signed_in", "Sign in first.")
    # Its own short session: an address search may then wait for a map service without
    # keeping a database connection.
    with request.app.state.session_factory() as session:
        user = who_is(session, token)
    if user is None:
        raise ApiError(401, "not_signed_in", "Your sign-in has ended. Sign in again.")
    return user


CurrentUser = Annotated[SignedIn, Depends(current_user)]


def current_company_id(user: CurrentUser) -> uuid.UUID:
    """The company of the person asking."""
    return user.company_id
