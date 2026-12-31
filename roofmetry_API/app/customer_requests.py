"""What customers ask for (API-25): the state of a request, its private link, its emails."""

import base64
import hashlib
import hmac
import uuid

from shapely.geometry import Polygon
from sqlalchemy import ColumnElement, Text, func, literal_column, select
from sqlalchemy.orm import Session

from app import letters
from app.address import quick_grid
from app.errors import ApiError
from app.grid import building_rings
from app.models import (
    Company,
    CustomerPrice,
    CustomerRequest,
    Membership,
    Project,
    User,
)
from app.settings import get_settings

# The one rule about where a request stands, for the list, the follow page and the emails.
# It needs the request, its company and its project (outer join) in the question.
# Done: the roof is confirmed as it is now, and every other product is calculated from it.
STATE: ColumnElement[str] = literal_column(
    """CASE
    WHEN requests.erased_at IS NOT NULL THEN 'erased'
    WHEN projects.id IS NULL AND companies.customer_payment
         AND requests.amount_minor IS NOT NULL AND requests.paid_at IS NULL
      THEN 'waiting_for_payment'
    WHEN projects.id IS NULL THEN 'new'
    WHEN projects.status = 'confirmed' AND NOT EXISTS (
      SELECT 1 FROM unnest(requests.products) AS wanted(product)
       WHERE wanted.product NOT IN ('roof', 'drawing') AND NOT EXISTS (
         SELECT 1 FROM takeoffs t
          WHERE t.product = wanted.product
            AND t.measurement_id = (SELECT m.id FROM measurements m
                                     WHERE m.project_id = projects.id
                                     ORDER BY m.version DESC LIMIT 1)
            AND NOT jsonb_path_exists(t.result, '$.issues[*] ? (@.level == "blocker")')))
      THEN 'done'
    ELSE 'in_work' END""",
    Text,
)
STATES = ("new", "waiting_for_payment", "in_work", "done")

PRODUCT_WORDS = {
    "roof": "Roof",
    "commercial": "Commercial roof",
    "gutter": "Gutters",
    "fascia": "Fascia and soffit",
    "siding": "Siding",
    "drawing": "Drawing",
}


def with_state(*columns):
    return (
        select(*columns, STATE.label("state"))
        .select_from(CustomerRequest)
        .join(Company, Company.id == CustomerRequest.company_id)
        .outerjoin(Project, Project.id == CustomerRequest.project_id)
    )


def outline_of(row: CustomerRequest) -> list[dict[str, float]]:
    """The building the customer pointed at, in pixels of the quick photo of the place."""
    if row.lon is None or row.lat is None:
        return []
    rings = building_rings(row.building, quick_grid(row.lon, row.lat))
    largest = max(rings, key=lambda ring: Polygon(ring).area, default=[])
    return [{"x": round(float(x), 1), "y": round(float(y), 1)} for x, y in largest]


# --- the private link ---------------------------------------------------------------------
# It is made from the id of the request and the key of the server, so it is stored nowhere
# and the company can still copy it again. Erasing the request ends it.


def _seal(request_id: uuid.UUID) -> bytes:
    key = get_settings().SECRET_KEY
    if key is None:
        raise ApiError(
            503, "not_set_up", "Requests are not set up on this server yet. SECRET_KEY is missing."
        )
    own = hashlib.sha256(b"follow link:" + key.get_secret_value().encode()).digest()
    return hmac.new(own, request_id.bytes, hashlib.sha256).digest()


def follow_token(request_id: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(request_id.bytes + _seal(request_id)).decode()


def follow_url(request_id: uuid.UUID) -> str:
    return f"{get_settings().APP_URL.rstrip('/')}/o/{follow_token(request_id)}"


def request_of(token: str) -> uuid.UUID | None:
    try:
        data = base64.b64decode(token.encode("ascii"), altchars=b"-_", validate=True)
    except ValueError:
        return None
    if len(data) != 48:
        return None
    request_id = uuid.UUID(bytes=data[:16])
    return request_id if hmac.compare_digest(data[16:], _seal(request_id)) else None


# --- price --------------------------------------------------------------------------------


def price_of(
    db: Session, company_id: uuid.UUID, products: list[str], from_file: bool
) -> tuple[str | None, int | None]:
    """The price now, or nothing when one is missing: then the company names it itself.
    A roof measured from a file the customer sends has the price of `drawing`."""
    rows = {
        p.product: p
        for p in db.execute(
            select(CustomerPrice).where(CustomerPrice.company_id == company_id)
        ).scalars()
    }
    wanted = ["drawing" if p == "roof" and from_file and "drawing" in rows else p for p in products]
    if not all(p in rows for p in wanted) or len({rows[p].currency for p in wanted}) != 1:
        return None, None
    return rows[wanted[0]].currency, sum(rows[p].amount_minor for p in wanted)


# --- emails ---------------------------------------------------------------------------------


def words_for(products: list[str]) -> str:
    return ", ".join(PRODUCT_WORDS[p] for p in products)


def who_is_told(db: Session, company: Company) -> list[str]:
    if company.notify_email:
        return [company.notify_email]
    return list(
        db.execute(
            select(User.email)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.company_id == company.id, Membership.role == "owner", ~User.disabled)
            .order_by(User.email)
        ).scalars()
    )


def tell_received(db: Session, company: Company, request: CustomerRequest) -> None:
    link = follow_url(request.id)
    letters.request_received(db, request.contact_email, company, words_for(request.products), link)
    for to in who_is_told(db, company):
        letters.new_request(
            db,
            to,
            company,
            request.contact_name,
            request.address or request.upload_name or "",
            words_for(request.products),
            f"{get_settings().APP_URL.rstrip('/')}/requests/{request.id}",
        )


def tell_if_done(db: Session, project_id: uuid.UUID) -> None:
    """Call it when something was confirmed or calculated. The customer hears of it once,
    also when the roof is corrected later. The caller commits."""
    db.flush()
    found = db.execute(
        with_state(CustomerRequest, Company)
        .where(CustomerRequest.project_id == project_id, CustomerRequest.done_told_at.is_(None))
        .with_for_update(of=CustomerRequest)
    ).all()
    for request, company, state in found:
        if state == "done":
            request.done_told_at = func.now()
            letters.request_done(
                db, request.contact_email, company, words_for(request.products),
                follow_url(request.id),
            )  # fmt: skip
