"""Payments of a company's customers. The money goes to the company's own account, and only
a signed message about exactly that account counts (`book._right_account`)."""

import base64
import hashlib
import hmac
import time
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import letters
from app.customer_requests import who_is_told, words_for
from app.errors import ApiError
from app.models import Company, CustomerRequest, Payment, PaymentAccount, Project
from app.payments.base import PaymentProvider
from app.receipts import money
from app.settings import get_settings

STATE_S = 60 * 60


# --- private links ------------------------------------------------------------------------
# Made from an id and the key of the server, like the follow link of a request, so they are
# stored nowhere.


def _seal(purpose: str, content: bytes) -> bytes:
    key = get_settings().SECRET_KEY
    if key is None:
        raise ApiError(
            503, "not_set_up", "Payments are not set up on this server yet. SECRET_KEY is missing."
        )
    own = hashlib.sha256(f"{purpose}:".encode() + key.get_secret_value().encode()).digest()
    return hmac.new(own, content, hashlib.sha256).digest()


def _open(purpose: str, token: str, size: int) -> bytes | None:
    try:
        data = base64.b64decode(token.encode("ascii"), altchars=b"-_", validate=True)
    except ValueError:
        return None
    content, seal = data[:-32], data[-32:]
    if len(content) != size or not hmac.compare_digest(seal, _seal(purpose, content)):
        return None
    return content


def _token(purpose: str, content: bytes) -> str:
    return base64.urlsafe_b64encode(content + _seal(purpose, content)).decode()


def pay_url(payment_id: uuid.UUID) -> str:
    return f"{get_settings().APP_URL.rstrip('/')}/pay#{pay_token(payment_id)}"


def pay_token(payment_id: uuid.UUID) -> str:
    # 48 bytes, so no "=" at the end that a mail program could cut off.
    return _token("pay link", payment_id.bytes)


def payment_of(token: str) -> uuid.UUID | None:
    content = _open("pay link", token, 16)
    return uuid.UUID(bytes=content) if content else None


def connect_state(company_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Goes to Stripe and comes back, so nobody can slip their own account to a company."""
    until = int(time.time()) + STATE_S
    return _token("connect", company_id.bytes + user_id.bytes + until.to_bytes(8, "big"))


def state_fits(state: str, company_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    content = _open("connect", state, 40)
    if content is None or content[:32] != company_id.bytes + user_id.bytes:
        return False
    return int.from_bytes(content[32:], "big") >= time.time()


# --- asking for money ------------------------------------------------------------------------


def account_for(
    db: Session, company_id: uuid.UUID, currency: str, providers: dict[str, PaymentProvider]
) -> PaymentAccount:
    """Where the money goes. With both providers, Razorpay takes rupees."""
    rows = {
        a.provider: a
        for a in db.execute(
            select(PaymentAccount).where(PaymentAccount.company_id == company_id)
        ).scalars()
    }
    first = ("razorpay", "stripe") if currency == "INR" else ("stripe", "razorpay")
    for name in first:
        if name in rows and name in providers and providers[name].for_customers:
            return rows[name]
    raise ApiError(409, "no_payment_account", "This company cannot take payments here yet.")


def ask_for_request(db: Session, row: CustomerRequest, provider: str) -> Payment:
    """The one payment of a request, with the price from when it was sent. The caller holds
    the lock of the request and commits."""
    payment = db.execute(
        select(Payment)
        .where(Payment.request_id == row.id, Payment.kind == "customer")
        .order_by(Payment.created_at)
        .limit(1)
        .with_for_update()
    ).scalar_one_or_none()
    if payment is None:
        payment = Payment(
            id=uuid.uuid4(),
            company_id=row.company_id,
            kind="customer",
            provider=provider,
            request_id=row.id,
            currency=row.currency,
            amount_minor=row.amount_minor,
        )
        db.add(payment)
    return payment


def what_for(db: Session, payment: Payment, company: Company) -> str:
    """On the payment page: no address and no name of the customer."""
    if payment.request_id is not None:
        row = db.get(CustomerRequest, payment.request_id)
        if row is not None:
            return f"{company.name}: {words_for(row.products)}"[:200]
    return f"Payment to {company.name}"[:200]


# --- what the provider says ---------------------------------------------------------------------


def customer_paid(db: Session, payment: Payment) -> None:
    company = db.get(Company, payment.company_id)
    page = "billing"
    if payment.request_id is not None:
        row = db.execute(
            select(CustomerRequest)
            .where(
                CustomerRequest.id == payment.request_id,
                CustomerRequest.company_id == payment.company_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if row is not None:
            page = f"requests/{row.id}"
            if row.paid_at is None:
                row.paid_at = func.now()
    elif payment.project_id is not None and db.get(Project, payment.project_id) is not None:
        page = f"projects/{payment.project_id}"
    link = f"{get_settings().APP_URL.rstrip('/')}/{page}"
    for to in who_is_told(db, company):
        letters.customer_paid(db, to, company, money(payment.currency, payment.amount_minor), link)


def paid_twice(db: Session, payment: Payment, ref: str) -> None:
    company = db.get(Company, payment.company_id)
    for to in who_is_told(db, company):
        letters.customer_paid_twice(
            db,
            to,
            company,
            money(payment.currency, payment.amount_minor),
            payment.provider.title(),
            ref,
        )


def account_gone(db: Session, account: PaymentAccount) -> None:
    """The company took back the access, in its account at the provider."""
    company = db.get(Company, account.company_id, with_for_update=True)
    db.delete(account)
    db.flush()
    left = select(PaymentAccount.provider).where(PaymentAccount.company_id == company.id)
    if db.execute(left).first() is None:
        company.customer_payment = False
    for to in who_is_told(db, company):
        letters.payment_account_gone(db, to, company, account.provider.title())
