"""Erasing for good (API-36): one project with everything about its customer, or a company.

What stays is only what the books need: payments, the credits they gave and took, and the name
of the company on its receipts. The files are noted in the same transaction as the rows, so
none is forgotten when the disk or the program fails right after."""

import logging
import uuid
from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy import Text, cast, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.audit import log_automatic
from app.customer_requests import follow_token
from app.models import (
    AuditEntry,
    Base,
    BuildingGroup,
    Commission,
    Company,
    CustomerRequest,
    Email,
    Export,
    FileDeletion,
    IdempotencyKey,
    Invite,
    Location,
    LoginSession,
    Membership,
    Payment,
    Project,
    Report,
    User,
    WebhookDelivery,
    WebhookEndpoint,
)
from app.storage import LocalStorage

log = logging.getLogger(__name__)

# The worker may be writing photos of the project right now. It stops by itself; the files
# it still wrote go with a second look.
SECOND_LOOK = timedelta(minutes=15)


# --- files ------------------------------------------------------------------------------------


def _note_files(db: Session, keys: Iterable[str], again: bool = False) -> None:
    late = func.now() + (SECOND_LOOK if again else timedelta(0))
    for key in keys:
        new = insert(FileDeletion).values(storage_key=key, run_after=late)
        db.execute(
            new.on_conflict_do_update(
                index_elements=["storage_key"], set_={"run_after": new.excluded.run_after}
            )
        )


def delete_files(db: Session, storage: LocalStorage, keys: Iterable[str]) -> None:
    """Right after the commit. What fails here is tried again by the worker."""
    for key in keys:
        try:
            storage.delete(key)
        except OSError:
            log.exception("erased files could not be deleted; the worker tries again")
            continue
        db.execute(
            delete(FileDeletion).where(
                FileDeletion.storage_key == key, FileDeletion.run_after <= func.now()
            )
        )
    db.commit()


# --- a request and a person --------------------------------------------------------------------


def erase_request(db: Session, company: Company, row: CustomerRequest) -> list[str]:
    """An empty row stays for the count. Returns the folders to delete."""
    # The emails about it hold the same details. Each has one of the two links in it.
    db.execute(
        delete(Email).where(
            Email.body.contains(follow_token(row.id)) | Email.body.contains(f"/requests/{row.id}")
        )
    )
    # Sent emails have no text any more, but still an address and the name of the company.
    db.execute(
        delete(Email).where(
            func.lower(Email.to_email) == row.contact_email.lower(),
            (Email.company_id == company.id) | (Email.from_name == " ".join(company.name.split())),
        )
    )
    db.execute(
        delete(Invite).where(
            Invite.company_id == company.id,
            Invite.role == "customer",
            func.lower(Invite.email) == row.contact_email.lower(),
        )
    )
    folders = [f"requests/{row.id}"] if row.upload_key else []
    row.address = row.note = row.contact_name = row.contact_email = row.contact_phone = ""
    row.lon = row.lat = row.building = row.building_id = None
    row.upload_key = row.upload_name = row.customer_user_id = None
    row.erased_at = func.now()
    return folders


def _erase_person(db: Session, company: Company, email: str) -> None:
    """A customer nothing here is about any more: their account in this company, and their
    address in the log of actions. Somebody of the team stays."""
    person = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()
    member = db.get(Membership, (company.id, person.id)) if person else None
    if member is not None and member.role != "customer":
        return
    of_person = [func.lower(CustomerRequest.contact_email) == email]
    if person is not None:
        of_person.append(CustomerRequest.customer_user_id == person.id)
        if db.execute(
            select(Project.id).where(
                Project.company_id == company.id, Project.customer_user_id == person.id
            )
        ).first():
            return
    if db.execute(
        select(CustomerRequest.id).where(CustomerRequest.company_id == company.id, or_(*of_person))
    ).first():
        return
    db.execute(
        delete(Invite).where(Invite.company_id == company.id, func.lower(Invite.email) == email)
    )
    if member is not None:
        db.execute(
            delete(LoginSession).where(
                LoginSession.company_id == company.id, LoginSession.user_id == person.id
            )
        )
        db.delete(member)
        db.flush()
    if person is not None:
        _erase_accounts(db, [person.id])
    mine = AuditEntry.company_id == company.id
    db.execute(
        update(AuditEntry)
        .where(mine, func.lower(AuditEntry.actor) == email)
        .values(actor="customer")
    )
    db.execute(
        update(AuditEntry)
        .where(
            mine,
            (func.lower(AuditEntry.target) == email)
            | func.lower(cast(AuditEntry.detail, Text)).contains(email, autoescape=True),
        )
        .values(target="", detail={})
    )


def _erase_accounts(db: Session, people: list[uuid.UUID]) -> None:
    """Those who are in no company any more, with the emails to them."""
    alone = (
        User.id.in_(people)
        & User.platform_role.is_(None)
        & ~exists().where(Membership.user_id == User.id)
    )
    addresses = list(db.execute(select(func.lower(User.email)).where(alone)).scalars())
    db.execute(delete(Email).where(func.lower(Email.to_email).in_(addresses)))
    db.execute(delete(User).where(alone))


# --- a project ------------------------------------------------------------------------------------


def erase_project(db: Session, project_id: uuid.UUID, actor: str) -> list[str]:
    """Everything about one roof and, when nothing else is, about its customer. The caller
    commits, and then calls `delete_files` with the answer."""
    requests = list(
        db.execute(
            select(CustomerRequest)
            .where(CustomerRequest.project_id == project_id)
            .order_by(CustomerRequest.id)
            .with_for_update()
        ).scalars()
    )
    project = db.execute(
        select(Project).where(Project.id == project_id).with_for_update()
    ).scalar_one_or_none()
    if project is None:
        return []
    company = db.get(Company, project.company_id)
    ids = [str(project_id), *(str(r.id) for r in requests)]
    people = {r.contact_email.lower() for r in requests if r.contact_email}
    accounts = {project.customer_user_id, *(r.customer_user_id for r in requests)} - {None}
    people |= set(db.execute(select(func.lower(User.email)).where(User.id.in_(accounts))).scalars())
    preparing = db.execute(
        select(Location.prep_status).where(Location.project_id == project_id)
    ).scalar_one_or_none() in ("queued", "running")

    folders = [str(project_id)]
    for request in requests:
        folders += erase_request(db, company, request)
    # A payment link for it leads nowhere any more. What was paid stays for the books.
    of_it = (Payment.project_id == project_id) | Payment.request_id.in_([r.id for r in requests])
    db.execute(
        update(Payment)
        .where(of_it, Payment.kind == "customer", Payment.status == "pending")
        .values(status="failed")
    )
    group_id = project.group_id
    db.flush()
    db.execute(delete(Project).where(Project.id == project_id))
    if group_id is not None:
        folders += _leave_group(db, group_id, ids)
    folders += _erase_traces(db, company, ids)
    for email in sorted(people):
        _erase_person(db, company, email)
    log_automatic(db, company.id, actor, "project_erased")
    _note_files(db, folders)
    if preparing:
        _note_files(db, [str(project_id)], again=True)
    db.flush()
    return folders


def _leave_group(db: Session, group_id: uuid.UUID, ids: list[str]) -> list[str]:
    """The reports of the group show the building. They can be made again without it."""
    db.execute(delete(Report).where(Report.group_id == group_id))
    if db.execute(select(Project.id).where(Project.group_id == group_id)).first() is None:
        db.execute(delete(BuildingGroup).where(BuildingGroup.id == group_id))
        ids.append(str(group_id))
    return [f"groups/{group_id}"]


def _erase_traces(db: Session, company: Company, ids: list[str]) -> list[str]:
    """Where these ids stand in tables that do not point to the project."""

    def names_one(column):
        return or_(*(cast(column, Text).contains(i) for i in ids))

    db.execute(
        delete(WebhookDelivery).where(
            WebhookDelivery.endpoint_id.in_(
                select(WebhookEndpoint.id).where(WebhookEndpoint.company_id == company.id)
            ),
            names_one(WebhookDelivery.payload),
        )
    )
    db.execute(
        delete(IdempotencyKey).where(
            IdempotencyKey.company_id == company.id, names_one(IdempotencyKey.response)
        )
    )
    # Sent emails are only a list of addresses by now. Who got a payment link stands nowhere
    # else, so all of them go.
    db.execute(delete(Email).where(Email.company_id == company.id, Email.status != "queued"))
    db.execute(delete(Email).where(names_one(Email.body)))
    db.execute(
        update(AuditEntry)
        .where(
            AuditEntry.company_id == company.id,
            names_one(AuditEntry.detail) | AuditEntry.target.in_(ids),
        )
        .values(target="", detail={})
    )
    # A ZIP with all data holds this project too.
    old = db.execute(
        delete(Export).where(Export.company_id == company.id).returning(Export.id)
    ).scalars()
    return [export_key(company.id, i) for i in old]


def export_key(company_id: uuid.UUID, export_id: uuid.UUID) -> str:
    return f"exports/{company_id}/{export_id}.zip"


# --- a company ----------------------------------------------------------------------------------------


# What the books need. Everything else that belongs to a company goes, also a table that is
# added later.
BOOKS = {"payments", "credit_ledger", "commissions"}


def erase_company(db: Session, company: Company) -> None:
    """The caller holds the lock of the row, and commits. The worker deletes the files."""
    this = company.id
    people = list(
        db.execute(select(Membership.user_id).where(Membership.company_id == this)).scalars()
    )

    def folders(model, prefix: str) -> list[str]:
        found = db.execute(select(model.id).where(model.company_id == this)).scalars()
        return [f"{prefix}{i}" for i in found]

    _note_files(
        db,
        [
            *folders(CustomerRequest, "requests/"),
            *folders(BuildingGroup, "groups/"),
            f"companies/{this}",
            f"exports/{this}",
        ],
    )
    _note_files(db, folders(Project, ""), again=True)

    paid = (Payment.kind == "platform") & Payment.status.in_(("paid", "refunded"))
    db.execute(delete(Payment).where(Payment.company_id == this, ~paid))
    for table in reversed(Base.metadata.sorted_tables):
        if "company_id" in table.c and table.name not in BOOKS:
            db.execute(delete(table).where(table.c.company_id == this))
    _erase_accounts(db, people)

    db.flush()
    db.expire_all()
    booked = select(Payment.id).where(Payment.company_id == this)
    shared = select(Commission.payment_id).where(Commission.partner_id == this)
    if db.execute(booked).first() is None and db.execute(shared).first() is None:
        db.execute(delete(Company).where(Company.id == this))
    else:
        # The name stands on receipts. Nothing else of the company is left.
        db.execute(update(Company).where(Company.partner_id == this).values(partner_id=None))
        db.execute(
            update(Company)
            .where(Company.id == this)
            .values(
                contact="", notify_email="", logo_key=None, materials={},
                brand_colour="#1b1d1a", customer_reports=False, customer_payment=False,
                auto_confirm=False, is_partner=False, commission_bp=0, partner_id=None,
                retention_days=None, closing_at=None, closed_at=func.now(),
            )
        )  # fmt: skip
    log_automatic(db, None, "automatic", "company_erased")
