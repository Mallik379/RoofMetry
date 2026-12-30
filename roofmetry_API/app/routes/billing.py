"""Credits, movements and receipts of a company, for owners."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel
from sqlalchemy import select

from app.credits import balance, billing_on, prices
from app.deps import Db, Owner
from app.errors import ApiError
from app.models import Company, CreditEntry, Payment, Project
from app.receipts import Receipt, money, receipt_pdf
from app.settings import get_settings

router = APIRouter(prefix="/api/billing", tags=["billing"])


class BillingOut(BaseModel):
    # Off: everything is free, and no screen speaks of credits.
    enabled: bool
    balance: int = 0
    prices: dict[str, int] = {}


class EntryOut(BaseModel):
    id: int
    delta: int
    reason: str  # purchase, measurement, returned, refund or grant
    created_at: datetime
    product: str | None = None
    project_id: uuid.UUID | None = None  # null when the project was deleted
    project_name: str | None = None


class EntryPage(BaseModel):
    entries: list[EntryOut]
    next_before: int | None


class ReceiptOut(BaseModel):
    payment_id: uuid.UUID
    number: int
    paid_at: datetime
    credits: int
    amount: str
    refunded: bool


def must_be_on() -> None:
    if not billing_on():
        raise ApiError(404, "billing_off", "Billing is switched off. Everything is free.")


@router.get("", summary="Balance and prices")
def billing(db: Db, user: Owner) -> BillingOut:
    if not billing_on():
        return BillingOut(enabled=False)
    return BillingOut(
        enabled=True, balance=balance(db, user.company_id), prices=prices(db, user.company_id)
    )


@router.get("/entries", summary="Every movement of credits, newest first")
def entries(
    db: Db,
    user: Owner,
    before: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EntryPage:
    must_be_on()
    question = select(CreditEntry).where(CreditEntry.company_id == user.company_id)
    if before:
        question = question.where(CreditEntry.id < before)
    rows = list(db.execute(question.order_by(CreditEntry.id.desc()).limit(limit + 1)).scalars())
    more, rows = len(rows) > limit, rows[:limit]
    about = {}
    for row in rows:
        if row.reason in ("measurement", "returned"):
            project_id, _, product = row.ref.partition(":")
            about[row.id] = (uuid.UUID(project_id), product)
    found = db.execute(
        select(Project.id, Project.name).where(
            Project.id.in_({p for p, _ in about.values()}),
            Project.company_id == user.company_id,
        )
    )
    names = {project_id: name for project_id, name in found}
    out = []
    for row in rows:
        project_id, product = about.get(row.id, (None, None))
        out.append(
            EntryOut(
                id=row.id,
                delta=row.delta,
                reason=row.reason,
                created_at=row.created_at,
                product=product,
                project_id=project_id if project_id in names else None,
                project_name=names.get(project_id),
            )
        )
    return EntryPage(entries=out, next_before=rows[-1].id if more else None)


def _paid(user_company: uuid.UUID):
    return select(Payment).where(
        Payment.company_id == user_company,
        Payment.kind == "platform",
        Payment.receipt_no.is_not(None),
    )


@router.get("/receipts", summary="Receipts, newest first")
def receipts(db: Db, user: Owner) -> list[ReceiptOut]:
    must_be_on()
    rows = db.execute(_paid(user.company_id).order_by(Payment.receipt_no.desc()).limit(500))
    return [
        ReceiptOut(
            payment_id=p.id,
            number=p.receipt_no,
            paid_at=p.paid_at,
            credits=p.credits,
            amount=money(p.currency, p.amount_minor),
            refunded=p.status == "refunded",
        )
        for p in rows.scalars()
    ]


@router.get("/receipts/{payment_id}", summary="A receipt as PDF", response_class=Response)
def receipt(payment_id: uuid.UUID, db: Db, user: Owner) -> Response:
    must_be_on()
    row = db.execute(_paid(user.company_id).where(Payment.id == payment_id)).scalar_one_or_none()
    if row is None:
        raise ApiError(404, "receipt_not_found", "This receipt does not exist.")
    settings = get_settings()
    data = receipt_pdf(
        Receipt(
            product_name=settings.PRODUCT_NAME,
            seller=settings.SELLER,
            buyer=db.get(Company, user.company_id).name,
            number=row.receipt_no,
            paid_on=row.paid_at.date(),
            what=f"{row.credits:,} credits",
            currency=row.currency,
            amount_minor=row.amount_minor,
            provider=row.provider,
            provider_ref=row.provider_ref or "",
            refunded=row.status == "refunded",
        )
    )
    headers = {
        "Content-Disposition": f'attachment; filename="Receipt {row.receipt_no}.pdf"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    return Response(data, media_type="application/pdf", headers=headers)
