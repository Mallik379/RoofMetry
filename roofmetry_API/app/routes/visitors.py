"""What people without an account can do: send a request and follow it.

Nobody is signed in here. Answers hold only what the customer may know: never a draft, a note
of the company, or a name from its team."""

import json
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator
from shapely.geometry import Polygon
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounts import is_email
from app.address import PHOTO_M, PHOTO_PX, quick_grid
from app.audit import log_automatic
from app.customer_requests import (
    follow_url,
    outline_of,
    price_of,
    request_of,
    tell_received,
    with_state,
)
from app.customers import offer_account
from app.deps import Db, get_scan
from app.errors import ApiError
from app.making_reports import add_report, save_report
from app.models import Company, CustomerRequest, PaymentAccount, Project, Report, Website
from app.product_takeoffs import newest_roof
from app.reports.roof import AUTOMATIC
from app.request_projects import prepare_by_itself
from app.routes.address import (
    Finder,
    Picked,
    Place,
    find_spots,
    no_photo_here,
    readable,
    source_down,
)
from app.routes.auth import place_in, too_many
from app.routes.projects import Storage, clean_file_name
from app.routes.reports import report_file
from app.scanner import Scan, read_upload
from app.sources import SourceDown
from app.uploads import UploadRefused, make_working_image
from app.webhooks import tell_request

router = APIRouter(prefix="/api/public", tags=["for visitors"])

MAX_FILE_BYTES = 10 * 1024 * 1024
M_PER_PX = PHOTO_M / PHOTO_PX
SMALLEST_M2, LARGEST_M2 = 4, 20_000
Product = Literal["roof", "commercial", "gutter", "fascia", "siding"]


# --- sending ------------------------------------------------------------------------------


def _email(value: str) -> str:
    value = value.strip()
    if not is_email(value):
        raise ValueError("enter an email address such as name@example.com")
    return value


def _line(value: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())


def _text(value: str) -> str:
    return "".join(c for c in value if c.isprintable() or c == "\n").strip()


class Corner(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    x: float = Field(ge=0, le=PHOTO_PX)
    y: float = Field(ge=0, le=PHOTO_PX)


class Pointed(Picked):
    """A building, a spot on the photo, or an outline the visitor corrected on the photo."""

    corners: list[Corner] | None = Field(default=None, min_length=3, max_length=60)

    @model_validator(mode="after")
    def _building_or_click(self) -> "Pointed":
        if self.corners is None:
            return super()._building_or_click()
        shape = Polygon([(c.x, c.y) for c in self.corners])
        if not shape.is_valid or not SMALLEST_M2 <= shape.area * M_PER_PX**2 <= LARGEST_M2:
            raise ValueError("this outline cannot be a building; draw it again")
        return self

    def on_the_map(self, place: Place) -> dict[str, Any]:
        grid = quick_grid(place.lon, place.lat)
        ring = [[float(v) for v in grid.to_lonlat(c.x, c.y)] for c in self.corners]
        return {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}


class NewRequest(BaseModel):
    products: list[Product] = Field(min_length=1, max_length=5)
    # A place from the address search with the building, or a file, or both.
    place: Place | None = None
    building: Pointed | None = None
    note: Annotated[str, AfterValidator(_text)] = Field(default="", max_length=1000)
    contact_name: Annotated[str, AfterValidator(readable)] = Field(max_length=120)
    contact_email: Annotated[str, AfterValidator(_email)] = Field(max_length=254)
    contact_phone: Annotated[str, AfterValidator(_line)] = Field(default="", max_length=40)
    # "You may use my details to answer this request."
    consent: Literal[True]
    # No person sees this field. Simple robots fill in everything.
    fax: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _together(self) -> "NewRequest":
        if (self.place is None) != (self.building is None):
            raise ValueError("send the place together with its building")
        if len(set(self.products)) != len(self.products):
            raise ValueError("send every product once")
        return self


class Received(BaseModel):
    follow_url: str


def open_website(db: Session, public_key: str) -> tuple[Website, Company]:
    found = db.execute(
        select(Website, Company)
        .join(Company, Company.id == Website.company_id)
        .where(
            Website.public_key == public_key,
            ~Website.disabled,
            (Website.kind == "page") | Website.verified_at.is_not(None),
            Company.closing_at.is_(None),
            Company.closed_at.is_(None),
        )
    ).one_or_none()
    if found is None:
        raise ApiError(404, "form_closed", "This request form is not open.")
    return found


@router.post("/{public_key}/requests", status_code=201, summary="Send a request")
def send(
    public_key: str,
    request: Request,
    db: Db,
    storage: Storage,
    finder: Finder,
    scan: Annotated[Scan, Depends(get_scan)],
    data: Annotated[str, Form(max_length=20_000, description="NewRequest as JSON")],
    file: Annotated[UploadFile | None, File()] = None,
) -> Received:
    wanted = read_wanted(data)
    open_website(db, public_key)
    if wanted.fax:
        # Looks as if it worked, so the robot learns nothing.
        return Received(follow_url=follow_url(uuid.uuid4()))
    request_id = receive(request, db, storage, finder, scan, wanted, file, public_key)
    return Received(follow_url=follow_url(request_id))


def read_wanted(data: str, **certain: str) -> NewRequest:
    """`certain` values win over what was sent."""
    try:
        body = json.loads(data)
        if certain and isinstance(body, dict):
            body |= certain
        return NewRequest.model_validate(body)
    except ValidationError as error:
        problems = error.errors(include_url=False, include_input=False, include_context=False)
        raise RequestValidationError(problems) from None
    except (ValueError, RecursionError):
        raise ApiError(422, "invalid_request", "The request is not valid JSON.") from None


def receive(
    request: Request,
    db: Session,
    storage: Any,
    finder: Any,
    scan: Scan,
    wanted: NewRequest,
    file: UploadFile | None,
    public_key: str,
    customer_id: uuid.UUID | None = None,
) -> uuid.UUID:
    website, company = open_website(db, public_key)
    guard = request.app.state.guard
    wait = guard.requests_here.take(place_in(request))
    wait = wait or guard.requests_company.take(str(company.id))
    if wait:
        raise too_many(wait)
    needed = {*wanted.products, "drawing"} if file is not None else set(wanted.products)
    if not needed <= set(website.products):
        raise ApiError(422, "product_not_offered", "This company does not offer all of these.")
    if wanted.place is None and file is None:
        raise ApiError(422, "nothing_to_measure", "Give an address, or add a drawing or a photo.")
    website_id, company_id = website.id, company.id
    db.rollback()  # the next steps can take seconds: keep no connection meanwhile

    request_id = uuid.uuid4()
    follow_url(request_id)  # refuses before anything is stored when it is not set up
    row = CustomerRequest(
        id=request_id,
        company_id=company_id,
        website_id=website_id,
        customer_user_id=customer_id,
        products=wanted.products,
        address=wanted.place.label if wanted.place else "",
        note=wanted.note,
        contact_name=wanted.contact_name,
        contact_email=wanted.contact_email,
        contact_phone=wanted.contact_phone,
        consent_at=func.now(),
    )
    if wanted.place and wanted.building:
        if wanted.building.corners:
            row.lon, row.lat = wanted.place.lon, wanted.place.lat
            row.building = wanted.building.on_the_map(wanted.place)
        else:
            [spot] = find_spots(finder, wanted.place, [wanted.building])
            row.lon, row.lat = spot.lon, spot.lat
            if spot.building:
                row.building, row.building_id = spot.building.geometry, spot.building.id
    upload = None
    if file is not None:
        upload = read_upload(file, MAX_FILE_BYTES, scan)
        if len(upload) > MAX_FILE_BYTES:
            raise UploadRefused(413, "file_too_large", "This file is larger than 10 MB.")
        make_working_image(upload, 1)  # refuses what could not be measured later
        row.upload_key = f"requests/{request_id}/original"
        row.upload_name = clean_file_name(file.filename)
    row.currency, row.amount_minor = price_of(db, company_id, wanted.products, upload is not None)
    db.add(row)
    db.flush()
    tell_received(db, db.get(Company, company_id), row)
    tell_request(db, row)
    try:
        if upload is not None:
            storage.put(row.upload_key, upload)
        db.commit()
    except BaseException:
        db.rollback()
        storage.delete(f"requests/{request_id}")
        raise
    prepare_by_itself(db, storage, finder, request_id)
    return request_id


# --- following ------------------------------------------------------------------------------


class Step(BaseModel):
    name: Literal["received", "paid", "being_measured", "ready"]
    words: str
    done: bool
    at: datetime | None = None


class Followed(BaseModel):
    company: str
    contact: str
    colour: str
    logo: bool
    products: list[str]
    address: str
    file_name: str | None
    # The building they chose, in pixels of `/follow/photo`. Empty without one.
    outline: list[dict[str, float]]
    photo: bool  # is there a place to show a photo of?
    asked_on: str
    state: Literal["new", "waiting_for_payment", "in_work", "done"]
    words: str
    steps: list[Step]
    currency: str | None
    amount_minor: int | None
    paid: bool
    can_pay: bool  # `/follow/pay` leads to the payment page
    automatic: bool  # measured without a person
    # Reports that can be downloaded now.
    reports: list[str]
    warning: str = "Whoever has this link can see this page."


Token = Annotated[str, Body(embed=True, max_length=200)]

WORDS = {
    "new": "We received your request and will start soon.",
    "waiting_for_payment": "We received your request. We start as soon as it is paid.",
    "in_work": "Your roof is being measured.",
    "done": "Your measurement is ready.",
}


def _follow(db: Session, token: str) -> tuple[CustomerRequest, Company, str]:
    request_id = request_of(token)
    found = (
        request_id
        and db.execute(
            with_state(CustomerRequest, Company).where(
                CustomerRequest.id == request_id,
                CustomerRequest.erased_at.is_(None),
                Company.closed_at.is_(None),
            )
        ).one_or_none()
    )
    if not found:
        raise ApiError(404, "request_not_found", "This link is not valid, or no longer.")
    return found


@router.post("/follow/account", status_code=202, summary="Send me a link to open an account")
def open_account(token: Token, request: Request, db: Db) -> None:
    """It goes to the address of the request and nowhere else: whoever has the follow link is
    not surely the person who sent the request."""
    row, company, _ = _follow(db, token)
    wait = request.app.state.guard.offers.take(row.contact_email.lower())
    if wait:
        raise too_many(wait)
    offer_account(db, company, row.contact_email)
    db.commit()


# The private part comes in the body, so it stands in no log.
@router.post("/follow", summary="Where a request stands")
def follow(token: Token, db: Db) -> Followed:
    return followed(db, *_follow(db, token))


def takes_payments(db: Session, company_id: uuid.UUID) -> bool:
    question = select(PaymentAccount.provider).where(PaymentAccount.company_id == company_id)
    return db.execute(question).first() is not None


def followed(db: Session, row: CustomerRequest, company: Company, state: str) -> Followed:
    """All that a customer may know about their request."""
    first = row.amount_minor is not None and company.customer_payment
    steps = [Step(name="received", words="Received", done=True, at=row.created_at)]
    if first:
        paid = row.paid_at is not None
        steps.append(Step(name="paid", words="Paid", done=paid, at=row.paid_at))
    started = state in ("in_work", "done")
    roof = newest_roof(db, row.project_id) if state == "done" else None
    automatic = roof is not None and roof.automatic
    steps.append(Step(name="being_measured", words="Being measured", done=started))
    ready = state == "done"
    told = row.done_told_at if ready else None
    steps.append(Step(name="ready", words="Ready", done=ready, at=told))
    return Followed(
        company=company.name,
        contact=company.contact,
        colour=company.brand_colour,
        logo=company.logo_key is not None,
        products=row.products,
        address=row.address,
        file_name=row.upload_name,
        outline=outline_of(row),
        photo=row.lon is not None and row.lat is not None,
        asked_on=row.created_at.date().isoformat(),
        state=state,
        words=WORDS[state] + (f" {AUTOMATIC}" if automatic else ""),
        automatic=automatic,
        steps=steps,
        currency=row.currency,
        amount_minor=row.amount_minor,
        paid=row.paid_at is not None,
        can_pay=first and row.paid_at is None and takes_payments(db, company.id),
        reports=row.products if state == "done" and company.customer_reports else [],
    )


@router.post("/follow/photo", summary="The photo of the place", response_class=Response)
def follow_photo(token: Token, request: Request, db: Db, finder: Finder) -> Response:
    row, _, _ = _follow(db, token)
    lon, lat = row.lon, row.lat
    db.rollback()  # the map services can take seconds: keep no connection meanwhile
    wait = request.app.state.guard.photos.take(place_in(request))
    if wait:
        raise too_many(wait)
    try:
        found = finder.photo(lon, lat) if lon is not None and lat is not None else None
    except SourceDown as error:
        raise source_down(error) from None
    if found is None:
        raise no_photo_here()
    headers = {"Cache-Control": "private, no-store", "Photo-By": quote(found.attribution)}
    return Response(found.jpeg, media_type="image/jpeg", headers=headers)


@router.post("/follow/logo", summary="The logo of the company", response_class=Response)
def follow_logo(token: Token, db: Db, storage: Storage) -> Response:
    _, company, _ = _follow(db, token)
    return logo_of(company, storage)


def logo_of(company: Company, storage: Any) -> Response:
    try:
        data = storage.get(company.logo_key) if company.logo_key else None
    except FileNotFoundError:
        data = None
    if data is None:
        raise ApiError(404, "no_logo", "This company has no logo yet.")
    headers = {"Cache-Control": "private, max-age=600", "X-Content-Type-Options": "nosniff"}
    return Response(data, media_type="image/png", headers=headers)


@router.post("/follow/report", summary="A finished report", response_class=Response)
def follow_report(
    token: Token, product: Annotated[Product, Body(embed=True)], db: Db, storage: Storage
) -> Response:
    return customer_report(db, storage, lambda: _follow(db, token), product, "customer link")


def customer_report(
    db: Session,
    storage: Any,
    look: Callable[[], tuple[CustomerRequest, Company, str]],
    product: str,
    who: str,
) -> Response:
    """The report of a finished request, made now when nobody has made it yet."""
    row, company, state = look()
    if not company.customer_reports or product not in row.products:
        raise ApiError(403, "no_download", "Ask the company for this report.")
    if state != "done":
        raise ApiError(409, "not_ready", "The measurement is not ready yet.")
    # Locked, and looked at again: somebody may be changing the roof right now.
    project = db.execute(
        select(Project).where(Project.id == row.project_id).with_for_update()
    ).scalar_one_or_none()
    if project is None or look()[2] != "done":
        raise ApiError(409, "not_ready", "The measurement is not ready yet.")
    report = db.execute(
        select(Report)
        .where(
            Report.measurement_id == newest_roof(db, project.id).id,
            Report.product == product,
        )
        .order_by(Report.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if report is None:
        try:
            report, _ = add_report(db, storage, project, product)
        except ApiError as error:
            db.rollback()
            if error.code in ("not_enough_credits", "no_price"):  # not the customer's matter
                raise ApiError(
                    409, "not_ready", "This report is not ready yet. Ask the company."
                ) from None
            raise
        log_automatic(
            db, company.id, who, "report_made", project.name,
            project_id=project.id, product=product, version=report.version,
        )  # fmt: skip
        save_report(db, storage, report)
    return report_file(project, storage, report)
