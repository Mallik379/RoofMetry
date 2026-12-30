"""Your data (API-36): export everything, erase a project, how long to keep, closing the
company. For owners. What cannot be undone asks for the password again."""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import letters
from app.audit import log as log_action
from app.deps import Db, Owner
from app.erasing import delete_files, erase_project, export_key
from app.errors import ApiError
from app.keeping import CLOSING_DAYS, closing_date, would_go
from app.models import (
    Company,
    CustomerRequest,
    Export,
    FileDeletion,
    Membership,
    Project,
    Subscription,
    User,
)
from app.projects import get_project
from app.routes.account import WithPassword, me_again
from app.routes.auth import too_many
from app.routes.projects import Storage
from app.settings import get_settings

router = APIRouter(prefix="/api", tags=["your data"])

Days = Annotated[int, Field(strict=True, ge=30, le=3650)]


class ExportOut(BaseModel):
    id: uuid.UUID
    state: Literal["queued", "running", "ready", "failed"]
    size_bytes: int | None
    created_at: datetime
    expires_at: datetime | None


class YourData(BaseModel):
    projects: int
    requests: int
    keep_days: int | None  # null: without a limit
    erased_on: datetime | None  # set: the company is closed, and this is its last day
    exports: list[ExportOut]


class Keep(WithPassword):
    days: Days | None


class WouldGo(BaseModel):
    projects: int
    requests: int


def _company(db: Session, company_id: uuid.UUID, lock: bool = False) -> Company:
    return db.get(Company, company_id, with_for_update=lock, populate_existing=True)


def _out(db: Session, company_id: uuid.UUID) -> YourData:
    company = _company(db, company_id)
    exports = db.execute(
        select(Export)
        .where(
            Export.company_id == company_id,
            Export.expires_at.is_(None) | (Export.expires_at > func.now()),
        )
        .order_by(Export.created_at.desc())
        .limit(20)
    ).scalars()

    def count(model, *rules) -> int:
        question = select(func.count()).where(model.company_id == company_id, *rules)
        return db.execute(question).scalar_one()

    return YourData(
        projects=count(Project),
        requests=count(CustomerRequest, CustomerRequest.erased_at.is_(None)),
        keep_days=company.retention_days,
        erased_on=company.closing_at,
        exports=[
            ExportOut(
                id=e.id,
                state=e.status,
                size_bytes=e.size_bytes,
                created_at=e.created_at,
                expires_at=e.expires_at,
            )
            for e in exports
        ],
    )


@router.get("/data", summary="What is stored, for how long, and the exports")
def your_data(db: Db, user: Owner) -> YourData:
    return _out(db, user.company_id)


# --- export ---------------------------------------------------------------------------------------


@router.post("/data/exports", status_code=202, summary="Make a ZIP with everything")
def ask_export(request: Request, db: Db, user: Owner) -> YourData:
    """The worker makes it. An email with the link comes when it is ready."""
    _company(db, user.company_id, lock=True)
    running = select(Export.id).where(
        Export.company_id == user.company_id, Export.status.in_(("queued", "running"))
    )
    if db.execute(running).first() is not None:
        raise ApiError(409, "export_running", "A ZIP is being made already.")
    wait = request.app.state.guard.exports.take(str(user.company_id))
    if wait:
        raise too_many(wait)
    # The one before is out of date.
    for old in list(
        db.execute(select(Export).where(Export.company_id == user.company_id)).scalars()
    ):
        db.merge(FileDeletion(storage_key=export_key(old.company_id, old.id)))
        db.delete(old)
    db.add(Export(company_id=user.company_id, requested_by=user.id))
    log_action(db, user, "data_exported")
    db.commit()
    return _out(db, user.company_id)


@router.get(
    "/data/exports/{export_id}/file",
    summary="Download the ZIP",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/zip": {}}}},
)
def download(export_id: uuid.UUID, db: Db, storage: Storage, user: Owner) -> StreamingResponse:
    row = db.execute(
        select(Export).where(
            Export.id == export_id,
            Export.company_id == user.company_id,
            Export.status == "ready",
            Export.expires_at > func.now(),
        )
    ).scalar_one_or_none()
    try:
        pieces = storage.read(export_key(row.company_id, row.id)) if row else None
    except FileNotFoundError:
        pieces = None
    if pieces is None:
        raise ApiError(404, "export_not_found", "This ZIP does not exist any more. Make a new one.")
    log_action(db, user, "data_downloaded")
    db.commit()
    headers = {
        "Content-Disposition": f'attachment; filename="data {row.created_at:%Y-%m-%d}.zip"',
        "Content-Length": str(row.size_bytes),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    return StreamingResponse(pieces, media_type="application/zip", headers=headers)


# --- one project -------------------------------------------------------------------------------------


@router.post(
    "/projects/{project_id}/erase",
    status_code=204,
    summary="Erase a project with its files, reports and customer details",
)
def erase(
    project_id: uuid.UUID,
    body: WithPassword,
    request: Request,
    db: Db,
    storage: Storage,
    user: Owner,
) -> None:
    """Also what other tables say about it, and older exports. Payments stay for the books."""
    get_project(db, user.company_id, project_id)
    me_again(db, request, user, body.password)
    folders = erase_project(db, project_id, user.email)
    db.commit()
    delete_files(db, storage, folders)


# --- how long ------------------------------------------------------------------------------------------


@router.get("/data/keep", summary="What a time would erase now")
def preview(db: Db, user: Owner, days: Annotated[int, Query(ge=30, le=3650)]) -> WouldGo:
    projects, requests = would_go(db, user.company_id, days)
    return WouldGo(projects=projects, requests=requests)


@router.put("/data/keep", summary="Keep projects this long after they were last used")
def keep(body: Keep, request: Request, db: Db, user: Owner) -> YourData:
    me_again(db, request, user, body.password)
    _company(db, user.company_id, lock=True).retention_days = body.days
    log_action(db, user, "retention_changed", str(body.days or "no limit"))
    db.commit()
    return _out(db, user.company_id)


# --- closing ---------------------------------------------------------------------------------------------


def _owners(db: Session, company_id: uuid.UUID) -> list[str]:
    return list(
        db.execute(
            select(User.email)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.company_id == company_id, Membership.role == "owner")
            .order_by(User.email)
        ).scalars()
    )


@router.post("/data/close", summary="Close the company. Everything is erased after 30 days")
def close(body: WithPassword, request: Request, db: Db, user: Owner) -> YourData:
    """Its request pages close at once. Until the day comes, everything else goes on."""
    me_again(db, request, user, body.password)
    company = _company(db, user.company_id, lock=True)
    if company.closing_at is not None:
        raise ApiError(409, "closing_already", "The company is closed already.")
    paying = select(Subscription.id).where(
        Subscription.company_id == company.id,
        Subscription.status.in_(("active", "past_due")),
        ~Subscription.ends_at_period_end,
    )
    if db.execute(paying).first() is not None:
        raise ApiError(409, "plan_running", "End your plan first, so nothing more is charged.")
    company.closing_at = func.now() + timedelta(days=CLOSING_DAYS)
    db.flush()
    db.refresh(company)
    link = f"{get_settings().APP_URL.rstrip('/')}/settings/data"
    for to in _owners(db, company.id):
        day = closing_date(company.closing_at)
        letters.company_closing(db, to, company, user.email, day, link)
    log_action(db, user, "company_closing")
    db.commit()
    return _out(db, user.company_id)


@router.post("/data/keep-company", summary="Changed my mind: keep the company")
def keep_company(db: Db, user: Owner) -> YourData:
    company = _company(db, user.company_id, lock=True)
    if company.closing_at is None:
        raise ApiError(409, "not_closing", "The company is not closed.")
    company.closing_at = None
    for to in _owners(db, company.id):
        letters.company_kept(db, to, company, user.email)
    log_action(db, user, "company_kept")
    db.commit()
    return _out(db, user.company_id)
