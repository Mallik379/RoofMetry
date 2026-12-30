"""Payments of a company's customers. Filled by API-33."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CustomerRequest, Payment


def customer_paid(db: Session, payment: Payment) -> None:
    if payment.request_id is None:
        return
    row = db.execute(
        select(CustomerRequest).where(CustomerRequest.id == payment.request_id).with_for_update()
    ).scalar_one_or_none()
    if row is not None and row.company_id == payment.company_id and row.paid_at is None:
        row.paid_at = func.now()


def customer_refunded(db: Session, payment: Payment) -> None:
    """The request keeps its state: a person of the company decides what happens now."""
