"""The request page, websites with the form, and what customers can order (managers only)."""

import io
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.accounts import is_email
from app.audit import log as log_action
from app.deps import Db, Manager
from app.errors import ApiError
from app.models import CustomerPrice, PaymentAccount, Website
from app.outside import Outside
from app.settings import API_DIR, get_settings
from app.websites import (
    PROOF_PATH,
    SLUG,
    domain_from,
    lock_company,
    new_website,
    not_found,
    note_check,
    page_of,
    problem_with,
)

router = APIRouter(prefix="/api", tags=["request page"])

MAX_SITES = 20
PLUGIN: Path = API_DIR / "integrations" / "wordpress" / "roof-measurement.php"


def get_outside(request: Request) -> Outside:
    return request.app.state.outside


class PageOut(BaseModel):
    slug: str
    url: str
    open: bool


class Proof(BaseModel):
    path: str
    content: str


class SiteOut(BaseModel):
    id: uuid.UUID
    domain: str
    state: Literal["working", "not_proved", "switched_off"]
    problem: str  # what is missing, or what was wrong at the last check
    checked_at: datetime | None
    proof: Proof
    script: str  # the line for the page of the website


class Websites(BaseModel):
    page: PageOut
    sites: list[SiteOut]


class PageChange(BaseModel):
    slug: str = Field(max_length=60)
    open: bool = True


class NewSite(BaseModel):
    domain: str = Field(max_length=300)


def _app_url() -> str:
    return get_settings().APP_URL.rstrip("/")


def _page(row: Website) -> PageOut:
    return PageOut(slug=row.slug, url=f"{_app_url()}/r/{row.slug}", open=not row.disabled)


def _site(row: Website) -> SiteOut:
    state = "switched_off" if row.disabled else "working" if row.verified_at else "not_proved"
    missing = f"Put the file {PROOF_PATH.rsplit('/', 1)[1]} into the folder .well-known on "
    return SiteOut(
        id=row.id,
        domain=row.domain,
        state=state,
        problem=row.problem or ("" if state == "working" else f"{missing}{row.domain}."),
        checked_at=row.checked_at,
        proof=Proof(path=PROOF_PATH, content=row.verify_token),
        script=f'<script src="{_app_url()}/api/public/embed.js" data-key="{row.public_key}">'
        "</script>",
    )


def _one(db: Session, company_id: uuid.UUID, site_id: uuid.UUID, lock: bool = False) -> Website:
    question = select(Website).where(
        Website.id == site_id, Website.company_id == company_id, Website.kind == "site"
    )
    row = db.execute(question.with_for_update() if lock else question).scalar_one_or_none()
    if row is None:
        raise not_found()
    return row


@router.get("/websites", summary="The request page and the websites with the form")
def list_websites(db: Db, user: Manager) -> Websites:
    page = page_of(db, lock_company(db, user.company_id))
    sites = db.execute(
        select(Website)
        .where(Website.company_id == user.company_id, Website.kind == "site")
        .order_by(Website.created_at, Website.id)
    ).scalars()
    out = Websites(page=_page(page), sites=[_site(s) for s in sites])
    db.commit()
    return out


@router.put("/websites/page", summary="Change the address of the request page, or close it")
def change_page(body: PageChange, db: Db, user: Manager) -> PageOut:
    slug = body.slug.strip().lower()
    if not SLUG.fullmatch(slug):
        raise ApiError(
            422, "bad_slug", "Use 3 to 60 small letters, digits and hyphens, such as alder-roofing."
        )
    page = page_of(db, lock_company(db, user.company_id))
    page.slug, page.disabled = slug, not body.open
    log_action(db, user, "website_changed", slug)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "slug_taken", "Another company uses this address.") from None
    return _page(page)


@router.post("/websites", status_code=201, summary="Add a website that will show the form")
def add_site(body: NewSite, db: Db, user: Manager) -> SiteOut:
    domain = domain_from(body.domain)
    if domain is None:
        raise ApiError(422, "bad_domain", "Enter the address of the website, such as example.com.")
    lock_company(db, user.company_id)
    known = db.execute(
        select(Website.domain).where(Website.company_id == user.company_id, Website.kind == "site")
    ).scalars()
    known = list(known)
    if domain in known:
        raise ApiError(409, "domain_exists", "This website is in the list already.")
    if len(known) >= MAX_SITES:
        raise ApiError(409, "too_many_websites", f"A company can have {MAX_SITES} websites.")
    row = new_website(db, user.company_id, kind="site", domain=domain)
    db.add(row)
    log_action(db, user, "website_added", domain)
    db.commit()
    return _site(row)


@router.post("/websites/{website_id}/check", summary="Look for the proof file now")
def check_site(
    website_id: uuid.UUID,
    db: Db,
    user: Manager,
    outside: Annotated[Outside, Depends(get_outside)],
    request: Request,
) -> SiteOut:
    row = _one(db, user.company_id, website_id)
    wait = request.app.state.guard.checks.take(str(user.company_id))
    if wait:
        raise ApiError(429, "too_many_attempts", "Wait a minute, then check again.")
    domain, token = row.domain, row.verify_token
    db.rollback()  # the website may take long: keep no connection meanwhile
    problem = problem_with(outside, domain, token)
    row = _one(db, user.company_id, website_id, lock=True)
    try:
        note_check(db, row, problem)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            409, "domain_taken", f"{domain} is used by another company here. Remove it there first."
        ) from None
    return _site(row)


@router.delete("/websites/{website_id}", status_code=204, summary="Remove a website")
def remove_site(website_id: uuid.UUID, db: Db, user: Manager) -> None:
    row = _one(db, user.company_id, website_id, lock=True)
    log_action(db, user, "website_removed", row.domain)
    db.execute(delete(Website).where(Website.id == row.id))
    db.commit()


@router.get(
    "/websites/{website_id}/plugin",
    summary="The WordPress plugin, ready for this website",
    response_class=Response,
)
def plugin(website_id: uuid.UUID, db: Db, user: Manager) -> Response:
    row = _one(db, user.company_id, website_id)
    code = PLUGIN.read_text(encoding="utf-8")
    for name, value in (
        ("%ADDRESS%", _app_url()), ("%KEY%", row.public_key), ("%PROOF%", row.verify_token),
    ):  # fmt: skip
        code = code.replace(name, value.replace("\\", "\\\\").replace("'", "\\'"))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("roof-measurement/roof-measurement.php", code)
    name = 'attachment; filename="roof-measurement.zip"'
    headers = {"Content-Disposition": name, "Cache-Control": "private, no-store"}
    return Response(out.getvalue(), media_type="application/zip", headers=headers)


# --- what customers can order -----------------------------------------------------------------

Product = Literal["roof", "commercial", "gutter", "fascia", "siding", "drawing"]


class Ordering(BaseModel):
    """Amounts in the smallest unit of the currency. A product without a price can be
    ordered too; then the company names the price itself."""

    products: list[Product] = Field(min_length=1, max_length=6)
    currency: Literal["USD", "CAD", "EUR", "GBP", "AUD", "INR"] = "USD"
    prices: dict[Product, Annotated[int, Field(strict=True, gt=0, le=100_000_000)]] = {}
    customer_payment: bool = False
    customer_reports: bool = False
    # A new request gets its project and drawing by itself; a person checks and confirms.
    auto_prepare: bool = False
    # Also confirm without a person, when nothing speaks against it.
    auto_confirm: bool = False
    # Who is told about a new request. Empty: the owners.
    notify_email: str = Field(default="", max_length=254)

    @field_validator("products")
    @classmethod
    def _something_to_measure(cls, value: list[str]) -> list[str]:
        value = list(dict.fromkeys(value))
        if value == ["drawing"]:
            raise ValueError("choose at least one product besides the drawing")
        return value

    @field_validator("notify_email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip()
        if value and not is_email(value):
            raise ValueError("enter an email address such as name@example.com")
        return value


class OrderingOut(Ordering):
    auto_confirm_allowed: bool


def _ordering(db: Session, company, page: Website) -> OrderingOut:
    rows = list(
        db.execute(select(CustomerPrice).where(CustomerPrice.company_id == company.id)).scalars()
    )
    return OrderingOut(
        products=page.products,
        currency=rows[0].currency if rows else "USD",
        prices={r.product: r.amount_minor for r in rows},
        customer_payment=company.customer_payment,
        customer_reports=company.customer_reports,
        auto_prepare=page.auto_prepare,
        auto_confirm=company.auto_confirm,
        auto_confirm_allowed=get_settings().AUTO_RESULTS_ALLOWED,
        notify_email=company.notify_email,
    )


@router.get(
    "/ordering",
    summary="What customers can order, and at what price",
)
def read_ordering(db: Db, user: Manager) -> OrderingOut:
    company = lock_company(db, user.company_id)
    out = _ordering(db, company, page_of(db, company))
    db.commit()
    return out


@router.put("/ordering", summary="Change it. New prices count for new requests only")
def change_ordering(body: Ordering, db: Db, user: Manager) -> OrderingOut:
    company = lock_company(db, user.company_id)
    page = page_of(db, company)
    if body.customer_payment and not company.customer_payment:
        account = select(PaymentAccount.provider).where(PaymentAccount.company_id == company.id)
        if db.execute(account).first() is None:
            raise ApiError(
                409,
                "no_payment_account",
                "Connect an account for payments first. Until then customers could not pay.",
            )
    if body.auto_confirm and not get_settings().AUTO_RESULTS_ALLOWED:
        raise ApiError(
            409,
            "not_compared_yet",
            "Results without a check can only be switched on after the app was compared with "
            "roofs measured by hand.",
        )
    db.execute(
        update(Website)
        .where(Website.company_id == company.id)
        .values(products=body.products, auto_prepare=body.auto_prepare)
    )
    db.execute(delete(CustomerPrice).where(CustomerPrice.company_id == company.id))
    for product, amount in body.prices.items():
        db.add(
            CustomerPrice(
                company_id=company.id, product=product, currency=body.currency, amount_minor=amount
            )
        )
    company.customer_payment = body.customer_payment
    company.customer_reports = body.customer_reports
    company.auto_confirm = body.auto_confirm
    company.notify_email = body.notify_email
    log_action(db, user, "ordering_changed")
    db.commit()
    return _ordering(db, company, page)
