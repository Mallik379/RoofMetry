"""Customers with an account. `/api/my/…` is what they see: only what is theirs, and
everything else does not exist. `/api/customers` is for the team."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.accounts import SignedIn, is_email
from app.audit import log as log_action
from app.customer_requests import follow_url, with_state
from app.customers import asked_for_by, customer, offer_account
from app.deps import CurrentUser, Db, get_scan, require
from app.errors import ApiError
from app.models import (
    Company,
    CustomerRequest,
    LoginSession,
    Measurement,
    Membership,
    Project,
    Report,
    User,
    Website,
)
from app.product_takeoffs import newest_roof
from app.projects import get_project
from app.routes.address import Finder
from app.routes.projects import CompanyId, Storage
from app.routes.reports import report_file
from app.routes.request_form import FormInfo, closed_or, form_info
from app.routes.visitors import (
    Followed,
    Product,
    customer_report,
    followed,
    read_wanted,
    receive,
)
from app.scanner import Scan

router = APIRouter(prefix="/api", tags=["customers"])
own = APIRouter(prefix="/api/my", tags=["customer area"])

Customer = Annotated[SignedIn, Depends(require("customer"))]


# --- for the team -------------------------------------------------------------------------


class CustomerOut(BaseModel):
    id: uuid.UUID
    email: str
    since: datetime
    requests: int
    projects: int


class NewCustomer(BaseModel):
    email: str


class Share(BaseModel):
    # Null stops sharing.
    customer_id: uuid.UUID | None


class Shared(BaseModel):
    customer_id: uuid.UUID | None
    email: str | None


@router.get("/customers", summary="Customers with an account")
def list_customers(db: Db, company_id: CompanyId) -> list[CustomerOut]:
    def count(model: Any) -> Any:
        return (
            select(func.count())
            .select_from(model)
            .where(model.company_id == company_id, model.customer_user_id == User.id)
            .scalar_subquery()
        )

    rows = db.execute(
        select(User.id, User.email, Membership.created_at, count(CustomerRequest), count(Project))
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.company_id == company_id, Membership.role == "customer")
        .order_by(func.lower(User.email))
    ).all()
    return [CustomerOut(id=i, email=e, since=s, requests=r, projects=p) for i, e, s, r, p in rows]


@router.post("/customers", status_code=202, summary="Send somebody a link to open an account")
def invite_customer(body: NewCustomer, request: Request, db: Db, user: CurrentUser) -> None:
    email = body.email.strip()
    if not is_email(email):
        raise ApiError(422, "bad_email", "Enter an email address such as name@example.com.")
    if request.app.state.guard.offers.take(email.lower()):
        raise ApiError(429, "too_many_attempts", "This person got several emails already.")
    offer_account(db, db.get(Company, user.company_id), email, user.id)
    log_action(db, user, "customer_invited", email)
    db.commit()


@router.delete("/customers/{customer_id}", status_code=204, summary="Close a customer's access")
def remove_customer(customer_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    """Their requests stay; erase those one by one when they should go."""
    person = customer(db, user.company_id, customer_id)
    if person is None:
        raise _no_customer()
    for model in (Project, CustomerRequest):
        db.execute(
            update(model)
            .where(model.company_id == user.company_id, model.customer_user_id == customer_id)
            .values(customer_user_id=None)
        )
    for model in (LoginSession, Membership):
        db.execute(
            delete(model).where(model.company_id == user.company_id, model.user_id == customer_id)
        )
    log_action(db, user, "customer_removed", person.email)
    db.commit()


def _no_customer() -> ApiError:
    return ApiError(
        404, "customer_not_found", "This person has no customer account here. Invite them first."
    )


@router.get("/projects/{project_id}/customer", summary="Who a project is shared with")
def shared_with(project_id: uuid.UUID, db: Db, company_id: CompanyId) -> Shared:
    project = get_project(db, company_id, project_id)
    person = project.customer_user_id and customer(db, company_id, project.customer_user_id)
    if not person:
        return Shared(customer_id=None, email=None)
    return Shared(customer_id=person.id, email=person.email)


@router.put("/projects/{project_id}/customer", summary="Share a project with a customer")
def share(
    project_id: uuid.UUID, body: Share, db: Db, company_id: CompanyId, user: CurrentUser
) -> Shared:
    project = get_project(db, company_id, project_id, for_update=True)
    person = None
    if body.customer_id is not None:
        person = customer(db, company_id, body.customer_id)
        if person is None:
            db.rollback()
            raise _no_customer()
    if project.customer_user_id != body.customer_id:
        project.customer_user_id = body.customer_id
        to = person.email if person else "nobody"
        log_action(db, user, "project_shared", project.name, project_id=project.id, to=to)
    db.commit()
    return Shared(customer_id=body.customer_id, email=person.email if person else None)


# --- for a customer -----------------------------------------------------------------------


class MyRequest(Followed):
    id: uuid.UUID
    follow_url: str


class MyProject(BaseModel):
    """A project the company shared, without a request of this customer."""

    id: uuid.UUID
    address: str
    ready: bool
    reports: list[str]  # products whose report can be downloaded


class MyThings(BaseModel):
    requests: list[MyRequest]
    projects: list[MyProject]


class MyForm(FormInfo):
    public_key: str  # for the address search of the form


def _requests(user: SignedIn):
    """Their own requests in the company they are signed in to, and no others."""
    return with_state(CustomerRequest, Company).where(
        CustomerRequest.company_id == user.company_id,
        CustomerRequest.customer_user_id == user.id,
        CustomerRequest.erased_at.is_(None),
    )


def _request(db: Session, user: SignedIn, request_id: uuid.UUID):
    found = db.execute(_requests(user).where(CustomerRequest.id == request_id)).one_or_none()
    if found is None:
        raise ApiError(404, "request_not_found", "This request does not exist.")
    return found


def _my_request(db: Session, row: CustomerRequest, company: Company, state: str) -> MyRequest:
    seen = followed(db, row, company, state)
    return MyRequest(**seen.model_dump(), id=row.id, follow_url=follow_url(row.id))


def _shared(user: SignedIn):
    return select(Project).where(
        Project.company_id == user.company_id,
        Project.customer_user_id == user.id,
        ~asked_for_by(user.id),
    )


def _made(db: Session, project: Project) -> dict[str, Report]:
    """The newest report of each product, made for the roof as it is confirmed now."""
    roof: Measurement | None = newest_roof(db, project.id)
    if project.status != "confirmed" or roof is None:
        return {}
    rows = db.execute(
        select(Report).where(Report.measurement_id == roof.id).order_by(Report.version)
    ).scalars()
    return {r.product: r for r in rows}


@own.get("/requests", summary="My requests, and projects shared with me")
def my_requests(db: Db, user: Customer) -> MyThings:
    rows = db.execute(_requests(user).order_by(CustomerRequest.created_at.desc()).limit(200)).all()
    projects = db.execute(_shared(user).order_by(Project.created_at.desc()).limit(200)).scalars()
    return MyThings(
        requests=[_my_request(db, *row) for row in rows],
        projects=[
            MyProject(
                id=p.id,
                address=p.address or p.name,
                ready=p.status == "confirmed",
                reports=list(_made(db, p)),
            )
            for p in projects
        ],
    )


@own.get("/requests/{request_id}", summary="One of my requests")
def my_request(request_id: uuid.UUID, db: Db, user: Customer) -> MyRequest:
    return _my_request(db, *_request(db, user, request_id))


@own.get(
    "/requests/{request_id}/report/{product}",
    summary="The finished report of my request",
    response_class=Response,
)
def my_report(
    request_id: uuid.UUID, product: Product, db: Db, storage: Storage, user: Customer
) -> Response:
    return customer_report(db, storage, lambda: _request(db, user, request_id), product, user.email)


@own.get(
    "/projects/{project_id}/report/{product}",
    summary="A report of a project shared with me",
    response_class=Response,
)
def shared_report(
    project_id: uuid.UUID, product: Product, db: Db, storage: Storage, user: Customer
) -> Response:
    project = db.execute(_shared(user).where(Project.id == project_id)).scalar_one_or_none()
    report = _made(db, project).get(product) if project else None
    if report is None:
        raise ApiError(404, "report_not_found", "This report does not exist.")
    return report_file(project, storage, report)


def _page(db: Session, user: SignedIn) -> str:
    key = db.execute(
        select(Website.public_key)
        .where(Website.company_id == user.company_id, Website.kind == "page")
        .order_by(Website.created_at, Website.id)
        .limit(1)
    ).scalar_one_or_none()
    return key or ""  # none: `open_website` says that the form is closed


@own.get("/form", summary="What I can ask for")
def my_form(db: Db, user: Customer) -> MyForm:
    key = _page(db, user)
    return MyForm(**form_info(db, key).model_dump(), public_key=key)


@own.get("/form/page", summary="The form, shown inside the app", response_class=Response)
def my_form_page(db: Db, user: Customer) -> Response:
    return closed_or(db, _page(db, user), mine=True)


@own.post("/requests", status_code=201, summary="Send a request")
def new_request(
    request: Request,
    db: Db,
    storage: Storage,
    finder: Finder,
    scan: Annotated[Scan, Depends(get_scan)],
    user: Customer,
    data: Annotated[str, Form(max_length=20_000, description="NewRequest as JSON")],
    file: Annotated[UploadFile | None, File()] = None,
) -> MyRequest:
    """The same as the form for visitors. The email is always the one of the account."""
    wanted = read_wanted(data, contact_email=user.email)
    request_id = receive(request, db, storage, finder, scan, wanted, file, _page(db, user), user.id)
    return _my_request(db, *_request(db, user, request_id))
