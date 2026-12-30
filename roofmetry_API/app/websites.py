"""Request pages and websites of companies (API-26): their names, and the proof of a domain."""

import logging
import re
import secrets
import unicodedata
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app import letters
from app.customer_requests import who_is_told
from app.errors import ApiError
from app.models import Company, Website
from app.outside import NoAnswer, NotAllowed, Outside

log = logging.getLogger(__name__)

PROOF_PATH = "/.well-known/roof-verify.txt"
EVERY = timedelta(days=1)
MOST_FAILED_DAYS = 3
OFFERED_AT_FIRST = ["roof", "drawing"]


def new_website(db: Session, company_id: uuid.UUID, **more) -> Website:
    """What it offers is the same everywhere in a company."""
    other = db.execute(
        select(Website).where(Website.company_id == company_id).limit(1)
    ).scalar_one_or_none()
    return Website(
        company_id=company_id,
        public_key="pk_" + secrets.token_hex(16),
        verify_token=secrets.token_urlsafe(32),
        products=other.products if other else OFFERED_AT_FIRST,
        auto_prepare=bool(other and other.auto_prepare),
        **more,
    )


# --- the page of a company ----------------------------------------------------------------

SLUG = re.compile(r"[a-z0-9][a-z0-9-]{2,59}")


def slug_from(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:50].strip("-")
    return slug if len(slug) >= 3 else f"page-{slug}".strip("-")


def page_of(db: Session, company: Company) -> Website:
    """The request page; made at the first look. The caller has locked the company."""
    question = (
        select(Website)
        .where(Website.company_id == company.id, Website.kind == "page")
        .order_by(Website.created_at, Website.id)
    )
    page = db.execute(question).scalars().first()
    first = slug_from(company.name)
    for n in range(20):
        if page is not None:
            return page
        # Whoever comes later gets a name nobody can guess the next one of.
        slug = first if n == 0 else f"{first}-{secrets.token_hex(2)}"
        try:
            with db.begin_nested():
                page = new_website(db, company.id, kind="page", slug=slug)
                db.add(page)
        except IntegrityError:
            page = None
    raise RuntimeError("no free name for a request page")


# --- domains --------------------------------------------------------------------------------

_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
DOMAIN = re.compile(rf"({_LABEL}\.)+(?!\d+$){_LABEL}")


def domain_from(typed: str) -> str | None:
    """`https://www.Example.com/contact` is `example.com`. None when it is not a domain."""
    text = typed.strip().lower()
    text = re.sub(r"^https?://", "", text)
    text = re.split(r"[/?#]", text)[0].removeprefix("www.").rstrip(".")
    try:
        text = text.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return text if len(text) <= 253 and DOMAIN.fullmatch(text) else None


def problem_with(outside: Outside, domain: str, token: str) -> str | None:
    """What is missing to prove the domain, as a sentence. None: it is proved."""
    file = PROOF_PATH.rsplit("/", 1)[1]
    try:
        answer = outside.ask(f"https://{domain}{PROOF_PATH}", redirects=3)
    except (NoAnswer, NotAllowed) as error:
        return str(error)
    if answer.status in (404, 410):
        return f"The file {file} was not found in the folder .well-known on {domain}."
    if answer.status != 200:
        return f"{domain} did not show the file {file}. It answered with {answer.status}."
    lines = answer.body.decode("utf-8-sig", "replace").splitlines()
    if token not in (line.strip() for line in lines):
        return f"The file {file} on {domain} does not hold the right line. Put the new one there."
    return None


def note_check(db: Session, site: Website, problem: str | None) -> None:
    """After a check that somebody asked for. Raises IntegrityError when another company
    has proved this domain."""
    site.checked_at = func.now()
    site.problem = problem or ""
    if problem is None:
        site.verified_at = site.verified_at or func.now()
        site.failed_checks = 0
        site.disabled = False
    db.flush()


class WebsiteChecks:
    """Looks at every proved domain once a day. A side job of the worker."""

    def __init__(self, sessions: sessionmaker, outside: Outside) -> None:
        self.sessions, self.outside = sessions, outside

    def work_one(self) -> bool:
        with self.sessions() as db:
            site = db.execute(
                select(Website)
                .where(
                    Website.kind == "site",
                    Website.verified_at.is_not(None),
                    ~Website.disabled,
                    Website.checked_at <= func.now() - EVERY,
                )
                .order_by(Website.checked_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if site is None:
                return False
            site_id, domain, token = site.id, site.domain, site.verify_token
            site.checked_at = func.now()  # nobody else takes it meanwhile
            db.commit()
        problem = problem_with(self.outside, domain, token)
        with self.sessions() as db:
            site = db.get(Website, site_id, with_for_update=True)
            if site is None:
                return True
            site.problem = problem or ""
            site.failed_checks = site.failed_checks + 1 if problem else 0
            if site.failed_checks >= MOST_FAILED_DAYS and not site.disabled:
                site.disabled = True
                log.info("the form of website %s was switched off", site_id)
                company = db.get(Company, site.company_id)
                for to in who_is_told(db, company):
                    letters.form_switched_off(db, to, company, domain, problem)
            db.commit()
        return True


def lock_company(db: Session, company_id: uuid.UUID) -> Company:
    return db.execute(
        select(Company).where(Company.id == company_id).with_for_update()
    ).scalar_one()


def not_found() -> ApiError:
    return ApiError(404, "website_not_found", "This website is not in the list.")
