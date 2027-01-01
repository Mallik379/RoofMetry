"""The platform page: how the whole app is doing, for the people who run it. It shows counts
and the state of our own work, never a project, an address or a customer."""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.accounts import SignedIn
from app.audit import log_automatic
from app.deps import CurrentUser, Db
from app.errors import ApiError
from app.health_checks import checks_alive
from app.models import (
    Alert,
    CheckRun,
    Company,
    CustomerRequest,
    Email,
    Location,
    Measurement,
    Schedule,
    User,
    WebhookDelivery,
)
from app.sources import ROUGH_PHOTOS, photo_sources
from app.sources.census import CensusGeocoder
from app.sources.lidar import KyFromAbove, Usgs3dep
from app.sources.overture import Overture


def platform_staff(db: Db, user: CurrentUser) -> SignedIn:
    row = db.get(User, user.id)
    if row is None or row.platform_role is None:
        raise ApiError(403, "not_allowed", "Only the people who run the platform see this.")
    if not row.totp_on or not user.second_factor:
        raise ApiError(
            403, "two_step_needed", "Switch on two-step sign-in, then sign in with your code."
        )
    return user


Staff = Annotated[SignedIn, Depends(platform_staff)]
router = APIRouter(
    prefix="/api/platform", tags=["platform"], dependencies=[Depends(platform_staff)]
)

MONTH = timedelta(days=30)
# For alerts that no check opened.
PAYMENT_TODO = (
    "Look at this payment on the page of the provider. Pay it back there, or give the credits "
    "with: python -m app.operator grant"
)


# --- numbers -----------------------------------------------------------------------------------


class Count(BaseModel):
    all: int
    last_30_days: int


class Overview(BaseModel):
    companies: Count
    measurements: Count
    requests: Count
    preparing: int  # address projects at work or waiting
    waiting_minutes: int  # the one that waits longest
    failed_24_hours: int
    emails_waiting: int
    webhooks_waiting: int
    open_alerts: int
    # False: no check ran for 30 minutes. Then the worker is not running.
    worker_running: bool


def _count(db: Session, model: type, *rules) -> Count:
    recent = func.count().filter(model.created_at > func.now() - MONTH)
    total, new = db.execute(select(func.count(), recent).select_from(model).where(*rules)).one()
    return Count(all=total, last_30_days=new)


@router.get("", summary="The numbers on top")
def overview(db: Db) -> Overview:
    preparing, since = db.execute(
        select(
            func.count(),
            func.extract("epoch", func.now() - func.min(Location.prep_changed_at)) / 60,
        ).where(Location.prep_status.in_(("queued", "running")))
    ).one()
    failed = select(func.count()).where(
        Location.prep_status == "failed",
        Location.prep_changed_at > func.now() - timedelta(days=1),
    )

    def waiting(model) -> int:
        return db.execute(select(func.count()).where(model.status == "queued")).scalar_one()

    return Overview(
        companies=_count(db, Company, Company.closed_at.is_(None)),
        measurements=_count(db, Measurement),
        requests=_count(db, CustomerRequest),
        preparing=preparing,
        waiting_minutes=int(since or 0),
        failed_24_hours=db.execute(failed).scalar_one(),
        emails_waiting=waiting(Email),
        webhooks_waiting=waiting(WebhookDelivery),
        open_alerts=db.execute(select(func.count()).where(Alert.closed_at.is_(None))).scalar_one(),
        worker_running=checks_alive(db),
    )


# --- checks and sources ----------------------------------------------------------------------------


class Run(BaseModel):
    at: datetime
    state: Literal["ok", "problem", "failed"]  # failed: the check itself did not work
    says: str
    facts: dict[str, Any]
    ms: int


class CheckOut(BaseModel):
    name: str
    every_minutes: int
    next_run: datetime
    failures: int  # in a row
    last: Run | None


class SourceOut(BaseModel):
    name: str
    offers: Literal["photos", "heights", "addresses"]
    area: str
    licence: str
    state: Literal["ok", "problem", "failed", "not_checked"]
    says: str
    checked_at: datetime | None


def _run(row: CheckRun) -> Run:
    return Run(
        at=row.created_at,
        state=row.status,
        says=row.output.get("says", ""),
        facts=row.output.get("facts", {}),
        ms=row.ms,
    )


def _last_runs(db: Session) -> dict[str, CheckRun]:
    rows = db.execute(
        select(CheckRun)
        .ext(distinct_on(CheckRun.name))
        .order_by(CheckRun.name, CheckRun.created_at.desc())
    ).scalars()
    return {row.name: row for row in rows}


@router.get("/checks", summary="Every check with its last result")
def checks(db: Db) -> list[CheckOut]:
    last = _last_runs(db)
    return [
        CheckOut(
            name=s.name,
            every_minutes=int(s.every.total_seconds() // 60),
            next_run=s.next_run,
            failures=s.failures,
            last=_run(last[s.name]) if s.name in last else None,
        )
        for s in db.execute(select(Schedule).order_by(Schedule.name)).scalars()
    ]


@router.get("/checks/{check_name}", summary="The last 50 results of one check")
def runs(check_name: str, db: Db) -> list[Run]:
    _schedule(db, check_name)
    rows = db.execute(
        select(CheckRun)
        .where(CheckRun.name == check_name)
        .order_by(CheckRun.created_at.desc())
        .limit(50)
    ).scalars()
    return [_run(row) for row in rows]


def _schedule(db: Session, name: str) -> Schedule:
    row = db.get(Schedule, name)
    if row is None:
        raise ApiError(404, "check_not_found", "There is no such check.")
    return row


@router.post("/checks/{check_name}/run", status_code=202, summary="Run it now")
def run_now(check_name: str, db: Db) -> dict[str, bool]:
    """The worker does it within a few seconds."""
    _schedule(db, check_name).next_run = func.now()
    db.commit()
    return {"asked": True}


@router.get("/sources", summary="The state of each photo, height and address source")
def sources(db: Db) -> list[SourceOut]:
    last = _last_runs(db)
    listed = [("photos", "photos", s) for s in (*photo_sources(), ROUGH_PHOTOS)]
    listed += [("heights", "heights", s) for s in (KyFromAbove, Usgs3dep)]
    listed += [("addresses", "address", s) for s in (CensusGeocoder, Overture)]
    answer = []
    for offers, prefix, source in listed:
        if isinstance(source, type) and prefix == "heights":
            source = source()
        run = last.get(f"{prefix}:{source.name}")
        answer.append(
            SourceOut(
                name=source.name,
                offers=offers,
                area=source.area,
                licence=getattr(source, "licence", ""),
                state=run.status if run else "not_checked",
                says=run.output.get("says", "") if run else "",
                checked_at=run.created_at if run else None,
            )
        )
    return answer


# --- alerts -------------------------------------------------------------------------------------------


class AlertOut(BaseModel):
    id: uuid.UUID
    source: str
    what: str
    todo: str
    facts: dict[str, Any]
    since: datetime
    last_seen: datetime
    works_again: bool  # its check was fine since then
    closed_at: datetime | None
    decision: str | None
    note: str | None


class Decision(BaseModel):
    decision: Literal["noted", "approved", "rejected"]
    note: str

    @field_validator("note")
    @classmethod
    def _some_words(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= 1000:
            raise ValueError("needs 1 to 1000 characters")
        return value


def _alert(row: Alert, last: dict[str, CheckRun]) -> AlertOut:
    run = last.get(row.source)
    detail = dict(row.detail)
    what, todo = detail.pop("problem", ""), detail.pop("todo", PAYMENT_TODO)
    detail.pop("key", None)
    return AlertOut(
        id=row.id,
        source=row.source,
        what=what,
        todo=todo,
        facts=detail.pop("facts", detail),
        since=row.opened_at,
        last_seen=row.last_seen,
        works_again=run is not None and run.status == "ok" and run.created_at > row.last_seen,
        closed_at=row.closed_at,
        decision=row.decision,
        note=row.note,
    )


@router.get("/alerts", summary="Open alerts, or the last closed ones")
def alerts(db: Db, closed: bool = False) -> list[AlertOut]:
    question = (
        select(Alert)
        .where(Alert.closed_at.is_not(None))
        .order_by(Alert.closed_at.desc())
        .limit(100)
        if closed
        else select(Alert).where(Alert.closed_at.is_(None)).order_by(Alert.opened_at)
    )
    last = _last_runs(db)
    return [_alert(row, last) for row in db.execute(question).scalars()]


@router.post("/alerts/{alert_id}/close", summary="Close it, with a note")
def close(alert_id: uuid.UUID, body: Decision, db: Db, user: Staff) -> AlertOut:
    row = db.get(Alert, alert_id, with_for_update=True)
    if row is None:
        raise ApiError(404, "alert_not_found", "This alert does not exist.")
    if row.closed_at is not None:
        raise ApiError(409, "closed_already", "Somebody has closed this alert already.")
    row.closed_at, row.decision = func.now(), body.decision
    row.decided_by, row.note = user.id, body.note
    log_automatic(db, None, user.email, "alert_closed", row.source, decision=body.decision)
    db.commit()
    db.refresh(row)
    return _alert(row, _last_runs(db))
