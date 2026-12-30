"""Keys for other software (API-29): who is calling, with what rights, how often."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.accounts import TEAM, SignedIn
from app.errors import ApiError
from app.models import ApiKey, ApiUsage, Membership, User
from app.tokens import hash_token

SCOPES = ("projects:read", "projects:write", "address:read")

bearer = HTTPBearer(
    auto_error=False, description="A key that starts with `rk_`, made by an owner of the company."
)


@dataclass(frozen=True)
class Caller:
    key_id: uuid.UUID
    scopes: frozenset[str]
    user: SignedIn  # the person who made the key, with their role of today


def caller_of(db: Session, key: str) -> Caller | None:
    """None when the key was stopped, or its maker left, was switched off, or is no longer
    in the team: a key never has more rights than the person who made it."""
    found = db.execute(
        select(ApiKey, Membership.role)
        .join(User, User.id == ApiKey.created_by)
        .join(
            Membership,
            (Membership.user_id == User.id) & (Membership.company_id == ApiKey.company_id),
        )
        .where(
            ApiKey.secret_hash == hash_token(key),
            ApiKey.revoked_at.is_(None),
            ~User.disabled,
            Membership.role.in_(TEAM),
        )
    ).one_or_none()
    if found is None:
        return None
    row, role = found
    who = SignedIn(row.created_by, row.company_id, f"API key {row.name}", role)
    return Caller(row.id, frozenset(row.scopes), who)


def count_call(db: Session, caller: Caller) -> None:
    """The caller commits."""
    usage = insert(ApiUsage).values(
        company_id=caller.user.company_id, day=func.current_date(), calls=1
    )
    db.execute(
        usage.on_conflict_do_update(
            index_elements=["company_id", "day"], set_={"calls": ApiUsage.calls + 1}
        )
    )
    db.execute(
        update(ApiKey)
        .where(
            ApiKey.id == caller.key_id,
            ApiKey.last_used_at.is_(None)
            | (ApiKey.last_used_at < func.now() - text("interval '1 minute'")),
        )
        .values(last_used_at=func.now())
        .execution_options(synchronize_session=False)
    )


def too_fast(wait: int) -> ApiError:
    return ApiError(
        429,
        "too_many_requests",
        f"Too many calls with this key. Wait {wait} seconds, then go on.",
        {"retry_after_s": wait},
    )


def identify(request: Request, key: str | None) -> Caller:
    """Checked and counted once for each request."""
    known = getattr(request.state, "api_caller", None)
    if known is not None:
        return known
    if not key or not key.startswith("rk_") or len(key) > 200:
        raise ApiError(
            401, "key_missing", "Send your API key in the header `Authorization: Bearer rk_…`."
        )
    with request.app.state.session_factory() as db:
        caller = caller_of(db, key)
        if caller is None:
            raise ApiError(401, "key_not_valid", "This API key is not valid, or was stopped.")
        wait = request.app.state.guard.key_calls.take(str(caller.key_id))
        if wait:
            raise too_fast(wait)
        count_call(db, caller)
        db.commit()
    request.state.api_caller = caller
    return caller


def current_key(
    request: Request, sent: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)]
) -> Caller:
    return identify(request, sent.credentials if sent else None)


def key_user(caller: Annotated[Caller, Depends(current_key)]) -> SignedIn:
    """Takes the place of `current_user` under /api/v1: there a cookie opens nothing."""
    return caller.user


def scope(name: str) -> Callable[[Caller], None]:
    def allowed(request: Request, caller: Annotated[Caller, Depends(current_key)]) -> None:
        if name not in caller.scopes:
            raise ApiError(403, "scope_missing", f"This API key does not have the right {name}.")
        if name == "address:read":
            wait = request.app.state.guard.key_looks.take(str(caller.key_id))
            if wait:
                raise too_fast(wait)

    return allowed
