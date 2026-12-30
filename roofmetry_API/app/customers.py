"""Customers with an account (API-28): opening one, and what then belongs to them."""

import uuid
from datetime import timedelta

from sqlalchemy import ColumnElement, delete, exists, func, select, update
from sqlalchemy.orm import Session

from app import letters
from app.models import Company, CustomerRequest, Invite, Membership, Project, User
from app.tokens import new_login_token

INVITE_DAYS = 7


def offer_account(db: Session, company: Company, email: str, by: uuid.UUID | None = None) -> None:
    """Sends the link that opens an account. Only the mailbox gets it, so whoever uses it
    has shown that the address is theirs. The caller commits."""
    db.execute(
        delete(Invite).where(
            Invite.company_id == company.id,
            Invite.role == "customer",
            func.lower(Invite.email) == email.lower(),
            Invite.accepted_at.is_(None),
        )
    )
    token, token_hash = new_login_token()
    db.add(
        Invite(
            company_id=company.id,
            email=email,
            role="customer",
            token_hash=token_hash,
            expires_at=func.now() + timedelta(days=INVITE_DAYS),
            created_by=by,
        )
    )
    letters.customer_account(db, email, company, token)


def take_over_requests(db: Session, member: Membership, email: str) -> int:
    """After the address was proved: what was sent with it belongs to the account. A project
    that somebody else sees already stays theirs. The caller commits."""
    if member.role != "customer":
        return 0
    mine = db.execute(
        update(CustomerRequest)
        .where(
            CustomerRequest.company_id == member.company_id,
            func.lower(CustomerRequest.contact_email) == email.lower(),
            CustomerRequest.customer_user_id.is_(None),
            CustomerRequest.erased_at.is_(None),
        )
        .values(customer_user_id=member.user_id)
        .returning(CustomerRequest.project_id)
        .execution_options(synchronize_session=False)
    ).scalars()
    mine = list(mine)
    db.execute(
        update(Project)
        .where(
            Project.id.in_([p for p in mine if p]),
            Project.company_id == member.company_id,
            Project.customer_user_id.is_(None),
        )
        .values(customer_user_id=member.user_id, updated_at=Project.updated_at)
        .execution_options(synchronize_session=False)
    )
    return len(mine)


def asked_for_by(user_id: uuid.UUID) -> ColumnElement[bool]:
    """Projects of the customer's own requests; the others were shared with them."""
    return exists().where(
        CustomerRequest.project_id == Project.id, CustomerRequest.customer_user_id == user_id
    )


def customer(db: Session, company_id: uuid.UUID, user_id: uuid.UUID) -> User | None:
    return db.execute(
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.company_id == company_id,
            Membership.user_id == user_id,
            Membership.role == "customer",
        )
    ).scalar_one_or_none()
