"""Addresses of the company's own software that are told about events, for owners."""

import uuid
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounts import SignedIn
from app.audit import log as log_action
from app.deps import Db, Owner
from app.errors import ApiError
from app.models import Company, WebhookDelivery, WebhookEndpoint
from app.outside import NoAnswer, NotAllowed
from app.routes.auth import too_many
from app.webhooks import secret_of

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])

MAX_ENDPOINTS = 10


class NewEndpoint(BaseModel):
    url: str = Field(max_length=1000)


class Switch(BaseModel):
    disabled: bool


class DeliveryOut(BaseModel):
    id: uuid.UUID
    event: str
    status: str  # queued, sent or failed
    attempts: int
    last_error: str | None
    created_at: datetime
    next_try: datetime | None
    payload: dict[str, Any]


class EndpointOut(BaseModel):
    id: uuid.UUID
    url: str
    disabled: bool
    created_at: datetime


class EndpointMade(EndpointOut):
    secret: str  # shown this once


def _endpoint(db: Session, user: SignedIn, endpoint_id: uuid.UUID, lock=False) -> WebhookEndpoint:
    question = select(WebhookEndpoint).where(
        WebhookEndpoint.id == endpoint_id, WebhookEndpoint.company_id == user.company_id
    )
    row = db.execute(question.with_for_update() if lock else question).scalar_one_or_none()
    if row is None:
        raise ApiError(404, "webhook_not_found", "This address does not exist.")
    return row


def _out(row: WebhookEndpoint) -> EndpointOut:
    return EndpointOut.model_validate(row, from_attributes=True)


def _delivery(row: WebhookDelivery) -> DeliveryOut:
    return DeliveryOut(
        id=row.id,
        event=row.event,
        status=row.status,
        attempts=row.attempts,
        last_error=row.last_error,
        created_at=row.created_at,
        next_try=row.run_after if row.status == "queued" else None,
        payload=row.payload,
    )


def _host(url: str) -> str:
    """For the log: the rest of an address may hold a private part."""
    return urlsplit(url).hostname or ""


@router.get("", summary="The addresses of the company")
def list_endpoints(db: Db, user: Owner) -> list[EndpointOut]:
    rows = db.execute(
        select(WebhookEndpoint)
        .where(WebhookEndpoint.company_id == user.company_id)
        .order_by(WebhookEndpoint.created_at.desc())
    ).scalars()
    return [_out(row) for row in rows]


@router.post("", status_code=201, summary="Add an address. Its secret is shown only here")
def add_endpoint(body: NewEndpoint, request: Request, db: Db, user: Owner) -> EndpointMade:
    wait = request.app.state.guard.checks.take(str(user.company_id))
    if wait:
        raise too_many(wait)
    url = body.url.strip()
    try:
        if not url.isascii() or not url.isprintable() or " " in url:
            raise NotAllowed("This is not a web address.")
        request.app.state.outside.check(url)
    except (NotAllowed, NoAnswer) as error:
        raise ApiError(422, "address_not_allowed", str(error)) from None
    # Stored as `https://` in small letters, as the database wants it.
    url = "https://" + url[len("https://") :]
    db.execute(select(Company.id).where(Company.id == user.company_id).with_for_update())
    count = db.execute(
        select(func.count())
        .select_from(WebhookEndpoint)
        .where(WebhookEndpoint.company_id == user.company_id)
    ).scalar_one()
    if count >= MAX_ENDPOINTS:
        raise ApiError(409, "too_many_webhooks", f"There can be {MAX_ENDPOINTS} addresses.")
    row = WebhookEndpoint(id=uuid.uuid4(), company_id=user.company_id, url=url)
    secret = secret_of(row.id)
    db.add(row)
    log_action(db, user, "webhook_added", _host(url))
    db.commit()
    db.refresh(row)
    return EndpointMade(**_out(row).model_dump(), secret=secret)


@router.put("/{endpoint_id}", summary="Switch an address off or on")
def switch(endpoint_id: uuid.UUID, body: Switch, db: Db, user: Owner) -> EndpointOut:
    row = _endpoint(db, user, endpoint_id, lock=True)
    if row.disabled != body.disabled:
        row.disabled = body.disabled
        log_action(db, user, "webhook_changed", _host(row.url), disabled=body.disabled)
    db.commit()
    return _out(row)


@router.delete("/{endpoint_id}", status_code=204, summary="Remove an address")
def remove(endpoint_id: uuid.UUID, db: Db, user: Owner) -> None:
    row = _endpoint(db, user, endpoint_id, lock=True)
    log_action(db, user, "webhook_removed", _host(row.url))
    db.delete(row)
    db.commit()


@router.get("/{endpoint_id}/deliveries", summary="The last messages, newest first")
def deliveries(
    endpoint_id: uuid.UUID,
    db: Db,
    user: Owner,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[DeliveryOut]:
    _endpoint(db, user, endpoint_id)
    rows = db.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.endpoint_id == endpoint_id)
        .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id)
        .limit(limit)
    ).scalars()
    return [_delivery(row) for row in rows]


def _on(row: WebhookEndpoint) -> None:
    if row.disabled:
        raise ApiError(409, "webhook_off", "This address is switched off. Switch it on first.")


@router.post("/{endpoint_id}/test", status_code=202, summary="Send a test message")
def send_test(endpoint_id: uuid.UUID, request: Request, db: Db, user: Owner) -> DeliveryOut:
    row = _endpoint(db, user, endpoint_id)
    _on(row)
    wait = request.app.state.guard.checks.take(str(user.company_id))
    if wait:
        raise too_many(wait)
    sent = WebhookDelivery(endpoint_id=row.id, event="test", payload={"hello": "It works."})
    db.add(sent)
    db.commit()
    db.refresh(sent)
    return _delivery(sent)


@router.post(
    "/{endpoint_id}/deliveries/{delivery_id}/again",
    status_code=202,
    summary="Send a message again",
)
def send_again(
    endpoint_id: uuid.UUID, delivery_id: uuid.UUID, request: Request, db: Db, user: Owner
) -> DeliveryOut:
    _on(_endpoint(db, user, endpoint_id))
    wait = request.app.state.guard.checks.take(str(user.company_id))
    if wait:
        raise too_many(wait)
    row = db.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.id == delivery_id, WebhookDelivery.endpoint_id == endpoint_id)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ApiError(404, "delivery_not_found", "This message does not exist.")
    row.status, row.attempts, row.last_error, row.run_after = "queued", 0, None, func.now()
    db.commit()
    db.refresh(row)
    return _delivery(row)
