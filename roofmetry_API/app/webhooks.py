"""Telling the software of a company what happened (API-30).

An event is stored in the same transaction as what happened, so none is lost and none is
invented. A worker sends it. A message holds ids, states and confirmed numbers, and never a
name or an address of a person: the receiver reads the rest with its API key."""

import base64
import hashlib
import hmac
import json
import logging
import time
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.errors import ApiError
from app.models import (
    Company,
    CustomerRequest,
    Measurement,
    Project,
    WebhookDelivery,
    WebhookEndpoint,
)
from app.outside import NoAnswer, NotAllowed, Outside
from app.settings import get_settings

log = logging.getLogger(__name__)

Event = Literal[
    "project.needs_review",
    "measurement.confirmed",
    "project.failed",
    "group.finished",
    "request.created",
    "test",
]

# After the first, second … attempt. With the last one that makes six attempts.
PAUSES = [timedelta(minutes=m) for m in (1, 5, 30, 2 * 60, 12 * 60)]
# How long one sending may take before another worker may try.
LEASE = timedelta(minutes=2)
SECONDS = 10


# --- signing --------------------------------------------------------------------------------
# The secret is made from the id of the endpoint and the key of the server, so it is stored
# nowhere.


def secret_of(endpoint_id: uuid.UUID) -> str:
    key = get_settings().SECRET_KEY
    if key is None:
        raise ApiError(
            503, "not_set_up", "Webhooks are not set up on this server yet. SECRET_KEY is missing."
        )
    own = hashlib.sha256(b"webhook secret:" + key.get_secret_value().encode()).digest()
    seal = hmac.new(own, endpoint_id.bytes, hashlib.sha256).digest()
    return "whsec_" + base64.urlsafe_b64encode(seal).decode().rstrip("=")


def signature(secret: str, body: bytes, at: int) -> str:
    seal = hmac.new(secret.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={at},v1={seal}"


# --- what happened ----------------------------------------------------------------------------


def tell(db: Session, company_id: uuid.UUID, event: Event, **data: Any) -> None:
    """One delivery for each address of the company that is on. The caller commits."""
    db.execute(
        insert(WebhookDelivery).from_select(
            ["id", "endpoint_id", "event", "payload"],
            select(
                func.gen_random_uuid(),
                WebhookEndpoint.id,
                text("CAST(:event AS text)").bindparams(event=event),
                text("CAST(:data AS jsonb)").bindparams(data=json.dumps(data)),
            )
            .join(Company, Company.id == WebhookEndpoint.company_id)
            .where(
                WebhookEndpoint.company_id == company_id,
                ~WebhookEndpoint.disabled,
                Company.closed_at.is_(None),
            ),
            include_defaults=False,
        )
    )


def tell_needs_review(db: Session, project: Project) -> None:
    tell(db, project.company_id, "project.needs_review", project_id=str(project.id))


def tell_confirmed(db: Session, project: Project, row: Measurement) -> None:
    tell(
        db,
        project.company_id,
        "measurement.confirmed",
        project_id=str(project.id),
        version=row.version,
        automatic=row.automatic,
        area_m2=row.result["totals"]["area_m2"],
        estimated_share=row.result["totals"]["estimated_share"],
    )
    if project.group_id is not None:
        tell_if_finished(db, project.company_id, project.group_id)


def tell_if_finished(db: Session, company_id: uuid.UUID, group_id: uuid.UUID) -> None:
    """When every building of a job is confirmed. Two last buildings confirmed at the same
    moment take turns here, so the second one sees the first."""
    db.flush()
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(group_id), 30))))
    buildings, open_ones = db.execute(
        select(func.count(), func.count().filter(Project.status != "confirmed")).where(
            Project.group_id == group_id
        )
    ).one()
    if buildings and not open_ones:
        tell(db, company_id, "group.finished", group_id=str(group_id), buildings=buildings)


def tell_request(db: Session, request: CustomerRequest) -> None:
    tell(
        db,
        request.company_id,
        "request.created",
        request_id=str(request.id),
        products=list(request.products),
    )


# --- sending ------------------------------------------------------------------------------------


def message(row: WebhookDelivery) -> bytes:
    """The same bytes at every attempt; `id` tells the receiver that it is a repeat."""
    content = {
        "id": str(row.id),
        "event": row.event,
        "created_at": row.created_at.isoformat(),
        "data": row.payload,
    }
    return json.dumps(content, separators=(",", ":")).encode()


class WebhookSender:
    def __init__(
        self, sessions: sessionmaker, outside: Outside, clock: Callable[[], float] = time.time
    ) -> None:
        self.sessions, self.outside, self.clock = sessions, outside, clock

    def work_one(self) -> bool:
        """Send the next message. False when none is due."""
        with self.sessions() as db:
            found = db.execute(
                select(WebhookDelivery, WebhookEndpoint.url)
                .join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
                .where(
                    WebhookDelivery.status == "queued",
                    WebhookDelivery.run_after <= func.now(),
                    ~WebhookEndpoint.disabled,
                )
                .order_by(WebhookDelivery.run_after)
                .limit(1)
                .with_for_update(of=WebhookDelivery, skip_locked=True)
            ).one_or_none()
            if found is None:
                return False
            row, url = found
            row.attempts += 1
            row.run_after = func.now() + LEASE
            db.commit()
            db.refresh(row)
            body, attempt = message(row), row.attempts
            delivery_id, endpoint_id = row.id, row.endpoint_id
        problem = self._send(url, endpoint_id, body)
        self._done(delivery_id, attempt, problem)
        return True

    def _send(self, url: str, endpoint_id: uuid.UUID, body: bytes) -> str | None:
        """None when it arrived, else why not."""
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Webhook/1",
            "Webhook-Signature": signature(secret_of(endpoint_id), body, int(self.clock())),
        }
        try:
            answer = self.outside.ask(
                url,
                method="POST",
                body=body,
                headers=headers,
                redirects=0,
                most_bytes=1024 * 1024,
                seconds=SECONDS,
            )
        except (NotAllowed, NoAnswer) as error:
            return str(error)
        if 200 <= answer.status < 300:
            return None
        if 300 <= answer.status < 400:
            return f"It answered {answer.status}, a redirect. Enter the final address."
        return f"It answered {answer.status}."

    def _done(self, delivery_id: uuid.UUID, attempt: int, problem: str | None) -> None:
        with self.sessions() as db:
            row = db.get(WebhookDelivery, delivery_id, with_for_update=True)
            if row is None or row.attempts != attempt or row.status != "queued":
                return  # removed, sent again by a person, or taken over by another worker
            row.last_error = problem
            if problem is None:
                row.status = "sent"
            elif attempt > len(PAUSES):
                row.status = "failed"
            else:
                row.run_after = func.now() + PAUSES[attempt - 1]
            endpoint_id = row.endpoint_id
            db.commit()
            if problem is not None:
                log.warning("webhook %s was not taken (attempt %s)", delivery_id, attempt)
                # Its other messages wait a moment too, so an address that is down does not
                # hold up those of other companies.
                db.execute(
                    update(WebhookDelivery)
                    .where(
                        WebhookDelivery.endpoint_id == endpoint_id,
                        WebhookDelivery.status == "queued",
                        WebhookDelivery.run_after < func.now() + PAUSES[0],
                    )
                    .values(run_after=func.now() + PAUSES[0])
                    .execution_options(synchronize_session=False)
                )
                db.commit()
