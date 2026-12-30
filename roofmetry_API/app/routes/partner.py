"""What a partner sees: the companies they brought, how much each measured, and their
commission. No address, no customer, no project and no result: this file asks for counts
only."""

import uuid
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import letters
from app.accounts import SignedIn, is_email
from app.audit import log as log_action
from app.deps import Db, require
from app.errors import ApiError
from app.models import Commission, Company, Invite, Measurement, Project
from app.receipts import money
from app.routes.auth import too_many
from app.routes.company import one_line
from app.tokens import new_login_token

INVITE_DAYS = 7


def the_partner(db: Db, user: Annotated[SignedIn, Depends(require("partner"))]) -> SignedIn:
    """The role alone is not enough: the operator can end a partnership."""
    is_partner = db.execute(
        select(Company.is_partner).where(Company.id == user.company_id)
    ).scalar_one()
    if not is_partner:
        raise ApiError(403, "no_partner", "This partnership has ended. Ask us if that is wrong.")
    return user


Partner = Annotated[SignedIn, Depends(the_partner)]
router = APIRouter(prefix="/api/partner", tags=["partners"])


class BroughtCompany(BaseModel):
    id: uuid.UUID
    name: str
    since: date
    measurements: int
    measurements_30_days: int


class Total(BaseModel):
    state: str  # due, settled, reversed or owed_back
    currency: str
    amount_minor: int
    amount: str


class PartnerOut(BaseModel):
    share_percent: float
    companies: list[BroughtCompany]
    totals: list[Total]


class CommissionOut(BaseModel):
    day: date
    company: str | None  # null when it was closed
    amount: str
    state: str


class NewCompany(BaseModel):
    company_name: str
    owner_email: str

    @field_validator("company_name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = one_line(value)
        if not 1 <= len(value) <= 120:
            raise ValueError("needs 1 to 120 characters")
        return value

    @field_validator("owner_email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip()
        if not is_email(value):
            raise ValueError("enter an email address such as name@example.com")
        return value


def totals_of(db: Session, partner_id: uuid.UUID) -> list[Total]:
    rows = db.execute(
        select(Commission.status, Commission.currency, func.sum(Commission.amount_minor))
        .where(Commission.partner_id == partner_id)
        .group_by(Commission.status, Commission.currency)
        .order_by(Commission.currency, Commission.status)
    ).all()
    return [
        Total(state=state, currency=currency, amount_minor=amount, amount=money(currency, amount))
        for state, currency, amount in rows
    ]


@router.get("", summary="My companies and my commission")
def overview(db: Db, user: Partner) -> PartnerOut:
    # A roof that was corrected still counts once.
    counts = (
        select(
            Project.company_id,
            func.count().label("all"),
            func.count()
            .filter(Measurement.created_at > func.now() - timedelta(days=30))
            .label("recent"),
        )
        .join(Measurement, (Measurement.project_id == Project.id) & (Measurement.version == 1))
        .group_by(Project.company_id)
        .subquery()
    )
    rows = db.execute(
        select(
            Company.id,
            Company.name,
            Company.created_at,
            func.coalesce(counts.c.all, 0),
            func.coalesce(counts.c.recent, 0),
        )
        .outerjoin(counts, counts.c.company_id == Company.id)
        .where(Company.partner_id == user.company_id, Company.closed_at.is_(None))
        .order_by(Company.name, Company.id)
    ).all()
    share = db.get(Company, user.company_id).commission_bp
    return PartnerOut(
        share_percent=share / 100,
        companies=[
            BroughtCompany(
                id=i, name=n, since=s.date(), measurements=total, measurements_30_days=recent
            )
            for i, n, s, total, recent in rows
        ],
        totals=totals_of(db, user.company_id),
    )


@router.get("/commissions", summary="Each commission, newest first")
def commissions(
    db: Db, user: Partner, limit: Annotated[int, Query(ge=1, le=500)] = 100
) -> list[CommissionOut]:
    rows = db.execute(
        select(Commission, Company.name)
        .outerjoin(Company, Company.id == Commission.company_id)
        .where(Commission.partner_id == user.company_id)
        .order_by(Commission.created_at.desc())
        .limit(limit)
    ).all()
    return [
        CommissionOut(
            day=c.created_at.date(),
            company=name,
            amount=money(c.currency, c.amount_minor),
            state=c.status,
        )
        for c, name in rows
    ]


@router.post("/companies", status_code=201, summary="Add a company. Its owner gets an invite")
def add_company(body: NewCompany, request: Request, db: Db, user: Partner) -> BroughtCompany:
    wait = request.app.state.guard.brought.take(str(user.company_id))
    if wait:
        raise too_many(wait)
    partner = db.get(Company, user.company_id)
    company = Company(name=body.company_name, partner_id=partner.id)
    db.add(company)
    db.flush()
    token, token_hash = new_login_token()
    db.add(
        Invite(
            company_id=company.id,
            email=body.owner_email,
            role="owner",
            token_hash=token_hash,
            expires_at=func.now() + timedelta(days=INVITE_DAYS),
        )
    )
    letters.invited(db, body.owner_email, company.name, partner.name, token)
    log_action(db, user, "company_brought", company.name)
    db.commit()
    db.refresh(company)
    return BroughtCompany(
        id=company.id,
        name=company.name,
        since=company.created_at.date(),
        measurements=0,
        measurements_30_days=0,
    )
