"""API-32: paying the platform. The providers are stand-ins that answer like the real ones."""

import hashlib
import hmac
import itertools
import json
import threading
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qsl

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.models import (
    DEFAULT_COMPANY_ID,
    Alert,
    Commission,
    Company,
    CreditEntry,
    Payment,
    PaymentEvent,
    Subscription,
)
from app.operator import Wrong, run
from app.payments import ProviderDown, providers_from
from app.payments.razorpay import Razorpay
from app.payments.stripe import VERSION, Stripe
from app.settings import get_settings
from tests.test_api25 import (  # noqa: F401
    client_for,
    code,
    db,
    no_internet,
    overture,
    release_root,
    team,
)
from tests.test_api31 import billing, left, money_tables, op  # noqa: F401

NUMBER = itertools.count(1)
LATER = 1_830_000_000


class FakeStripe:
    """Keeps what a real one would keep, and writes its signed messages."""

    name = "stripe"
    secret = "whsec_test"

    def __init__(self) -> None:
        self.asked, self.sessions, self.subs, self.invoices, self.down = [], {}, {}, {}, False
        self.provider = Stripe("sk_test_x", [self.secret, "whsec_connect"], self.ask)

    def ask(self, method, url, headers, body):
        if self.down:
            raise ProviderDown("URLError")
        assert headers["Authorization"] == "Bearer sk_test_x"
        assert headers["Stripe-Version"] == VERSION
        path = url.removeprefix("https://api.stripe.com/v1")
        fields = dict(parse_qsl((body or b"").decode()))
        self.asked.append((method, path, fields, headers))
        if path == "/checkout/sessions":
            ref = f"cs_{next(NUMBER)}"
            self.sessions[ref] = fields | {"account": headers.get("Stripe-Account")}
            return 200, {"id": ref, "url": f"https://checkout.stripe.com/c/{ref}"}
        if path.startswith("/subscriptions/"):
            sub = self.subs[path.split("/")[2]]
            if method == "POST":
                sub["cancel_at_period_end"] = fields["cancel_at_period_end"] == "true"
            return 200, sub
        if path.startswith("/invoices/"):
            return 200, self.invoices[path.split("/")[2].split("?")[0]]
        if path == "/refunds":
            return 200, {"id": "re_1", "status": "pending"}
        raise AssertionError(path)

    # --- messages

    def send(self, client, kind, thing, *, event_id=None, secret=None, at=None, account=None):
        event = {"id": event_id or f"evt_{next(NUMBER)}", "type": kind, "data": {"object": thing}}
        if account:
            event["account"] = account
        body = json.dumps(event).encode()
        at = int(time.time()) if at is None else at
        seal = hmac.new((secret or self.secret).encode(), f"{at}.".encode() + body, hashlib.sha256)
        header = {"Stripe-Signature": f"t={at},v1={'0' * 64},v1={seal.hexdigest()},v0=x"}
        return client.post("/api/payments/stripe/events", content=body, headers=header)

    def paid(self, client, ref, *, kind="completed", status="paid", intent=None, **more):
        fields = self.sessions[ref]
        item = "line_items[0][price_data]"
        thing = {
            "id": ref, "mode": "payment", "payment_status": status,
            "payment_intent": intent or f"pi_{ref}",
            "amount_total": int(fields[f"{item}[unit_amount]"]),
            "currency": fields[f"{item}[currency]"],
            "metadata": {"payment_id": fields["metadata[payment_id]"]},
            "customer_details": {"email": "ann@example.com", "name": "Ann Private"},
        } | more.pop("change", {})  # fmt: skip
        return self.send(client, f"checkout.session.{kind}", thing, **more)

    def refunded(self, client, intent, total, currency="usd", **more):
        thing = {"payment_intent": intent, "amount_refunded": total, "currency": currency}
        return self.send(client, "charge.refunded", thing, **more)

    def subscribe(self, ref) -> str:
        """The person has paid on the page: Stripe makes the subscription."""
        sub = f"sub_{ref}"
        ours = self.sessions[ref]["subscription_data[metadata][subscription_id]"]
        self.subs[sub] = {
            "id": sub, "status": "active", "metadata": {"subscription_id": ours},
            "cancel_at_period_end": False, "items": {"data": [{"current_period_end": LATER}]},
        }  # fmt: skip
        return sub

    def charged(self, client, sub, *, amount=19900, intent=None, **more):
        ref = f"in_{next(NUMBER)}"
        intent = intent or f"pi_{ref}"
        self.invoices[ref] = {
            "id": ref, "currency": "usd", "amount_paid": amount,
            "lines": {"data": [{"period": {"end": LATER}}]},
            "payments": {"data": [
                {"status": "paid", "payment": {"type": "payment_intent", "payment_intent": intent}}
            ]},
        }  # fmt: skip
        details = {"subscription": sub, "metadata": self.subs[sub]["metadata"]}
        thing = {"id": ref, "parent": {"subscription_details": details}}
        return self.send(client, "invoice.paid", thing, **more), intent

    def plan_event(self, client, sub, **more):
        return self.send(client, "customer.subscription.updated", {"id": sub}, **more)


class FakeRazorpay:
    name = "razorpay"
    secret = "rzp_hook"

    def __init__(self) -> None:
        self.asked, self.sessions, self.subs, self.down = [], {}, {}, False
        self.provider = Razorpay("rzp_test", "s", self.secret, self.ask)

    def ask(self, method, url, headers, body):
        if self.down:
            raise ProviderDown("URLError")
        assert headers["Authorization"].startswith("Basic ")
        path = url.removeprefix("https://api.razorpay.com/v1")
        fields = json.loads(body) if body else {}
        self.asked.append((method, path, fields, headers))
        if path == "/payment_links/":
            ref = f"plink_{next(NUMBER)}"
            assert len(fields["reference_id"]) <= 40
            self.sessions[ref] = fields
            return 200, {"id": ref, "short_url": f"https://rzp.io/i/{ref}", "status": "created"}
        if path == "/subscriptions":
            ref = f"sub_{next(NUMBER)}"
            self.subs[ref] = {
                "id": ref, "status": "created", "notes": fields["notes"], "current_end": None,
            }  # fmt: skip
            return 200, self.subs[ref] | {"short_url": f"https://rzp.io/rzp/{ref}"}
        if path.endswith("/cancel"):
            assert fields == {"cancel_at_cycle_end": True}
            return 200, {}
        if path.startswith("/subscriptions/"):
            return 200, self.subs[path.split("/")[2]]
        if path.endswith("/refund"):
            return 200, {"id": "rfnd_1", "status": "processed"}
        raise AssertionError(path)

    def send(self, client, kind, payload, *, event_id=None, secret=None, account="acc_platform"):
        event = {"entity": "event", "account_id": account, "event": kind, "payload": payload}
        body = json.dumps(event).encode()
        seal = hmac.new((secret or self.secret).encode(), body, hashlib.sha256).hexdigest()
        headers = {
            "X-Razorpay-Signature": seal,
            "x-razorpay-event-id": event_id or f"e{next(NUMBER)}",
        }
        return client.post("/api/payments/razorpay/events", content=body, headers=headers)

    def paid(self, client, ref, *, intent=None, change=None, **more):
        link = self.sessions[ref]
        payment = {
            "id": intent or f"pay_{ref}", "amount": link["amount"], "currency": link["currency"],
            "status": "captured", "email": "ann@example.com", "notes": [],
        }  # fmt: skip
        payload = {
            "payment_link": {"entity": {"id": ref, "notes": link["notes"]}},
            "payment": {"entity": payment | (change or {})},
        }
        return self.send(client, "payment_link.paid", payload, **more)

    def refunded(self, client, intent, total, currency="USD", **more):
        entity = {"id": intent, "currency": currency, "amount_refunded": total}
        return self.send(client, "refund.processed", {"payment": {"entity": entity}}, **more)

    def subscribe(self, ref) -> str:
        self.subs[ref] |= {"status": "active", "current_end": LATER}
        return ref

    def charged(self, client, sub, *, amount=19900, intent=None, **more):
        intent = intent or f"pay_{next(NUMBER)}"
        payload = {
            "subscription": {"entity": self.subs[sub]},
            "payment": {"entity": {"id": intent, "amount": amount, "currency": "USD"}},
        }
        return self.send(client, "subscription.charged", payload, **more), intent

    def plan_event(self, client, sub, **more):
        payload = {"subscription": {"entity": {"id": sub}}}
        return self.send(client, "subscription.activated", payload, **more)


@pytest.fixture
def shop(team, db, billing):  # noqa: F811
    op(db, "pack", "small", "--credits", 10, "--currency", "USD", "--amount", 4900, "--active",
       "yes")  # fmt: skip
    op(db, "plan", "pro", "--title", "Pro", "--period", "month", "--credits", 50, "--currency",
       "USD", "--amount", 19900, "--stripe-price", "price_1", "--razorpay-plan", "plan_1",
       "--active", "yes")  # fmt: skip
    fakes = {"stripe": FakeStripe(), "razorpay": FakeRazorpay()}
    team.app.state.payment_providers = {k: f.provider for k, f in fakes.items()}
    yield fakes
    db.rollback()
    for table in ("commissions", "payments", "subscriptions", "payment_events", "alerts"):
        db.execute(text(f"DELETE FROM {table}"))
    db.commit()


@pytest.fixture(params=["stripe", "razorpay"])
def pay(request, shop):
    return shop[request.param]


@pytest.fixture
def outside(team):  # noqa: F811
    """The provider: it has no cookie."""
    return TestClient(team.app, raise_server_exceptions=False)


def buy(team, pay, **what) -> str:  # noqa: F811
    """What the provider calls it: a checkout, a link or a subscription."""
    answer = team.post("/api/billing/buy", json={"provider": pay.name} | what)
    assert answer.status_code == 201, answer.text
    return answer.json()["url"].rsplit("/", 1)[1]


def outcomes(db) -> list[str]:  # noqa: F811
    db.rollback()
    db.expire_all()
    question = select(PaymentEvent.outcome).order_by(PaymentEvent.received_at)
    return list(db.execute(question).scalars())


def alerts(db) -> list[str]:  # noqa: F811
    db.rollback()
    return [a.detail["problem"] for a in db.execute(select(Alert)).scalars()]


def payment(db) -> Payment:  # noqa: F811
    db.rollback()
    db.expire_all()
    return db.execute(select(Payment)).scalar_one()


# --- packs ------------------------------------------------------------------------------------------


def test_only_the_signed_message_adds_credits(team, outside, db, pay):  # noqa: F811
    assert team.get("/api/billing/offers").json()["packs"] == [
        {"id": "small", "credits": 10, "price": "USD 49.00"}
    ]
    ref = buy(team, pay, pack="small")
    # Coming back from the page does nothing.
    team.get("/settings/billing")
    assert left(db) == 0 and payment(db).status == "pending"
    assert pay.paid(outside, ref).status_code == 200
    row = payment(db)
    assert left(db) == 10 and (row.status, row.amount_minor) == ("paid", 4900)
    assert row.receipt_no and row.paid_at and row.provider_ref.startswith(("pi_", "pay_"))
    [receipt] = team.get("/api/billing/receipts").json()
    assert (receipt["credits"], receipt["amount"]) == (10, "USD 49.00")
    # Nothing about the person is stored.
    stored = str(db.execute(text("SELECT payload::text FROM payment_events")).all())
    assert "ann@example.com" not in stored and "Ann" not in stored


def test_the_same_event_twice(team, outside, db, pay):  # noqa: F811
    ref = buy(team, pay, pack="small")
    for _ in range(2):
        assert pay.paid(outside, ref, event_id="evt_same").status_code == 200
    assert left(db) == 10 and outcomes(db) == ["paid"]
    # The same payment in another event.
    assert pay.paid(outside, ref).status_code == 200
    assert left(db) == 10 and outcomes(db)[-1] == "was paid already" and alerts(db) == []


@pytest.mark.parametrize("same_id", [True, False])
def test_the_same_event_at_the_same_moment(team, db, pay, same_id):  # noqa: F811
    ref = buy(team, pay, pack="small")
    start, answers = threading.Barrier(5), []

    def go(number):
        client = TestClient(team.app, raise_server_exceptions=False)
        start.wait()
        event_id = "evt_same" if same_id else f"evt_{number}"
        answers.append(pay.paid(client, ref, event_id=event_id).status_code)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert answers == [200] * 5 and left(db) == 10


def test_a_wrong_signature(team, outside, db, pay):  # noqa: F811
    ref = buy(team, pay, pack="small")
    assert code(pay.paid(outside, ref, secret="guess")) == (400, "bad_signature")
    for headers in ({}, {"Stripe-Signature": "t=,v1="}, {"Stripe-Signature": "t=1,v1=é"},
                    {"X-Razorpay-Signature": "0" * 64}):  # fmt: skip
        headers = {k: v.encode("latin-1") for k, v in headers.items()}
        sent = outside.post(f"/api/payments/{pay.name}/events", content=b"{}", headers=headers)
        assert code(sent) == (400, "bad_signature")
    assert left(db) == 0 and outcomes(db) == []


def test_an_old_stripe_message_is_refused(team, outside, db, shop):  # noqa: F811
    pay = shop["stripe"]
    ref = buy(team, pay, pack="small")
    for at in (int(time.time()) - 400, int(time.time()) + 400):
        assert code(pay.paid(outside, ref, at=at)) == (400, "bad_signature")
    assert left(db) == 0


def test_a_body_that_was_changed_on_the_way(shop, outside):
    pay = shop["stripe"]
    sent = []

    class Keep:
        def post(self, url, content, headers):
            sent.append((url, content, headers))

    pay.send(Keep(), "charge.refunded", {"amount_refunded": 1})
    [(url, body, headers)] = sent
    changed = body.replace(b'"amount_refunded": 1', b'"amount_refunded": 9')
    assert code(outside.post(url, content=changed, headers=headers)) == (400, "bad_signature")


@pytest.mark.parametrize("wrong", ["amount", "currency"])
def test_another_amount_or_currency_opens_an_alert(team, outside, db, pay, wrong):  # noqa: F811
    ref = buy(team, pay, pack="small")
    name = {"stripe": "amount_total"}.get(pay.name, "amount") if wrong == "amount" else "currency"
    change = {name: 490 if wrong == "amount" else "inr"}
    assert pay.paid(outside, ref, change=change).status_code == 200
    assert left(db) == 0 and payment(db).status == "pending"
    assert alerts(db) == ["Another amount was paid than ordered."]


def test_a_payment_that_nobody_ordered(outside, db, shop):  # noqa: F811
    pay = shop["stripe"]
    item = "line_items[0][price_data]"
    for ours in (str(uuid.uuid4()), "nonsense"):
        pay.sessions["cs_x"] = {
            f"{item}[unit_amount]": "4900", f"{item}[currency]": "usd",
            "metadata[payment_id]": ours,
        }  # fmt: skip
        assert pay.paid(outside, "cs_x").status_code == 200
    assert left(db) == 0 and outcomes(db) == ["not ours"] * 2


def test_a_message_from_the_account_of_a_company_is_no_payment_to_us(team, outside, db, shop):  # noqa: F811
    """A company can write any id into a payment in its own account."""
    pay = shop["stripe"]
    ref = buy(team, pay, pack="small")
    sent = pay.paid(outside, ref, account="acct_company", secret="whsec_connect")
    assert sent.status_code == 200
    assert left(db) == 0 and outcomes(db) == ["not ours"]


def test_paid_later_or_never(team, outside, db, shop):  # noqa: F811
    """Bank transfers: the page is done, the money comes days later."""
    pay = shop["stripe"]
    ref = buy(team, pay, pack="small")
    pay.paid(outside, ref, status="unpaid")
    assert left(db) == 0
    pay.paid(outside, ref, kind="async_payment_succeeded")
    assert left(db) == 10
    pay.paid(outside, ref, kind="expired")  # comes late, changes nothing
    assert payment(db).status == "paid"


def test_a_payment_page_nobody_used(team, outside, db, shop):  # noqa: F811
    pay = shop["stripe"]
    ref = buy(team, pay, pack="small")
    pay.paid(outside, ref, kind="expired", status="unpaid")
    assert payment(db).status == "failed" and left(db) == 0


# --- plans -------------------------------------------------------------------------------------------------


def test_a_plan_adds_credits_every_month(team, outside, db, pay):  # noqa: F811
    sub = pay.subscribe(buy(team, pay, plan="pro"))
    assert left(db) == 0
    pay.plan_event(outside, sub)
    assert left(db) == 0  # the plan runs, and still only the payment counts
    pay.charged(outside, sub)
    assert left(db) == 50
    answer, intent = pay.charged(outside, sub)
    assert answer.status_code == 200 and left(db) == 100
    pay.charged(outside, sub, intent=intent)  # the same payment again
    assert left(db) == 100
    mine = team.get("/api/billing/offers").json()["my_plan"]
    assert mine == {
        "plan": "pro", "title": "Pro", "status": "active",
        "period_end": datetime.fromtimestamp(LATER, UTC).date().isoformat(),
        "ends_at_period_end": False,
    }  # fmt: skip
    assert code(team.post("/api/billing/buy", json={"provider": pay.name, "plan": "pro"})) == (
        409, "has_a_plan",
    )  # fmt: skip
    assert len(team.get("/api/billing/receipts").json()) == 2


def test_events_in_the_wrong_order(team, outside, db, pay):  # noqa: F811
    """The payment before the plan, an old state last, and a refund before its payment."""
    sub = pay.subscribe(buy(team, pay, plan="pro"))
    pay.refunded(outside, "early_1", 19900)
    assert outcomes(db) == ["waits for early_1"]
    pay.charged(outside, sub, intent="early_1")
    assert left(db) == 0 and payment(db).status == "refunded"
    entries = [e.delta for e in db.execute(select(CreditEntry).order_by(CreditEntry.id)).scalars()]
    assert entries == [50, -50]
    pay.plan_event(outside, sub)
    pay.charged(outside, sub)
    assert left(db) == 50
    # The plan ends; then an old message about it arrives.
    pay.subs[sub]["status"] = "canceled" if pay.name == "stripe" else "cancelled"
    pay.plan_event(outside, sub)
    pay.subs[sub]["status"] = "active"
    pay.plan_event(outside, sub)
    assert db.execute(select(Subscription.status)).scalar_one() == "ended"
    db.rollback()
    assert left(db) == 50  # credits stay


def test_ending_a_plan(team, outside, db, pay):  # noqa: F811
    assert code(team.post("/api/billing/plan/end")) == (409, "no_plan")
    sub = pay.subscribe(buy(team, pay, plan="pro"))
    pay.charged(outside, sub)
    for _ in range(2):
        ended = team.post("/api/billing/plan/end")
        assert ended.json()["my_plan"]["ends_at_period_end"] is True, ended.text
        assert ended.json()["my_plan"]["status"] == "active"
    asked = [p for m, p, _, _ in pay.asked if m == "POST" and p.startswith(f"/subscriptions/{sub}")]
    assert len(asked) == 1 and left(db) == 50


def test_a_plan_payment_of_another_amount(team, outside, db, pay):  # noqa: F811
    sub = pay.subscribe(buy(team, pay, plan="pro"))
    pay.charged(outside, sub, amount=100)
    assert left(db) == 0 and alerts(db) == ["Another amount was paid than the plan costs."]
    with pytest.raises(Wrong, match="Make a new one"):
        op(db, "plan", "pro", "--amount", 100)


def test_two_plans_paid_in_two_tabs(team, outside, db, pay):  # noqa: F811
    one, two = (buy(team, pay, plan="pro") for _ in range(2))
    for ref in (one, two):
        pay.charged(outside, pay.subscribe(ref))
    # Both were paid, so both count, and a person has to look.
    assert left(db) == 100
    assert alerts(db) == ["This company pays for two plans. End one of them."]


# --- refunds ---------------------------------------------------------------------------------------------------


def test_a_refund_takes_the_credits_back(team, outside, db, pay):  # noqa: F811
    ref = buy(team, pay, pack="small")
    pay.paid(outside, ref, intent="p_1")
    pay.refunded(outside, "p_1", 1000, event_id="r1")
    assert left(db) == 7 and payment(db).status == "paid"  # 1000 of 4900: 2.04 credits, rounded up
    pay.refunded(outside, "p_1", 4900, event_id="r2")
    assert left(db) == 0 and payment(db).status == "refunded"
    pay.refunded(outside, "p_1", 1000, event_id="r3")  # an old one, late
    assert left(db) == 0
    assert team.get("/api/billing/receipts").json()[0]["refunded"] is True


def test_credits_that_were_spent_already(team, outside, db, shop):  # noqa: F811
    pay = shop["stripe"]
    pay.paid(outside, buy(team, pay, pack="small"), intent="p_1")
    op(db, "grant", DEFAULT_COMPANY_ID, -8, "--reason", "as if they were spent")
    pay.refunded(outside, "p_1", 4900)
    assert left(db) == -8


def test_the_operator_refunds(team, outside, db, pay):  # noqa: F811
    providers = {pay.name: pay.provider}
    pay.paid(outside, buy(team, pay, pack="small"), intent="p_1")
    row = payment(db)
    said = run(db, ["refund", str(row.id), "--amount", "1000", "--reason", "Sorry"], providers)
    assert said.startswith("USD 10.00 is on its way back") and left(db) == 10
    _, path, fields, _ = pay.asked[-1]
    assert "refund" in path and int(fields["amount"]) == 1000
    for wrong in ([str(uuid.uuid4())], ["x"], [str(row.id), "--amount", "4901"]):
        with pytest.raises(Wrong):
            run(db, ["refund", *wrong, "--reason", "x"], providers)
    with pytest.raises(Wrong, match="not set up"):
        run(db, ["refund", str(row.id), "--reason", "x"], {})


# --- the partner's share --------------------------------------------------------------------------------------------


@pytest.fixture
def partner(db, shop):  # noqa: F811
    row = Company(name="Birch Partners", is_partner=True, commission_bp=1250)
    db.add(row)
    db.flush()
    db.get(Company, DEFAULT_COMPANY_ID).partner_id = row.id
    db.commit()
    return row


def share(db) -> tuple:  # noqa: F811
    db.rollback()
    db.expire_all()
    row = db.execute(select(Commission)).scalar_one()
    return row.status, row.basis_minor, row.amount_minor


def test_the_share_of_a_partner(team, outside, db, pay, partner):  # noqa: F811
    pay.paid(outside, buy(team, pay, pack="small"), intent="p_1")
    assert share(db) == ("due", 4900, 612)  # 12.5% of 49.00, rounded down
    op(db, "partner", "Birch Partners", "--share", "50")
    assert share(db) == ("due", 4900, 612)  # a new share is for new payments
    pay.refunded(outside, "p_1", 900)
    assert share(db) == ("due", 4000, 500)
    pay.refunded(outside, "p_1", 4900)
    assert share(db)[0] == "reversed"


def test_a_share_that_was_settled_is_owed_back(team, outside, db, pay, partner):  # noqa: F811
    pay.paid(outside, buy(team, pay, pack="small"), intent="p_1")
    db.query(Commission).update({"status": "settled"})
    db.commit()
    pay.refunded(outside, "p_1", 1000)
    assert share(db) == ("owed_back", 1000, 125)
    pay.refunded(outside, "p_1", 4900)
    assert share(db) == ("owed_back", 4900, 612)


# --- off, down and odd ---------------------------------------------------------------------------------------------------


def test_off_until_the_keys_are_set(team, db, money_tables):  # noqa: F811
    assert team.app.state.payment_providers == {}
    assert code(team.get("/api/billing/offers")) == (404, "billing_off")
    for name in ("stripe", "razorpay"):
        assert code(team.post(f"/api/payments/{name}/events")) == (404, "not_set_up")
    half = get_settings().model_copy(update={"STRIPE_SECRET_KEY": get_settings().SECRET_KEY})
    assert providers_from(half) == {}  # a key without its webhook secret


def test_a_provider_that_does_not_answer(team, outside, db, pay):  # noqa: F811
    pay.down = True
    refused = team.post("/api/billing/buy", json={"provider": pay.name, "pack": "small"})
    assert code(refused) == (503, "payment_down") and payment(db).status == "failed"
    # While reading a message: the provider sends it again later.
    pay.down = False
    sub = pay.subscribe(buy(team, pay, plan="pro"))
    pay.down = True
    assert code(pay.plan_event(outside, sub, event_id="again")) == (503, "payment_down")
    assert outcomes(db) == []
    pay.down = False
    assert pay.plan_event(outside, sub, event_id="again").status_code == 200
    assert outcomes(db) == ["plan is active"]


def test_messages_that_mean_nothing(outside, db, shop):  # noqa: F811
    stripe, razorpay = shop["stripe"], shop["razorpay"]
    assert stripe.send(outside, "product.created", {}).status_code == 200
    assert razorpay.send(outside, "order.paid", {}).status_code == 200
    assert outcomes(db) == ["nothing to do"] * 2
    assert outside.post(
        "/api/payments/stripe/events", content=b"x" * (1024 * 1024 + 1)
    ).status_code == 413  # fmt: skip


@pytest.mark.parametrize("body", [{}, {"pack": "small", "plan": "pro"}, {"pack": "gold"}])
def test_what_cannot_be_bought(team, shop, body):  # noqa: F811
    answer = team.post("/api/billing/buy", json={"provider": "stripe"} | body)
    assert answer.status_code in (404, 422)


def test_currencies_without_decimals(team, outside, db, shop):  # noqa: F811
    """Stripe wants two zeros behind ISK and UGX."""
    op(db, "pack", "ug", "--credits", 5, "--currency", "UGX", "--amount", 90000, "--active", "yes")
    pay = shop["stripe"]
    ref = buy(team, pay, pack="ug")
    assert pay.sessions[ref]["line_items[0][price_data][unit_amount]"] == "9000000"
    pay.paid(outside, ref)
    assert left(db) == 5
    assert team.get("/api/billing/receipts").json()[0]["amount"] == "UGX 90,000"
