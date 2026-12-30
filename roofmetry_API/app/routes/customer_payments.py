"""Customers paying a company: its connected account, payment links, and the payment page."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import letters
from app.accounts import is_email
from app.audit import log as log_action
from app.customer_requests import follow_url, request_of
from app.deps import Db, Owner
from app.errors import ApiError
from app.models import Company, CustomerRequest, Payment, PaymentAccount, Project
from app.payments import Order, ProviderDown
from app.payments.customers import (
    account_for,
    ask_for_request,
    connect_state,
    pay_url,
    payment_of,
    state_fits,
    what_for,
)
from app.projects import get_project
from app.receipts import money
from app.routes.auth import place_in, too_many
from app.routes.payments import PayAt, Providers, no_answer
from app.settings import get_settings

router = APIRouter(prefix="/api", tags=["customer payments"])
visitors = APIRouter(prefix="/api/public", tags=["for customers"])

Token = Annotated[str, Body(embed=True, max_length=200)]


# --- the account of the company -------------------------------------------------------------


class AccountOut(BaseModel):
    provider: str
    account: str


class AccountsOut(BaseModel):
    accounts: list[AccountOut]
    # Those a company can connect by itself. Others are set by the operator.
    can_connect: list[str]


class Connected(BaseModel):
    code: str = Field(max_length=500, repr=False)
    state: str = Field(max_length=500, repr=False)


def _accounts(db: Session, company_id: uuid.UUID, providers) -> AccountsOut:
    rows = db.execute(
        select(PaymentAccount)
        .where(PaymentAccount.company_id == company_id)
        .order_by(PaymentAccount.provider)
    ).scalars()
    return AccountsOut(
        accounts=[AccountOut(provider=a.provider, account=a.account_ref) for a in rows],
        can_connect=[n for n, p in providers.items() if p.can_connect],
    )


@router.get("/payment-accounts", summary="Where customers pay")
def accounts(db: Db, user: Owner, providers: Providers) -> AccountsOut:
    return _accounts(db, user.company_id, providers)


def _back() -> str:
    return f"{get_settings().APP_URL.rstrip('/')}/settings/billing/connected"


def _stripe(providers):
    if "stripe" not in providers or not providers["stripe"].can_connect:
        raise ApiError(409, "not_set_up", "Connecting an account is not set up.")
    return providers["stripe"]


@router.post("/payment-accounts/stripe/start", summary="Connect the company's Stripe account")
def start_connecting(user: Owner, providers: Providers) -> PayAt:
    state = connect_state(user.company_id, user.id)
    return PayAt(url=_stripe(providers).connect_url(state, _back()))


@router.post("/payment-accounts/stripe", summary="After coming back from Stripe")
def finish_connecting(body: Connected, db: Db, user: Owner, providers: Providers) -> AccountsOut:
    stripe = _stripe(providers)
    if not state_fits(body.state, user.company_id, user.id):
        raise ApiError(409, "start_again", "This took too long or was started by somebody else.")
    try:
        ref = stripe.connected(body.code)
    except ProviderDown as error:
        raise no_answer(error) from None
    db.execute(select(Company.id).where(Company.id == user.company_id).with_for_update())
    taken = db.execute(
        select(PaymentAccount).where(
            PaymentAccount.provider == "stripe", PaymentAccount.account_ref == ref
        )
    ).scalar_one_or_none()
    if taken is not None and taken.company_id != user.company_id:
        db.rollback()
        raise ApiError(409, "account_taken", "Another company uses this account already.")
    row = db.get(PaymentAccount, (user.company_id, "stripe"))
    if row is None:
        row = PaymentAccount(company_id=user.company_id, provider="stripe")
        db.add(row)
    row.account_ref = ref
    log_action(db, user, "payment_account_changed", "stripe", account=ref)
    db.commit()
    return _accounts(db, user.company_id, providers)


@router.delete("/payment-accounts/{provider}", summary="Stop using an account")
def disconnect(
    provider: Literal["stripe", "razorpay"], db: Db, user: Owner, providers: Providers
) -> AccountsOut:
    company = db.execute(
        select(Company).where(Company.id == user.company_id).with_for_update()
    ).scalar_one()
    rows = list(
        db.execute(select(PaymentAccount).where(PaymentAccount.company_id == company.id)).scalars()
    )
    row = next((a for a in rows if a.provider == provider), None)
    if row is None:
        raise ApiError(404, "account_not_found", "This account is not connected.")
    if company.customer_payment and len(rows) == 1:
        raise ApiError(
            409, "still_needed", 'Switch off "Customers pay first" before you remove the account.'
        )
    log_action(db, user, "payment_account_changed", provider, account="none")
    db.delete(row)
    db.commit()
    if provider in providers and providers[provider].can_connect:
        try:
            providers[provider].disconnect(row.account_ref)
        except ProviderDown as error:
            no_answer(error)  # logged; the company can also end it in its account
    return _accounts(db, user.company_id, providers)


# --- payments, for the owner --------------------------------------------------------------------


class CustomerPayment(BaseModel):
    id: uuid.UUID
    status: str  # pending, paid, failed (withdrawn) or refunded
    amount: str
    provider: str
    provider_ref: str | None
    created_at: datetime
    paid_at: datetime | None
    request_id: uuid.UUID | None
    project_id: uuid.UUID | None
    link: str | None  # for the customer, while it can be paid


class AskFor(BaseModel):
    amount_minor: int = Field(strict=True, gt=0, le=100_000_000)
    currency: Literal["USD", "CAD", "EUR", "GBP", "AUD", "INR"]
    # Who gets the link by email. Without it, only the answer holds the link.
    email: str = Field(default="", max_length=254)


def _shown(row: Payment) -> CustomerPayment:
    link = None
    if row.status == "pending":
        link = follow_url(row.request_id) if row.request_id else pay_url(row.id)
    return CustomerPayment(
        id=row.id,
        status=row.status,
        amount=money(row.currency, row.amount_minor),
        provider=row.provider,
        provider_ref=row.provider_ref if row.status in ("paid", "refunded") else None,
        created_at=row.created_at,
        paid_at=row.paid_at,
        request_id=row.request_id,
        project_id=row.project_id,
        link=link,
    )


@router.get("/customer-payments", summary="Payments of customers, newest first")
def customer_payments(db: Db, user: Owner) -> list[CustomerPayment]:
    rows = db.execute(
        select(Payment)
        .where(Payment.company_id == user.company_id, Payment.kind == "customer")
        .order_by(Payment.created_at.desc())
        .limit(500)
    ).scalars()
    return [_shown(row) for row in rows]


@router.post(
    "/projects/{project_id}/payment-link", status_code=201, summary="Ask the customer for money"
)
def ask_for_money(
    project_id: uuid.UUID, body: AskFor, db: Db, user: Owner, providers: Providers
) -> CustomerPayment:
    project = get_project(db, user.company_id, project_id)
    email = body.email.strip()
    if email and not is_email(email):
        raise ApiError(422, "bad_email", "Enter an email address such as name@example.com.")
    account = account_for(db, user.company_id, body.currency, providers)
    row = Payment(
        id=uuid.uuid4(),
        company_id=user.company_id,
        kind="customer",
        provider=account.provider,
        project_id=project.id,
        currency=body.currency,
        amount_minor=body.amount_minor,
    )
    db.add(row)
    amount = money(row.currency, row.amount_minor)
    if email:
        letters.payment_asked(db, email, db.get(Company, user.company_id), amount, pay_url(row.id))
    log_action(db, user, "payment_asked", project.name, project_id=project.id, amount=amount)
    db.commit()
    db.refresh(row)
    return _shown(row)


@router.delete("/customer-payments/{payment_id}", status_code=204, summary="Withdraw a link")
def withdraw(payment_id: uuid.UUID, db: Db, user: Owner) -> None:
    row = db.execute(
        select(Payment)
        .where(
            Payment.id == payment_id,
            Payment.company_id == user.company_id,
            Payment.kind == "customer",
            Payment.project_id.is_not(None),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ApiError(404, "payment_not_found", "This payment does not exist.")
    if row.status != "pending":
        raise ApiError(409, "not_open", "This payment is not open any more.")
    row.status = "failed"
    db.commit()


# --- for the customer --------------------------------------------------------------------------------


class AskedFor(BaseModel):
    company: str
    contact: str
    colour: str
    amount: str
    state: Literal["open", "paid", "refunded"]


def _limit(request: Request) -> None:
    wait = request.app.state.guard.looks.take(place_in(request))
    if wait:
        raise too_many(wait)


def _start(db: Session, payment: Payment, company: Company, back: str, providers) -> PayAt:
    """Every click gets a new payment page: old ones end after a day."""
    account = account_for(db, company.id, payment.currency, providers)
    payment.provider = account.provider
    order = Order(
        payment.id,
        what_for(db, payment, company),
        payment.currency,
        payment.amount_minor,
        back,
        account=account.account_ref,
        attempt=uuid.uuid4().hex,
    )
    db.commit()  # stored first: the message can be faster than the answer
    try:
        return PayAt(url=providers[account.provider].start_payment(order).url)
    except ProviderDown as error:
        raise no_answer(error) from None


@visitors.post("/follow/pay", status_code=201, summary="Pay for a request")
def pay_request(token: Token, request: Request, db: Db, providers: Providers) -> PayAt:
    _limit(request)
    request_id = request_of(token)
    row = (
        db.execute(
            select(CustomerRequest)
            .where(CustomerRequest.id == request_id, CustomerRequest.erased_at.is_(None))
            .with_for_update()
        ).scalar_one_or_none()
        if request_id
        else None
    )
    company = db.get(Company, row.company_id) if row else None
    if company is None or company.closing_at or company.closed_at:
        raise ApiError(404, "request_not_found", "This link is not valid, or no longer.")
    if row.paid_at is not None:
        raise ApiError(409, "paid_already", "This request is paid already.")
    if not company.customer_payment or row.amount_minor is None:
        raise ApiError(409, "nothing_to_pay", "There is nothing to pay here.")
    account = account_for(db, company.id, row.currency, providers)
    payment = ask_for_request(db, row, account.provider)
    return _start(db, payment, company, follow_url(row.id), providers)


def _asked(db: Session, token: str, lock: bool = False) -> tuple[Payment, Company]:
    payment_id = payment_of(token)
    question = select(Payment).where(Payment.id == payment_id, Payment.kind == "customer")
    row = (
        db.execute(question.with_for_update() if lock else question).scalar_one_or_none()
        if payment_id
        else None
    )
    company = db.get(Company, row.company_id) if row and row.company_id else None
    if company is None or company.closing_at or company.closed_at or row.status == "failed":
        raise ApiError(404, "payment_not_found", "This link is not valid, or no longer.")
    return row, company


@visitors.post("/pay/open", summary="What a payment link is about")
def open_link(token: Token, request: Request, db: Db) -> AskedFor:
    _limit(request)
    row, company = _asked(db, token)
    return AskedFor(
        company=company.name,
        contact=company.contact,
        colour=company.brand_colour,
        amount=money(row.currency, row.amount_minor),
        state="open" if row.status == "pending" else row.status,
    )


@visitors.post("/pay", status_code=201, summary="Go to the payment page")
def pay(token: Token, request: Request, db: Db, providers: Providers) -> PayAt:
    _limit(request)
    row, company = _asked(db, token, lock=True)
    if row.status != "pending":
        raise ApiError(409, "paid_already", "This is paid already.")
    if row.project_id is not None and db.get(Project, row.project_id) is None:
        raise ApiError(404, "payment_not_found", "This link is not valid, or no longer.")
    return _start(db, row, company, pay_url(row.id), providers)
