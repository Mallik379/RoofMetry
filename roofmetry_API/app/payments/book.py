"""What a message from a payment provider changes here.

Each message is stored once, in the transaction of what it changes. Everything is also
counted once by the id of the payment, so a message that comes in two forms, twice, or in
the wrong order leads to the same end. What does not fit opens an alert for a person and
adds nothing."""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.alerts import raise_alert
from app.models import (
    Commission,
    Company,
    CreditEntry,
    Payment,
    PaymentAccount,
    PaymentEvent,
    Plan,
    Subscription,
)
from app.payments.base import Happened
from app.payments.customers import account_gone, customer_paid, paid_twice
from app.receipts import give_number

log = logging.getLogger(__name__)


def store(db: Session, provider: str, it: Happened) -> str:
    """What came of it. The caller commits."""
    if it.ref:  # two messages about one payment take turns
        key = func.hashtextextended(f"{provider}:{it.ref}", 32)
        db.execute(select(func.pg_advisory_xact_lock(key)))
    event = db.execute(
        insert(PaymentEvent)
        .values(provider=provider, event_id=it.event_id, type=it.type[:200], payload=it.facts())
        .on_conflict_do_nothing()
        .returning(PaymentEvent)
    ).scalar_one_or_none()
    if event is None:
        return "had it already"
    event.outcome = _apply(db, provider, it)
    db.flush()
    return event.outcome


def _apply(db: Session, provider: str, it: Happened) -> str:
    if it.kind == "paid":
        return _paid(db, provider, it)
    if it.kind == "failed":
        return _failed(db, provider, it)
    if it.kind == "renewal":
        return _renewal(db, provider, it)
    if it.kind == "plan":
        row = _subscription(db, provider, it)
        return _plan_state(db, row, it) if row else "not ours"
    if it.kind == "refund":
        return _refund(db, provider, it)
    if it.kind == "refund_failed":
        row = _payment_by_ref(db, provider, it)
        if row is None:
            return "not ours"
        return _alert(db, row.id, it, "A refund failed. The money is still here.")
    if it.kind == "gone":
        account = db.execute(
            select(PaymentAccount).where(
                PaymentAccount.provider == provider, PaymentAccount.account_ref == it.account
            )
        ).scalar_one_or_none()
        if account is None:
            return "not ours"
        account_gone(db, account)
        return "account removed"
    return "nothing to do"


def _alert(db: Session, about: uuid.UUID, it: Happened, words: str) -> str:
    raise_alert(db, f"payment:{about}", {"problem": words} | it.facts())
    return f"alert: {words}"


# --- the right account ------------------------------------------------------------------------


def _right_account(db: Session, payment: Payment, it: Happened) -> bool:
    """What companies pay us arrives in our own account, what their customers pay in the
    account of exactly this company. Whoever writes the id of a payment of somebody else
    into a payment in their own account gets nothing."""
    if payment.kind == "platform":
        return it.account is None
    if it.account is None or payment.company_id is None:
        return False
    account = db.get(PaymentAccount, (payment.company_id, payment.provider))
    return account is not None and account.account_ref == it.account


def _payment(db: Session, provider: str, it: Happened) -> Payment | None:
    if it.payment_id is None:
        return None
    row = db.get(Payment, it.payment_id, with_for_update=True, populate_existing=True)
    if row is None or row.provider != provider or not _right_account(db, row, it):
        return None
    return row


def _payment_by_ref(db: Session, provider: str, it: Happened) -> Payment | None:
    if not it.ref:
        return None
    row = db.execute(
        select(Payment)
        .where(Payment.provider == provider, Payment.provider_ref == it.ref)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    return row if row is not None and _right_account(db, row, it) else None


# --- money arrived ----------------------------------------------------------------------------


def _paid(db: Session, provider: str, it: Happened) -> str:
    row = _payment(db, provider, it)
    if row is None:
        return "not ours"
    if row.status in ("paid", "refunded"):
        if it.ref and it.ref != row.provider_ref:
            if row.kind == "customer" and row.company_id is not None:
                paid_twice(db, row, it.ref)  # the money is in the company's account
                return "paid twice"
            return _alert(db, row.id, it, "This was paid twice.")
        return "was paid already"
    if (it.amount_minor, it.currency) != (row.amount_minor, row.currency) or not it.ref:
        return _alert(db, row.id, it, "Another amount was paid than ordered.")
    row.provider_ref = it.ref
    return _arrived(db, provider, row, it)


def _arrived(db: Session, provider: str, row: Payment, it: Happened) -> str:
    row.status, row.paid_at = "paid", func.now()
    if row.company_id is None:
        db.flush()
        return _alert(db, row.id, it, "The company of this payment is closed.")
    if row.kind == "platform":
        give_number(db, row)
        db.flush()
        _credits(db, row)
        _commission(db, row)
    else:
        db.flush()
        customer_paid(db, row)
    # A refund can arrive before its payment.
    waiting = db.execute(
        select(PaymentEvent)
        .where(
            PaymentEvent.provider == provider,
            PaymentEvent.outcome == f"waits for {it.ref}",
        )
        .order_by(PaymentEvent.received_at)
    ).scalars()
    for event in waiting:
        facts = event.payload
        if facts.get("account") == it.account and facts.get("currency") == row.currency:
            event.outcome = _give_back(db, row, facts["amount_minor"])
        else:
            event.outcome = "not ours"
    return "paid"


def _failed(db: Session, provider: str, it: Happened) -> str:
    row = _payment(db, provider, it)
    if row is None:
        return "not ours"
    if row.kind == "customer":
        return "still open"  # only this payment page has ended; the link gives a new one
    if row.status == "pending":
        row.status = "failed"
        return "failed"
    return "too late"  # paid after all


def _credits(db: Session, row: Payment) -> None:
    if row.credits:
        db.add(
            CreditEntry(
                company_id=row.company_id, delta=row.credits, reason="purchase", ref=str(row.id)
            )
        )


def _commission(db: Session, row: Payment) -> None:
    partner_id = db.execute(
        select(Company.partner_id).where(Company.id == row.company_id)
    ).scalar_one()
    partner = db.get(Company, partner_id) if partner_id else None
    if partner is None or not partner.is_partner or not partner.commission_bp:
        return
    db.add(
        Commission(
            payment_id=row.id,
            partner_id=partner.id,
            company_id=row.company_id,
            currency=row.currency,
            basis_minor=row.amount_minor,
            rate_bp=partner.commission_bp,
            amount_minor=row.amount_minor * partner.commission_bp // 10_000,
        )
    )


# --- plans ------------------------------------------------------------------------------------


def _subscription(db: Session, provider: str, it: Happened) -> Subscription | None:
    """By our own id, which the provider repeats, or by its id once we know it."""
    if it.account is not None:
        return None
    if it.subscription_id is not None:
        rule = Subscription.id == it.subscription_id
    else:
        rule = Subscription.provider_ref == it.subscription_ref
    row = db.execute(
        select(Subscription)
        .where(rule, Subscription.provider == provider)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is not None and row.provider_ref != it.subscription_ref:
        if row.provider_ref and row.provider_ref.startswith("sub_"):
            return None  # it belongs to another one already
        row.provider_ref = it.subscription_ref
    return row


def _plan_state(db: Session, row: Subscription, it: Happened) -> str:
    if row.status == "ended":
        return "has ended"
    if it.period_end is not None and (row.period_end is None or it.period_end > row.period_end):
        row.period_end = it.period_end
    if it.ends_at_period_end is not None:
        row.ends_at_period_end = it.ends_at_period_end
    status = it.status or "active"
    if status in ("active", "past_due") and row.status == "pending":
        # The company takes turns: at most one plan runs.
        db.execute(
            select(Company.id).where(Company.id == row.company_id).with_for_update(key_share=True)
        )
        other = db.execute(
            select(Subscription.id).where(
                Subscription.company_id == row.company_id,
                Subscription.id != row.id,
                Subscription.status.in_(("active", "past_due")),
            )
        ).first()
        if other is not None:
            db.flush()
            return _alert(db, row.id, it, "This company pays for two plans. End one of them.")
    if status == "pending" and row.status != "pending":
        return "no change"  # an old message
    row.status = status
    return f"plan is {status}"


def _renewal(db: Session, provider: str, it: Happened) -> str:
    row = _subscription(db, provider, it)
    if row is None:
        return "not ours"
    known = db.execute(
        select(Payment.id).where(Payment.provider == provider, Payment.provider_ref == it.ref)
    ).first()
    if known is not None:
        return "was paid already"
    if row.status != "ended":
        _plan_state(db, row, it)
    plan = db.get(Plan, row.plan_id)
    if not it.ref or (it.amount_minor, it.currency) != (plan.amount_minor, plan.currency):
        return _alert(db, row.id, it, "Another amount was paid than the plan costs.")
    payment = Payment(
        id=uuid.uuid4(),
        company_id=row.company_id,
        kind="platform",
        provider=provider,
        provider_ref=it.ref,
        subscription_id=row.id,
        currency=plan.currency,
        amount_minor=plan.amount_minor,
        credits=plan.credits,
        status="paid",
    )
    db.add(payment)
    db.flush()
    return _arrived(db, provider, payment, it)


# --- refunds ------------------------------------------------------------------------------------


def _refund(db: Session, provider: str, it: Happened) -> str:
    row = _payment_by_ref(db, provider, it)
    if row is None or row.status not in ("paid", "refunded"):
        # Perhaps its payment is still on the way. Payments of others stay here unused.
        return f"waits for {it.ref}" if it.ref and it.amount_minor else "not ours"
    if it.currency != row.currency or not it.amount_minor or it.amount_minor < 0:
        return _alert(db, row.id, it, "A refund does not fit its payment.")
    return _give_back(db, row, it.amount_minor)


def _give_back(db: Session, row: Payment, refunded: int) -> str:
    """`refunded` is the sum of all refunds of this payment, so an old message changes
    nothing. The credits can go below zero when they were spent already."""
    refunded = min(refunded, row.amount_minor)
    if row.kind == "customer":
        if refunded == row.amount_minor and row.status != "refunded":
            row.status = "refunded"
        return "refunded"
    # Rounded up: what was paid back fully leaves no credit.
    wanted = -(-row.credits * refunded // row.amount_minor)
    taken = 0
    if row.company_id is not None:
        taken = -db.execute(
            select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
                CreditEntry.company_id == row.company_id,
                CreditEntry.reason == "refund",
                CreditEntry.ref.startswith(f"{row.id}:"),
            )
        ).scalar_one()
        if wanted > taken:
            ref = f"{row.id}:{refunded}"
            db.add(
                CreditEntry(
                    company_id=row.company_id, delta=taken - wanted, reason="refund", ref=ref
                )
            )
    if refunded == row.amount_minor:
        row.status = "refunded"
    _correct_commission(db, row, refunded - _refunded_before(db, row))
    db.flush()
    return "refunded"


def _correct_commission(db: Session, row: Payment, more: int) -> None:
    """`more` was refunded now. A share that is still due gets smaller. One that was settled
    becomes `owed_back`: the part the partner has to return."""
    share = db.get(Commission, row.id, with_for_update=True, populate_existing=True)
    if share is None or share.status == "reversed" or more <= 0:
        return
    if share.status == "due":
        if more >= share.basis_minor:
            share.status = "reversed"  # the amount stays readable
            return
        share.basis_minor -= more
    elif share.status == "settled":
        share.status, share.basis_minor = "owed_back", more
    else:
        share.basis_minor += more
    share.amount_minor = share.basis_minor * share.rate_bp // 10_000


def _refunded_before(db: Session, row: Payment) -> int:
    """From the messages that counted. The one at work has no outcome yet."""
    db.flush()
    return db.execute(
        select(func.coalesce(func.max(PaymentEvent.payload["amount_minor"].as_integer()), 0)).where(
            PaymentEvent.provider == row.provider,
            PaymentEvent.outcome == "refunded",
            PaymentEvent.payload["ref"].as_string() == row.provider_ref,
        )
    ).scalar_one()
