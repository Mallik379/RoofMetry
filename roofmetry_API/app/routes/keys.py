"""API keys and how much they are used, for owners."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import log as log_action
from app.deps import Db, Owner
from app.errors import ApiError
from app.models import ApiKey, ApiUsage, Company, Membership, User
from app.routes.company import one_line
from app.tokens import new_api_key

router = APIRouter(prefix="/api", tags=["API keys"])

MAX_KEYS = 20


class NewKey(BaseModel):
    name: str = Field(max_length=80)
    scopes: list[Literal["projects:read", "projects:write", "address:read"]] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = one_line(value)
        if not value:
            raise ValueError("must not be empty")
        return value


class KeyOut(BaseModel):
    id: uuid.UUID
    name: str
    starts_with: str
    scopes: list[str]
    made_by: str | None
    created_at: datetime
    last_used_at: datetime | None
    # False: stopped, or the person who made it is no longer in the team.
    works: bool


class KeyMade(KeyOut):
    key: str  # shown this once


class DayOut(BaseModel):
    day: date
    calls: int


def _rows(db: Session, company_id: uuid.UUID):
    return db.execute(
        select(ApiKey, User.email, Membership.user_id.is_not(None) & ~User.disabled)
        .outerjoin(User, User.id == ApiKey.created_by)
        .outerjoin(
            Membership,
            (Membership.user_id == User.id)
            & (Membership.company_id == ApiKey.company_id)
            & Membership.role.in_(("owner", "manager", "staff")),
        )
        .where(ApiKey.company_id == company_id)
        .order_by(ApiKey.created_at.desc())
    ).all()


def _out(row: ApiKey, email: str | None, there: bool | None) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "starts_with": row.prefix,
        "scopes": row.scopes,
        "made_by": email,
        "created_at": row.created_at,
        "last_used_at": row.last_used_at,
        "works": row.revoked_at is None and bool(there),
    }


@router.get("/keys", summary="The API keys of the company")
def list_keys(db: Db, user: Owner) -> list[KeyOut]:
    return [KeyOut(**_out(*row)) for row in _rows(db, user.company_id)]


@router.post("/keys", status_code=201, summary="Make a key. It is shown only in this answer")
def make_key(body: NewKey, db: Db, user: Owner) -> KeyMade:
    db.execute(select(Company.id).where(Company.id == user.company_id).with_for_update())
    working = db.execute(
        select(func.count())
        .select_from(ApiKey)
        .where(ApiKey.company_id == user.company_id, ApiKey.revoked_at.is_(None))
    ).scalar_one()
    if working >= MAX_KEYS:
        raise ApiError(409, "too_many_keys", f"There can be {MAX_KEYS} keys. Stop an old one.")
    key, prefix, secret_hash = new_api_key()
    row = ApiKey(
        company_id=user.company_id,
        name=body.name,
        prefix=prefix,
        secret_hash=secret_hash,
        scopes=sorted(set(body.scopes)),
        created_by=user.id,
    )
    db.add(row)
    log_action(db, user, "key_made", body.name, rights=", ".join(sorted(set(body.scopes))))
    db.commit()
    db.refresh(row)
    return KeyMade(**_out(row, user.email, True), key=key)


@router.delete("/keys/{key_id}", status_code=204, summary="Stop a key at once")
def stop_key(key_id: uuid.UUID, db: Db, user: Owner) -> None:
    row = db.execute(
        select(ApiKey)
        .where(ApiKey.id == key_id, ApiKey.company_id == user.company_id)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ApiError(404, "key_not_found", "This key does not exist.")
    if row.revoked_at is None:
        row.revoked_at = func.now()
        log_action(db, user, "key_stopped", row.name)
    db.commit()


@router.get("/usage", summary="Calls with API keys, by day")
def usage(db: Db, user: Owner, days: Annotated[int, Query(ge=1, le=366)] = 30) -> list[DayOut]:
    rows = db.execute(
        select(ApiUsage)
        .where(ApiUsage.company_id == user.company_id, ApiUsage.day > func.current_date() - days)
        .order_by(ApiUsage.day)
    ).scalars()
    return [DayOut(day=r.day, calls=r.calls) for r in rows]
