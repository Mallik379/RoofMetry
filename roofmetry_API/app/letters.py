"""The words of every email about an account. They come from the platform, so they carry the
product name. Links hold their private part after `#`: browsers do not send that to any
server, so it never lands in a log."""

from sqlalchemy.orm import Session

from app.mail import send_email
from app.settings import get_settings


def _link(page: str, token: str) -> str:
    return f"{get_settings().APP_URL.rstrip('/')}/{page}#{token}"


def _send(db: Session, to: str, subject: str, *paragraphs: str) -> None:
    send_email(db, to, subject, "\n\n".join([*paragraphs, get_settings().PRODUCT_NAME]) + "\n")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def invited(db: Session, to: str, company: str, by: str, token: str) -> None:
    company = _one_line(company)
    _send(
        db,
        to,
        f"{company} invites you to {get_settings().PRODUCT_NAME}",
        f"{by} invites you to work with {company}.",
        "Open this link to join. It works once, for 7 days:",
        _link("invite", token),
        "If you do not know this company, ignore this email.",
    )


def forgotten_password(db: Session, to: str, token: str) -> None:
    _send(
        db,
        to,
        "Choose a new password",
        "Somebody, hopefully you, asked for a new password for this account.",
        "Open this link to choose one. It works once, for 30 minutes:",
        _link("new-password", token),
        "If it was not you, ignore this email. Your password stays as it is.",
    )


def account_changed(db: Session, to: str, what: str) -> None:
    _send(
        db,
        to,
        what,
        f"{what} on {get_settings().PRODUCT_NAME}.",
        "If this was not you, choose a new password at once with "
        '"Forgot your password?" on the sign-in page.',
    )
