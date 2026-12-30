"""Request dependencies."""

import uuid
from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.accounts import COOKIE, TEAM, SignedIn, who_is
from app.errors import ApiError
from app.scanner import Scan
from app.storage import LocalStorage


def get_db(request: Request) -> Iterator[Session]:
    """One database session per request, closed when the request is done."""
    with request.app.state.session_factory() as session:
        yield session


Db = Annotated[Session, Depends(get_db)]


def get_storage(request: Request) -> LocalStorage:
    return request.app.state.storage


def get_scan(request: Request) -> Scan:
    return request.app.state.scan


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


def require(*roles: str) -> Callable[[SignedIn], SignedIn]:
    """The one rule about who may use a route. Every route has it, or is open to everybody
    or to every signed-in person on purpose: tests/test_api15.py lists them all."""

    def allowed(user: CurrentUser) -> SignedIn:
        if user.role not in roles:
            raise ApiError(
                403, "not_allowed", "Your role in this company does not allow this. Ask its owner."
            )
        return user

    return allowed


# "Who may do what" in docs/prompts/05-backend-more.md.
MANAGERS = ("owner", "manager")
OWNER = ("owner",)
Team = Annotated[SignedIn, Depends(require(*TEAM))]
Manager = Annotated[SignedIn, Depends(require(*MANAGERS))]
Owner = Annotated[SignedIn, Depends(require(*OWNER))]


def current_company_id(user: CurrentUser) -> uuid.UUID:
    """The company of the person asking."""
    return user.company_id
