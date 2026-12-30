"""The activity log of a company: who did something important, and when.

Rows are only added, in the transaction of the change itself: either both are stored or
neither is. Never put a password, a key or a private link in here."""

import uuid
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.accounts import SignedIn
from app.models import AuditEntry

Action = Literal[
    "signed_up",
    "signed_in",
    "invite_sent",
    "invite_withdrawn",
    "invite_accepted",
    "role_changed",
    "member_removed",
    "measurement_confirmed",
    "project_deleted",
    "report_made",
    "group_deleted",
    "exported",
    "company_changed",
    "logo_changed",
    "password_changed",
    "two_step_on",
    "two_step_off",
    "recovery_codes_made",
    "request_started",
    "request_erased",
    "website_added",
    "website_changed",
    "website_removed",
    "ordering_changed",
    "customer_invited",
    "customer_removed",
    "project_shared",
    "key_made",
    "key_stopped",
    "webhook_added",
    "webhook_changed",
    "webhook_removed",
    "payment_started",
    "plan_ended",
    "payment_asked",
    "company_brought",
    "alert_closed",
    "project_erased",
    "company_erased",
    "company_closing",
    "company_kept",
    "retention_changed",
    "data_exported",
    "data_downloaded",
    "second_look_asked",
    # By the operator (app/operator.py).
    "credits_granted",
    "credits_returned",
    "payment_refunded",
    "price_changed",
    "pack_changed",
    "plan_changed",
    "platform_role_changed",
    "partner_changed",
    "commission_settled",
    "payment_account_changed",
]


def log(
    db: Session, who: SignedIn, action: Action, target: str = "", **detail: str | int | uuid.UUID
) -> None:
    """The caller commits."""
    facts: dict[str, Any] = {
        k: str(v) if isinstance(v, uuid.UUID) else v for k, v in detail.items()
    }
    db.add(
        AuditEntry(
            company_id=who.company_id,
            actor=who.email,
            action=action,
            target=target,
            detail={"by": str(who.id)} | facts,
        )
    )


def log_automatic(
    db: Session,
    company_id: uuid.UUID | None,
    actor: str,
    action: Action,
    target: str = "",
    **detail: str | int | uuid.UUID,
) -> None:
    """Something that happened without a member of the team, such as "customer link"."""
    facts = {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in detail.items()}
    db.add(
        AuditEntry(company_id=company_id, actor=actor, action=action, target=target, detail=facts)
    )
