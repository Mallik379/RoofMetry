"""DB-12: credits, payments and partners."""

import threading

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    DEFAULT_COMPANY_ID,
    Commission,
    Company,
    CreditEntry,
    CreditPack,
    CreditPrice,
    Payment,
    PaymentAccount,
    PaymentEvent,
    Plan,
    Subscription,
    receipt_numbers,
)
from tests.test_db8 import add


def refused(session, rule, *rows):
    """Adding these rows breaks this rule; everything before stays."""
    nested = session.begin_nested()
    with pytest.raises(IntegrityError, match=rule):
        session.add_all(rows)
        session.flush()
    nested.rollback()


def entry(delta=100, reason="purchase", ref="pay_1", company_id=DEFAULT_COMPANY_ID):
    return CreditEntry(company_id=company_id, delta=delta, reason=reason, ref=ref)


def payment(**values) -> Payment:
    data = {
        "company_id": DEFAULT_COMPANY_ID,
        "kind": "platform",
        "provider": "stripe",
        "provider_ref": "pay_1",
        "currency": "USD",
        "amount_minor": 4900,
    }
    return Payment(**data | values)


def event(provider="stripe", event_id="evt_1") -> PaymentEvent:
    return PaymentEvent(provider=provider, event_id=event_id, type="paid", payload={"n": 1})


def balance(session, company_id=DEFAULT_COMPANY_ID) -> int:
    total = func.coalesce(func.sum(CreditEntry.delta), 0)
    return session.execute(select(total).where(CreditEntry.company_id == company_id)).scalar_one()


# --- Done when: the same event and the same purchase count once -----------------------------


def test_the_same_payment_event_twice_is_refused(session):
    add(session, event())
    session.expunge_all()
    refused(session, "payment_events_pkey", event())
    add(session, event("razorpay"))  # another provider may use the same number


def test_the_same_purchase_cannot_add_credits_twice(session):
    add(session, entry())
    refused(session, "credit_ledger_company_id_reason_ref_key", entry())
    refused(session, "credit_ledger_company_id_reason_ref_key", entry(delta=500))
    assert balance(session) == 100
    # Giving it back is another reason, and also counts once.
    add(session, entry(-100, "refund"))
    refused(session, "credit_ledger_company_id_reason_ref_key", entry(-100, "refund"))
    assert balance(session) == 0


def test_the_same_purchase_at_the_same_moment(engine):
    results = []
    start = threading.Barrier(4)

    def buy():
        start.wait()
        try:
            with Session(engine) as s:
                s.add(entry())
                s.commit()
            results.append("added")
        except IntegrityError:
            results.append("refused")

    threads = [threading.Thread(target=buy) for _ in range(4)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    with Session(engine) as s:
        total = balance(s)
        s.execute(text("DELETE FROM credit_ledger"))
        s.commit()
    assert sorted(results) == ["added", "refused", "refused", "refused"] and total == 100


def test_the_same_payment_is_stored_once(session):
    add(session, payment())
    refused(session, "payments_provider_provider_ref_key", payment())
    # Payments that have no number from the provider yet do not get in each other's way.
    add(session, payment(provider_ref=None))
    add(session, payment(provider_ref=None))


# --- prices ----------------------------------------------------------------------------------


def test_one_list_price_and_one_agreed_price(session):
    add(session, CreditPrice(product="roof", credits=10))
    add(session, CreditPrice(product="roof", credits=8, company_id=DEFAULT_COMPANY_ID))
    rule = "credit_prices_company_id_product_key"
    refused(session, rule, CreditPrice(product="roof", credits=9))
    refused(session, rule, CreditPrice(product="roof", credits=9, company_id=DEFAULT_COMPANY_ID))
    add(session, CreditPrice(product="gutter", credits=0))  # free is allowed


def plan(**values) -> Plan:
    data = {"id": "small", "title": "Small", "period": "month", "credits": 50}
    return Plan(**data | {"currency": "USD", "amount_minor": 9900} | values)


def pack(**values) -> CreditPack:
    return CreditPack(**{"id": "p", "credits": 5, "currency": "USD", "amount_minor": 1} | values)


def test_nothing_is_for_sale_by_itself(session):
    assert add(session, plan()).active is False and add(session, pack()).active is False


@pytest.mark.parametrize(
    ("make", "rule"),
    [
        (lambda: entry(0), "credit_ledger_delta_check"),
        (lambda: entry(reason="gift"), "credit_ledger_reason_check"),
        (lambda: CreditPrice(product="roof", credits=-1), "credit_prices_credits_check"),
        (lambda: CreditPrice(product="garden", credits=1), "credit_prices_product_check"),
        (lambda: pack(amount_minor=0), "credit_packs_amount_minor_check"),
        (lambda: pack(currency="$"), "credit_packs_currency_check"),
        (lambda: plan(period="week"), "plans_period_check"),
        (lambda: plan(credits=0), "plans_credits_check"),
        (lambda: payment(currency="usd"), "payments_currency_check"),
        (lambda: payment(amount_minor=-1), "payments_amount_minor_check"),
        (lambda: payment(provider="cash"), "payments_provider_check"),
        (lambda: payment(status="lost"), "payments_status_check"),
        (lambda: Company(name="A", commission_bp=10001), "companies_commission_bp_check"),
    ],
)
def test_wrong_values_are_refused(session, make, rule):
    refused(session, rule, make())


# --- subscriptions ------------------------------------------------------------------------------


def test_one_running_plan_per_company(session):
    add(session, plan())
    data = {"company_id": DEFAULT_COMPANY_ID, "plan_id": "small", "provider": "stripe"}
    first = add(session, Subscription(**data, status="active"))
    add(session, Subscription(**data))  # a new one may be waiting
    refused(session, "subscriptions_one_live", Subscription(**data, status="past_due"))
    first.status = "ended"
    session.flush()
    add(session, Subscription(**data, status="active"))
    # A plan somebody has or had cannot disappear.
    with pytest.raises(IntegrityError, match="subscriptions_plan_id_fkey"):
        session.execute(text("DELETE FROM plans"))


# --- closing a company ---------------------------------------------------------------------------


def test_payments_and_commissions_stay_when_a_company_is_closed(session):
    partner = add(session, Company(name="Partner", is_partner=True))
    company = add(session, Company(name="Birch", partner_id=partner.id, commission_bp=1000))
    add(session, plan())
    running = add(
        session,
        Subscription(company_id=company.id, plan_id="small", provider="stripe", status="active"),
    )
    paid = add(session, payment(company_id=company.id, subscription_id=running.id, status="paid"))
    share = add(
        session,
        Commission(
            payment_id=paid.id,
            partner_id=partner.id,
            company_id=company.id,
            currency="USD",
            basis_minor=4900,
            rate_bp=1000,
            amount_minor=490,
        ),
    )
    add(session, entry(company_id=company.id))
    session.execute(text("DELETE FROM companies WHERE id = :id"), {"id": company.id})
    session.expire_all()
    assert (paid.company_id, paid.subscription_id, paid.amount_minor) == (None, None, 4900)
    assert (share.company_id, share.partner_id, share.status) == (None, partner.id, "due")
    assert session.execute(select(CreditEntry)).first() is None
    # A partner with commissions, or a payment with one, cannot be deleted.
    for wrong in ("DELETE FROM companies WHERE is_partner", "DELETE FROM payments"):
        nested = session.begin_nested()
        with pytest.raises(IntegrityError, match="commissions"):
            session.execute(text(wrong))
        nested.rollback()


def test_closing_a_partner_without_commissions_keeps_its_companies(session):
    partner = add(session, Company(name="Partner", is_partner=True))
    company = add(session, Company(name="Birch", partner_id=partner.id))
    session.execute(text("DELETE FROM companies WHERE is_partner"))
    session.refresh(company)
    assert company.partner_id is None


# --- receipts and accounts -------------------------------------------------------------------------


def test_receipt_numbers_start_at_1001_and_are_used_once(session):
    first = session.execute(select(receipt_numbers.next_value())).scalar_one()
    assert first >= 1001
    add(session, payment(receipt_no=first))
    refused(session, "payments_receipt_no_key", payment(provider_ref="pay_2", receipt_no=first))


def test_an_account_belongs_to_one_company(session):
    other = add(session, Company(name="Birch"))
    data = {"provider": "stripe", "account_ref": "acct_1"}
    add(session, PaymentAccount(company_id=DEFAULT_COMPANY_ID, **data))
    refused(
        session,
        "payment_accounts_provider_account_ref_key",
        PaymentAccount(company_id=other.id, **data),
    )
