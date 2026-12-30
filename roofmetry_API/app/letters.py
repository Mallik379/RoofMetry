"""The words of every email about an account. They come from the platform, so they carry the
product name. Links hold their private part after `#`: browsers do not send that to any
server, so it never lands in a log."""

from sqlalchemy.orm import Session

from app.mail import send_email
from app.models import Company
from app.settings import get_settings


def _link(page: str, token: str) -> str:
    return f"{get_settings().APP_URL.rstrip('/')}/{page}#{token}"


def _send(
    db: Session, to: str, subject: str, *paragraphs: str, about: Company | None = None
) -> None:
    """`about`: the company it speaks of. When that is erased, the email goes too."""
    words = "\n\n".join([*paragraphs, get_settings().PRODUCT_NAME]) + "\n"
    send_email(db, to, subject, words, company_id=about.id if about else None)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def invited(db: Session, to: str, company: Company, by: str, token: str) -> None:
    name = _one_line(company.name)
    _send(
        db,
        to,
        f"{name} invites you to {get_settings().PRODUCT_NAME}",
        f"{by} invites you to work with {name}.",
        "Open this link to join. It works once, for 7 days:",
        _link("invite", token),
        "If you do not know this company, ignore this email.",
        about=company,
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


def export_ready(db: Session, to: str, company: Company, link: str) -> None:
    _send(
        db,
        to,
        "Your data is ready",
        f"The ZIP with everything {_one_line(company.name)} has stored is ready.",
        "Sign in as an owner and download it here within 7 days:",
        link,
        "It holds the details of your customers, so keep it in a safe place.",
        about=company,
    )


def company_closing(db: Session, to: str, company: Company, by: str, day: str, link: str) -> None:
    _send(
        db,
        to,
        f"{_one_line(company.name)} will be erased on {day}",
        f"{by} closed {_one_line(company.name)}. On {day} all its projects, reports, files and "
        "customers are erased. Nobody can bring them back after that.",
        "Until then an owner can keep the company or download everything here:",
        link,
        about=company,
    )


def company_kept(db: Session, to: str, company: Company, by: str) -> None:
    _send(
        db,
        to,
        f"{_one_line(company.name)} stays",
        f"{by} kept {_one_line(company.name)}. Nothing will be erased.",
        about=company,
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
        company_id=company.id,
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


def payment_asked(db: Session, to: str, company: Company, amount: str, link: str) -> None:
    _from_company(
        db,
        to,
        company,
        "your payment",
        f"Please pay {amount} for your roof measurement.",
        "Pay here. The money goes to us directly:",
        link,
        "If you do not know us, ignore this email.",
    )


def customer_paid(db: Session, to: str, company: Company, amount: str, link: str) -> None:
    _send(
        db,
        to,
        f"A customer paid {amount}",
        f"A customer paid {amount} into your account.",
        link,
        about=company,
    )


def customer_paid_twice(
    db: Session, to: str, company: Company, amount: str, provider: str, ref: str
) -> None:
    _send(
        db,
        to,
        f"A customer paid {amount} twice",
        f"A customer paid {amount} two times into your account.",
        f"Please pay the second one back at {provider}. Its number is {ref}.",
        about=company,
    )


def payment_account_gone(db: Session, to: str, company: Company, provider: str) -> None:
    _send(
        db,
        to,
        f"Your {provider} account is no longer connected",
        f"The access to your {provider} account was taken back, so your customers cannot pay "
        "with it any more.",
        "If this was not on purpose, connect it again in the settings.",
        about=company,
    )


def new_request(
    db: Session, to: str, company: Company, name: str, where: str, products: str, link: str
) -> None:
    _send(
        db,
        to,
        "New customer request",
        f"{_one_line(name)} asks for: {products}.",
        f"Place: {_one_line(where)}",
        "Open the request:",
        link,
        about=company,
    )


def form_switched_off(db: Session, to: str, company: Company, domain: str, problem: str) -> None:
    _send(
        db,
        to,
        f"The request form on {domain} was switched off",
        f"For 3 days we could not see that {domain} still belongs to you, so the request form "
        "there no longer works.",
        problem,
        "Repair it, then check the website again here:",
        f"{get_settings().APP_URL.rstrip('/')}/request-page",
        about=company,
    )
