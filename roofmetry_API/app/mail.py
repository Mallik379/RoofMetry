"""Sending email. `send_email` stores the message in the same transaction as the change it
belongs to; the worker sends it afterwards. So no change is stored without its email, and no
email goes out for a change that was not stored."""

import logging
import smtplib
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Email
from app.settings import Settings
from app.sources.http import secure

log = logging.getLogger(__name__)

TIMEOUT_S = 20
# How long to wait after each failed attempt. After the last one the email has failed.
PAUSES = tuple(timedelta(minutes=m) for m in (1, 5, 30, 120, 720))
# While one worker sends, the others leave the email alone for this long.
LEASE = timedelta(minutes=5)


def send_email(
    db: Session,
    to: str,
    subject: str,
    body: str,
    *,
    from_name: str = "",
    reply_to: str = "",
    company_id: uuid.UUID | None = None,
) -> None:
    """The caller commits. Without `from_name` it comes from the product itself."""
    subject = " ".join(subject.split())[:200]
    db.add(
        Email(
            to_email=to,
            subject=subject,
            body=body,
            from_name=from_name,
            reply_to=reply_to,
            company_id=company_id,
        )
    )


class Refused(Exception):
    """The mail server says no for good, for example because the address does not exist."""


Sender = Callable[[EmailMessage], None]


def smtp_sender(settings: Settings) -> Sender:
    def send(message: EmailMessage) -> None:
        kind = smtplib.SMTP_SSL if settings.SMTP_SECURITY == "tls" else smtplib.SMTP
        safe = secure()  # not the default one: see there
        more = {"context": safe} if settings.SMTP_SECURITY == "tls" else {}
        with kind(settings.SMTP_HOST, settings.SMTP_PORT, timeout=TIMEOUT_S, **more) as server:
            if settings.SMTP_SECURITY == "starttls":
                server.starttls(context=safe)
            if settings.SMTP_USER:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD.get_secret_value())
            try:
                server.send_message(message)
            except smtplib.SMTPRecipientsRefused as error:
                if all(code >= 500 for code, _ in error.recipients.values()):
                    raise Refused("the mail server does not accept this address") from None
                raise

    return send


def folder_sender(folder: Path) -> Sender:
    """For development: every email becomes a file that a mail program can open."""

    def send(message: EmailMessage) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        name = message["Message-ID"].strip("<>").split("@")[0]
        (folder / f"{datetime.now():%Y%m%d-%H%M%S}-{name}.eml").write_bytes(bytes(message))

    return send


def sender_from(settings: Settings) -> Sender | None:
    """None: emails wait in the queue until SMTP is set up."""
    if settings.SMTP_HOST:
        if not settings.SMTP_FROM:
            raise RuntimeError("SMTP_FROM is missing: the address that emails come from.")
        return smtp_sender(settings)
    if settings.ENVIRONMENT == "development":
        return folder_sender(settings.STORAGE_DIR / "mail")
    log.warning("SMTP_HOST is not set: emails wait and are not sent")
    return None


class Mailer:
    def __init__(self, sessions: sessionmaker, send: Sender, settings: Settings) -> None:
        self.sessions = sessions
        self.send = send
        self.name = settings.PRODUCT_NAME
        self.address = settings.SMTP_FROM or "no-reply@localhost"

    def work_one(self) -> bool:
        """Send the next email. False when none is due."""
        with self.sessions() as db:
            row = db.execute(
                select(Email)
                .where(Email.status == "queued", Email.run_after <= func.now())
                .order_by(Email.run_after)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if row is None:
                return False
            row.attempts += 1
            row.run_after = func.now() + LEASE
            db.commit()
            message, email_id, attempt = self._message(row), row.id, row.attempts
        try:
            self.send(message)
        except Refused as error:
            self._done(email_id, attempt, "failed", str(error))
        except Exception as error:  # noqa: BLE001 - whatever it is, try again later
            # Only the kind of error: its text may name the person.
            reason = type(error).__name__
            log.warning("email %s was not sent (attempt %s): %s", email_id, attempt, reason)
            again = attempt <= len(PAUSES)
            self._done(email_id, attempt, "queued" if again else "failed", reason)
        else:
            self._done(email_id, attempt, "sent", None)
        return True

    def _message(self, row: Email) -> EmailMessage:
        message = EmailMessage()
        message["From"] = formataddr((row.from_name or self.name, self.address))
        if row.reply_to:
            message["Reply-To"] = row.reply_to
        message["To"] = row.to_email
        message["Subject"] = row.subject
        message["Date"] = format_datetime(row.created_at)
        # The same at every attempt, so a mail program shows a repeated email once.
        host = self.address.rsplit("@", 1)[-1]
        message["Message-ID"] = f"<{row.id}@{host}>"
        message["Auto-Submitted"] = "auto-generated"
        message.set_content(row.body)
        return message

    def _done(self, email_id: uuid.UUID, attempt: int, status: str, reason: str | None) -> None:
        with self.sessions() as db:
            row = db.get(Email, email_id, with_for_update=True)
            if row is None or row.attempts != attempt:
                return  # another worker took it over
            row.status, row.last_error = status, reason
            if status == "queued":
                row.run_after = func.now() + PAUSES[attempt - 1]
            else:
                row.body = ""  # it may hold a private link
            db.commit()
