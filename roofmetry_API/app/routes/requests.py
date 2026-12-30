"""Customer requests, for the team: list, start measuring, erase."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.audit import log as log_action
from app.customer_requests import STATE, STATES, follow_token, follow_url, with_state
from app.deps import CurrentUser, Db
from app.errors import ApiError
from app.models import Company, CustomerRequest, Email, Location, Project, Website
from app.projects import create_project
from app.routes.address import Finder, not_stored
from app.routes.projects import (
    CompanyId,
    ProjectDetail,
    Storage,
    project_detail,
    project_from_file,
)
from app.uploads import detect_kind

router = APIRouter(prefix="/api/requests", tags=["customer requests"])

State = Literal["new", "waiting_for_payment", "in_work", "done"]


class RequestOut(BaseModel):
    id: uuid.UUID
    state: State
    created_at: datetime
    products: list[str]
    address: str
    lon: float | None
    lat: float | None
    note: str
    file_name: str | None
    contact_name: str
    contact_email: str
    contact_phone: str
    currency: str | None
    amount_minor: int | None
    paid_at: datetime | None
    project_id: uuid.UUID | None
    came_from: str  # the website, or the request page
    follow_url: str


class RequestList(BaseModel):
    requests: list[RequestOut]
    counts: dict[str, int]  # of all requests, by state; `erased` ones are only counted


class Start(BaseModel):
    # What an uploaded picture is. A PDF or DXF is always a drawing.
    source_kind: Literal["drawing", "photo"] = "drawing"
    # Begin although the customer has not paid yet.
    without_payment: bool = False


def _out(row: CustomerRequest, state: str, came_from: str | None) -> RequestOut:
    return RequestOut(
        id=row.id,
        state=state,
        created_at=row.created_at,
        products=row.products,
        address=row.address,
        lon=row.lon,
        lat=row.lat,
        note=row.note,
        file_name=row.upload_name,
        contact_name=row.contact_name,
        contact_email=row.contact_email,
        contact_phone=row.contact_phone,
        currency=row.currency,
        amount_minor=row.amount_minor,
        paid_at=row.paid_at,
        project_id=row.project_id,
        came_from=came_from or "",
        follow_url=follow_url(row.id),
    )


_CAME_FROM = func.coalesce(Website.domain, Website.slug)


def _question(company_id: uuid.UUID):
    return (
        with_state(CustomerRequest, _CAME_FROM.label("came_from"))
        .outerjoin(Website, Website.id == CustomerRequest.website_id)
        .where(CustomerRequest.company_id == company_id)
    )


def _one(db: Session, company_id: uuid.UUID, request_id: uuid.UUID, lock: bool = False):
    """The request, where it came from, and its state. An erased one does not exist."""
    question = _question(company_id).where(
        CustomerRequest.id == request_id, CustomerRequest.erased_at.is_(None)
    )
    if lock:
        question = question.with_for_update(of=CustomerRequest)
    found = db.execute(question).one_or_none()
    if found is None:
        raise ApiError(404, "request_not_found", "This request does not exist.")
    return found


@router.get("", summary="Requests from customers, newest first")
def list_requests(
    db: Db,
    company_id: CompanyId,
    state: State | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    skip: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> RequestList:
    question = _question(company_id).where(CustomerRequest.erased_at.is_(None))
    if state:
        question = question.where(state == STATE)
    rows = db.execute(
        question.order_by(CustomerRequest.created_at.desc(), CustomerRequest.id)
        .limit(limit)
        .offset(skip)
    ).all()
    counted = db.execute(
        with_state(func.count()).where(CustomerRequest.company_id == company_id).group_by(STATE)
    ).all()
    counts = dict.fromkeys((*STATES, "erased"), 0) | {s: n for n, s in counted}
    return RequestList(requests=[_out(r, s, c) for r, c, s in rows], counts=counts)


@router.get("/{request_id}", summary="One request")
def read(request_id: uuid.UUID, db: Db, company_id: CompanyId) -> RequestOut:
    row, came_from, state = _one(db, company_id, request_id)
    return _out(row, state, came_from)


@router.get("/{request_id}/file", summary="The file the customer sent", response_class=Response)
def read_file(request_id: uuid.UUID, db: Db, storage: Storage, company_id: CompanyId) -> Response:
    row, _, _ = _one(db, company_id, request_id)
    try:
        data = storage.get(row.upload_key) if row.upload_key else None
    except FileNotFoundError:
        data = None
    if data is None:
        raise ApiError(404, "no_file", "The customer sent no file with this request.")
    kind = detect_kind(data) or "bin"
    # Always saved, never opened inside the app: a stranger made this file.
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="request.{kind}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{request_id}/start", status_code=201, summary="Create the project of a request")
def start(
    request_id: uuid.UUID,
    body: Start,
    db: Db,
    storage: Storage,
    company_id: CompanyId,
    user: CurrentUser,
    finder: Finder,
) -> ProjectDetail:
    # Locked: two people who start it at the same moment get one project.
    row, _, state = _one(db, company_id, request_id, lock=True)
    if row.project_id is not None:
        raise ApiError(
            409, "already_started", "This request has a project already.",
            {"project_id": str(row.project_id)},
        )  # fmt: skip
    if state == "waiting_for_payment" and not body.without_payment:
        raise ApiError(
            409, "not_paid", "The customer has not paid yet. You can also start without payment."
        )

    def belongs(project: Project) -> None:
        row.project_id = project.id
        project.customer_name = row.contact_name[:200]
        project.customer_user_id = row.customer_user_id
        log_action(db, user, "request_started", str(row.id), project_id=project.id)

    try:
        project = project_of(db, storage, finder, row, body.source_kind, belongs)
    except (IntegrityError, DataError):
        db.rollback()
        raise not_stored() from None
    db.refresh(project)
    return project_detail(db, project)


def project_of(db, storage, finder, row: CustomerRequest, source_kind: str, belongs) -> Project:
    """The project with everything the customer gave. Commits."""
    name = (row.address or row.contact_name)[:200]
    if row.upload_key:
        try:
            data = storage.get(row.upload_key)
        except FileNotFoundError:
            raise ApiError(409, "file_missing", "The file of this request is missing.") from None
        if detect_kind(data) in ("pdf", "dxf"):
            source_kind = "drawing"
        return project_from_file(
            db, storage, row.company_id, name, data, row.upload_name, source_kind,
            address=row.address, also=belongs,
        )  # fmt: skip
    project = create_project(db, row.company_id, name, address=row.address)
    db.add(
        Location(
            project_id=project.id,
            label=row.address,
            lon=row.lon,
            lat=row.lat,
            # The customer pointed at the building, or at a spot on the photo.
            match="exact" if row.building else "approximate",
            geocoder=finder.geocoder.name,
            building_id=row.building_id,
            building=row.building,
            building_source=(
                (f"overture {finder.overture.release}" if row.building_id else "customer")
                if row.building
                else ""
            ),
        )
    )
    belongs(project)
    db.commit()
    return project


@router.delete("/{request_id}", status_code=204, summary="Erase the details of the person")
def erase(
    request_id: uuid.UUID, db: Db, storage: Storage, company_id: CompanyId, user: CurrentUser
) -> None:
    """An empty row stays for the count. A project that was started stays too, without the
    name of the customer; delete it as well when its address should go."""
    row, _, _ = _one(db, company_id, request_id, lock=True)
    company = db.get(Company, company_id)
    # The emails about it hold the same details. Each has one of the two links in it.
    db.execute(
        delete(Email).where(
            Email.body.contains(follow_token(row.id)) | Email.body.contains(f"/requests/{row.id}")
        )
    )
    # Sent emails have no text any more, but still an address and the name of the company.
    db.execute(
        delete(Email).where(
            func.lower(Email.to_email) == row.contact_email.lower(),
            Email.from_name == " ".join(company.name.split()),
        )
    )
    if row.project_id is not None:
        project = db.execute(
            select(Project).where(Project.id == row.project_id).with_for_update()
        ).scalar_one()
        if project.customer_name == row.contact_name[:200]:
            project.customer_name = ""
        project.customer_user_id = None
    upload = row.upload_key
    row.address = row.note = row.contact_name = row.contact_email = row.contact_phone = ""
    row.lon = row.lat = row.building = row.building_id = None
    row.upload_key = row.upload_name = row.customer_user_id = None
    row.erased_at = func.now()
    log_action(db, user, "request_erased", str(row.id))
    db.commit()
    if upload:
        storage.delete(f"requests/{row.id}")
