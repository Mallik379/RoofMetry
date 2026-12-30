"""Rows that have done their work and may hold an email address. The worker removes them
once a day; the health check `old_data` looks whether that really happens."""

from datetime import timedelta

from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    Alert,
    CheckRun,
    Email,
    IdempotencyKey,
    Invite,
    LoginSession,
    PasswordReset,
    WebhookDelivery,
)

NAME = "cleaning"
MONTH = timedelta(days=30)


def _rules(late: timedelta) -> list[tuple[str, type, ColumnElement[bool]]]:
    """What is too old. `late` gives the daily work some time before anybody complains."""
    now = func.now() - late
    return [
        ("sign-ins that ended", LoginSession, LoginSession.expires_at < now),
        ("password links that ended", PasswordReset, PasswordReset.expires_at < now),
        (
            "old invites",
            Invite,
            or_(Invite.expires_at < now - MONTH, Invite.accepted_at < now - MONTH),
        ),
        ("old emails", Email, (Email.status != "queued") & (Email.created_at < now - MONTH)),
        (
            "old messages to webhooks",
            WebhookDelivery,
            (WebhookDelivery.status != "queued") & (WebhookDelivery.created_at < now - MONTH),
        ),
        (
            "remembered API answers",
            IdempotencyKey,
            IdempotencyKey.created_at < now - timedelta(days=2),
        ),
        ("old check results", CheckRun, CheckRun.created_at < now - MONTH),
        ("alerts closed a year ago", Alert, Alert.closed_at < now - timedelta(days=365)),
    ]


def clean(db: Session) -> dict[str, int]:
    """How many rows went, by kind. The caller commits."""
    return {
        words: db.execute(delete(model).where(rule)).rowcount
        for words, model, rule in _rules(timedelta(0))
    }


def left_over(db: Session, late: timedelta = timedelta(days=2)) -> dict[str, int]:
    found = {
        words: db.execute(select(func.count()).select_from(model).where(rule)).scalar_one()
        for words, model, rule in _rules(late)
    }
    return {words: count for words, count in found.items() if count}
