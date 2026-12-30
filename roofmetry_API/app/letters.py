"""The words of every email about an account. They come from the platform, so they carry the
product name. Links hold their private part after `#`: browsers do not send that to any
server, so it never lands in a log."""

from sqlalchemy.orm import Session

from app.mail import send_email
from app.models import Company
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


# --- to and about customers ---------------------------------------------------------------
# These come from the company the customer chose, so they carry its name and not ours.
# Nothing a visitor typed stands in them: anybody can enter somebody else's address.


def _from_company(db: Session, to: str, company: Company, subject: str, *lines: str) -> None:
    name = _one_line(company.name)
    end = "\n".join(x for x in (name, _one_line(company.contact)) if x)
    send_email(
        db,
        to,
        f"{name}: {subject}",
        "\n\n".join([*lines, end]) + "\n",
        from_name=name,
        reply_to=company.notify_email,
    )


_ANYBODY = "Whoever has this link can see the request, so only pass it on to people you trust."


def request_received(db: Session, to: str, company: Company, products: str, link: str) -> None:
    _from_company(
        db,
        to,
        company,
        "we received your request",
        f"Thank you. We received your request for: {products}.",
        "Here you can see where it stands:",
        link,
        _ANYBODY,
        "If you did not ask for this, ignore this email.",
    )


def request_done(db: Session, to: str, company: Company, products: str, link: str) -> None:
    _from_company(
        db,
        to,
        company,
        "your measurement is ready",
        f"Your measurement is ready: {products}.",
        "Open it here:",
        link,
        _ANYBODY,
    )


def customer_account(db: Session, to: str, company: Company, token: str) -> None:
    _from_company(
        db,
        to,
        company,
        "open your account",
        "With an account you see all your requests in one place.",
        "Open this link to choose a password. It works once, for 7 days:",
        _link("invite", token),
        "If you did not ask for this, ignore this email.",
    )


def new_request(db: Session, to: str, name: str, where: str, products: str, link: str) -> None:
    _send(
        db,
        to,
        "New customer request",
        f"{_one_line(name)} asks for: {products}.",
        f"Place: {_one_line(where)}",
        "Open the request:",
        link,
    )


def form_switched_off(db: Session, to: str, domain: str, problem: str) -> None:
    _send(
        db,
        to,
        f"The request form on {domain} was switched off",
        f"For 3 days we could not see that {domain} still belongs to you, so the request form "
        "there no longer works.",
        problem,
        "Repair it, then check the website again here:",
        f"{get_settings().APP_URL.rstrip('/')}/request-page",
    )
