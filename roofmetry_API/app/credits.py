"""What measurements cost a company (API-31). All of it does nothing while BILLING_ENABLED
is off.

A roof is charged when it is confirmed for the first time, another product at its first
report. Correcting is free, and so is trying: nothing has to be given back by itself.
The balance is the sum of the ledger and is stored nowhere else."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import Company, CreditEntry, CreditPrice
from app.settings import get_settings


def billing_on() -> bool:
    return get_settings().BILLING_ENABLED


def lock_credits(db: Session, company_id: uuid.UUID) -> None:
    """Whoever changes the credits of a company takes turns. Not a full lock: rows that
    only point to the company can still be added meanwhile."""
    db.execute(select(Company.id).where(Company.id == company_id).with_for_update(key_share=True))


def balance(db: Session, company_id: uuid.UUID) -> int:
    return db.execute(
        select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
            CreditEntry.company_id == company_id
        )
    ).scalar_one()


def prices(db: Session, company_id: uuid.UUID) -> dict[str, int]:
    """Agreed prices win over the list."""
    rows = db.execute(
        select(CreditPrice.product, CreditPrice.credits)
        .where((CreditPrice.company_id == company_id) | CreditPrice.company_id.is_(None))
        .order_by(CreditPrice.company_id.is_not(None))
    ).all()
    return {product: credits for product, credits in rows}


def charge_ref(project_id: uuid.UUID, product: str) -> str:
    return f"{project_id}:{product}"


def charge(
    db: Session,
    company_id: uuid.UUID,
    project_id: uuid.UUID,
    product: str,
    *,
    from_file: bool = False,
) -> None:
    """Call it for the first confirmation or the first report only. The caller commits it
    together with what was paid for. A roof from an uploaded file has the price of
    `drawing`, when there is one."""
    if not billing_on():
        return
    listed = prices(db, company_id)
    priced = "drawing" if product == "roof" and from_file and "drawing" in listed else product
    if priced not in listed:
        raise ApiError(
            409, "no_price", "This product has no price yet, so it cannot be ordered. Contact us."
        )
    cost = listed[priced]
    if cost == 0:
        return
    lock_credits(db, company_id)
    ref = charge_ref(project_id, product)
    already = db.execute(
        select(CreditEntry.id).where(
            CreditEntry.company_id == company_id,
            CreditEntry.reason == "measurement",
            CreditEntry.ref == ref,
        )
    ).scalar_one_or_none()
    if already is not None:
        return
    left = balance(db, company_id)
    if left < cost:
        raise ApiError(
            402,
            "not_enough_credits",
            f"This costs {cost} credits, and your company has {left}. Nothing was charged.",
            {"balance": left, "needed": cost},
        )
    db.add(CreditEntry(company_id=company_id, delta=-cost, reason="measurement", ref=ref))
    db.flush()
