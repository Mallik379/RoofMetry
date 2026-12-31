"""The request form for visitors: its page, what it needs to know, and its address search."""

from html import escape
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.accounts import Attempts
from app.customer_requests import PRODUCT_WORDS
from app.deps import Db
from app.errors import ApiError
from app.models import CustomerPrice, Website
from app.routes import address
from app.routes.address import BuildingsOut, Finder, Lat, Lon, SearchOut
from app.routes.auth import place_in, too_many
from app.routes.projects import Storage
from app.routes.visitors import logo_of, open_website
from app.settings import API_DIR

router = APIRouter(tags=["for visitors"])
FILES = API_DIR / "app" / "form"
Key = Annotated[str, Path(max_length=100)]


class Offer(BaseModel):
    product: str
    words: str
    amount_minor: int | None


class FormInfo(BaseModel):
    company: str
    contact: str
    colour: str
    logo: bool
    offers: list[Offer]
    drawing: bool  # may a visitor send a file?
    drawing_price: int | None  # of a roof measured from that file
    currency: str
    pay_first: bool


# --- the page -----------------------------------------------------------------------------


def _page(site: Website, mine: bool = False) -> HTMLResponse:
    """Only the company's own proved domain may show it inside its pages, and the app itself
    for a customer who is signed in (`mine`)."""
    around = f"{site.domain} *.{site.domain}" if site.kind == "site" else "'none'"
    if mine:
        around = "'self'"
    rules = (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        f"connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors {around}"
    )
    text = (FILES / "form.html").read_text(encoding="utf-8")
    return HTMLResponse(
        text.replace("%KEY%", escape(site.public_key)).replace("%MINE%", "yes" if mine else ""),
        headers={
            "Content-Security-Policy": rules,
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.get("/r/{slug}", summary="The request page of a company", response_class=HTMLResponse)
def hosted_page(slug: Key, db: Db) -> HTMLResponse:
    key = db.execute(select(Website.public_key).where(Website.slug == slug)).scalar_one_or_none()
    return closed_or(db, key or "")


@router.get(
    "/api/public/{public_key}/form",
    summary="The form for a website, shown inside it",
    response_class=HTMLResponse,
)
def framed_page(public_key: Key, db: Db) -> HTMLResponse:
    return closed_or(db, public_key)


def closed_or(db, public_key: str, mine: bool = False) -> HTMLResponse:
    try:
        site, _ = open_website(db, public_key)
    except ApiError as error:
        words = f"<!doctype html><title>Closed</title><p>{escape(error.message)}</p>"
        rules = {"Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"}
        return HTMLResponse(words, status_code=404, headers=rules)
    return _page(site, mine)


def _file(name: str, media_type: str) -> FileResponse:
    headers = {"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"}
    return FileResponse(FILES / name, media_type=media_type, headers=headers)


@router.get("/api/public/embed.js", summary="The script for a website", response_class=Response)
def embed_script() -> FileResponse:
    return _file("embed.js", "text/javascript")


@router.get("/api/public/form.js", summary="The form itself", response_class=Response)
def form_script() -> FileResponse:
    return _file("form.js", "text/javascript")


@router.get("/api/public/form.css", summary="Its style", response_class=Response)
def form_style() -> FileResponse:
    return _file("form.css", "text/css")


# --- what it asks -------------------------------------------------------------------------


@router.get("/api/public/{public_key}/info", summary="The company, its offers and prices")
def info(public_key: Key, db: Db) -> FormInfo:
    return form_info(db, public_key)


def form_info(db, public_key: str) -> FormInfo:
    site, company = open_website(db, public_key)
    prices = {
        p.product: p
        for p in db.execute(
            select(CustomerPrice).where(CustomerPrice.company_id == company.id)
        ).scalars()
    }
    currency = next((p.currency for p in prices.values()), "USD")

    def amount(product: str) -> int | None:
        return prices[product].amount_minor if product in prices else None

    return FormInfo(
        company=company.name,
        contact=company.contact,
        colour=company.brand_colour,
        logo=company.logo_key is not None,
        offers=[
            Offer(product=p, words=PRODUCT_WORDS[p], amount_minor=amount(p))
            for p in PRODUCT_WORDS
            if p in site.products and p != "drawing"
        ],
        drawing="drawing" in site.products,
        drawing_price=amount("drawing"),
        currency=currency,
        pay_first=company.customer_payment,
    )


@router.get("/api/public/{public_key}/logo", summary="The logo", response_class=Response)
def logo(public_key: Key, db: Db, storage: Storage) -> Response:
    _, company = open_website(db, public_key)
    return logo_of(company, storage)


def _allowed(request: Request, db, public_key: str, limit: Attempts) -> None:
    open_website(db, public_key)
    db.rollback()  # the map services can take seconds: keep no connection meanwhile
    wait = limit.take(place_in(request))
    if wait:
        raise too_many(wait)


@router.get("/api/public/{public_key}/address/search", summary="Places that match an address")
def search(
    public_key: Key,
    request: Request,
    db: Db,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    finder: Finder,
) -> SearchOut:
    _allowed(request, db, public_key, request.app.state.guard.looks)
    return address.search(q, finder)


@router.get("/api/public/{public_key}/address/buildings", summary="Buildings near a place")
def buildings(
    public_key: Key, request: Request, db: Db, lon: Lon, lat: Lat, finder: Finder
) -> BuildingsOut:
    _allowed(request, db, public_key, request.app.state.guard.looks)
    found = address.buildings(lon, lat, finder)
    if found.photo:
        where = urlencode({"lon": lon, "lat": lat})
        found.photo.url = f"/api/public/{public_key}/address/photo?{where}"
    return found


@router.get(
    "/api/public/{public_key}/address/photo",
    summary="The quick photo of a place",
    response_class=Response,
)
def photo(
    public_key: Key, request: Request, db: Db, lon: Lon, lat: Lat, finder: Finder
) -> Response:
    _allowed(request, db, public_key, request.app.state.guard.photos)
    return address.photo(lon, lat, finder)
