"""API-33: customers paying the company. Stand-ins for the providers as in test_api32."""

import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, text

from app.models import (
    DEFAULT_COMPANY_ID,
    Company,
    CreditEntry,
    CustomerRequest,
    Email,
    Payment,
    PaymentAccount,
    PaymentEvent,
    Website,
)
from app.payments.customers import connect_state, pay_token
from app.payments.razorpay import Razorpay
from app.payments.stripe import Stripe
from tests.test_api25 import (  # noqa: F401
    client_for,
    code,
    company,
    db,
    follow,
    no_internet,
    only,
    overture,
    picture,
    price,
    release_root,
    send,
    started,
    team,
    token_of,
    visitor,
)
from tests.test_api28 import person  # noqa: F401
from tests.test_api32 import FakeRazorpay, FakeStripe

MINE = {"stripe": "acct_alder", "razorpay": "acc_alder"}
THEIRS = {"stripe": "acct_birch", "razorpay": "acc_birch"}


class ConnectStripe(FakeStripe):
    def __init__(self) -> None:
        super().__init__()
        self.provider = Stripe(
            "sk_test_x", [self.secret, "whsec_connect"], self.ask, client_id="ca_1"
        )
        self.connects_to = "acct_new"

    def ask(self, method, url, headers, body):
        if url.startswith("https://connect.stripe.com/oauth/"):
            assert headers["Authorization"].startswith("Basic ")
            self.asked.append((method, url, dict(parse_qs(body.decode())), headers))
            return 200, {"stripe_user_id": self.connects_to}
        return super().ask(method, url, headers, body)

    def arrives(self, client, ref, account, **more):
        return self.paid(client, ref, account=account, secret="whsec_connect", **more)


class PartnerRazorpay(FakeRazorpay):
    def __init__(self) -> None:
        super().__init__()
        self.provider = Razorpay(
            "rzp_test", "s", self.secret, self.ask, own_account="acc_platform",
            partner_id="partner", partner_secret="p",
        )  # fmt: skip

    def arrives(self, client, ref, account, **more):
        return self.paid(client, ref, account=account, **more)


@pytest.fixture
def shop(team, db):  # noqa: F811
    fakes = {"stripe": ConnectStripe(), "razorpay": PartnerRazorpay()}
    team.app.state.payment_providers = {k: f.provider for k, f in fakes.items()}
    yield fakes
    db.rollback()
    for table in ("payments", "payment_events", "alerts", "payment_accounts"):
        db.execute(text(f"DELETE FROM {table}"))
    db.commit()


@pytest.fixture(params=["stripe", "razorpay"])
def pay(request, shop, db):  # noqa: F811
    """Alder takes payments with this provider, before it starts a request."""
    fake = shop[request.param]
    db.add(
        PaymentAccount(
            company_id=DEFAULT_COMPANY_ID, provider=fake.name, account_ref=MINE[fake.name]
        )
    )
    price(db, "roof", 4900)
    price(db, "drawing", 4900)
    company(db, customer_payment=True)
    return fake


def page(answer) -> str:
    assert answer.status_code == 201, answer.text
    return answer.json()["url"].rsplit("/", 1)[1]


def go_pay(visitor, token) -> str:  # noqa: F811
    return page(visitor.post("/api/public/follow/pay", json={"token": token}))


def state(visitor, token) -> str:  # noqa: F811
    return follow(visitor, token).json()["state"]


def outcomes(db) -> list[str]:  # noqa: F811
    db.rollback()
    db.expire_all()
    rows = db.execute(select(PaymentEvent.outcome).order_by(PaymentEvent.received_at))
    return list(rows.scalars())


def subjects(db) -> list[str]:  # noqa: F811
    db.rollback()
    return list(db.execute(select(Email.subject)).scalars())


@pytest.fixture
def birch(db, pay):  # noqa: F811
    """Another company with its own account and its own request."""
    row = Company(name="Birch", customer_payment=True)
    db.add(row)
    db.flush()
    db.add(PaymentAccount(company_id=row.id, provider=pay.name, account_ref=THEIRS[pay.name]))
    db.add(
        Website(company_id=row.id, kind="page", slug="birch", public_key="birch-key",
                verify_token="y", products=["roof"])
    )  # fmt: skip
    db.commit()
    return row


# --- pay first ----------------------------------------------------------------------------------------


def test_a_request_starts_after_it_is_paid(team, visitor, db, pay):  # noqa: F811
    db.query(Website).update({"auto_prepare": True})
    db.commit()
    token = token_of(send(visitor, picture()))
    seen = follow(visitor, token).json()
    assert (seen["state"], seen["can_pay"], seen["paid"]) == ("waiting_for_payment", True, False)
    # The price was fixed when it was sent.
    db.execute(text("UPDATE customer_prices SET amount_minor = 9900"))
    db.commit()
    ref = go_pay(visitor, token)
    assert state(visitor, token) == "waiting_for_payment" and only(team)["project_id"] is None
    # The money goes to the company's account, and no name or address goes to the provider.
    _, _, fields, headers = pay.asked[-1]
    account = headers.get("Stripe-Account") or headers.get("X-Razorpay-Account")
    assert account == MINE[pay.name] and "4900" in str(fields)
    assert "Kim" not in str(fields) and "Sample St" not in str(fields)

    assert pay.arrives(visitor, ref, MINE[pay.name]).status_code == 200
    seen = follow(visitor, token).json()
    assert (seen["state"], seen["can_pay"], seen["paid"]) == ("in_work", False, True)
    assert only(team)["project_id"] and only(team)["paid_at"]
    assert "A customer paid USD 49.00" in subjects(db)
    # It is not a payment to the platform: no credits and no receipt of ours.
    assert db.query(CreditEntry).count() == 0
    row = db.execute(select(Payment)).scalar_one()
    assert row.kind == "customer" and row.receipt_no is None
    [listed] = team.get("/api/customer-payments").json()
    assert (listed["status"], listed["amount"], listed["link"]) == ("paid", "USD 49.00", None)
    assert code(visitor.post("/api/public/follow/pay", json={"token": token})) == (
        409, "paid_already",
    )  # fmt: skip


def test_without_preparing_by_itself_a_person_starts(team, visitor, db, pay):  # noqa: F811
    token = token_of(send(visitor))
    pay.arrives(visitor, go_pay(visitor, token), MINE[pay.name])
    assert state(visitor, token) == "new"
    row = only(team)
    assert team.post(f"/api/requests/{row['id']}/start", json={}).status_code == 201


# --- Done when: company A can never pay for company B ------------------------------------------------------


def test_a_payment_for_a_never_marks_a_request_of_b(team, visitor, db, pay, birch):  # noqa: F811
    db.execute(
        text(
            "INSERT INTO customer_prices (company_id, product, currency, amount_minor)"
            " VALUES (:id, 'roof', 'USD', 4900)"
        ),
        {"id": birch.id},
    )
    db.commit()
    theirs = token_of(send(visitor, key="birch-key"))
    ours = token_of(send(visitor))
    their_page, our_page = go_pay(visitor, theirs), go_pay(visitor, ours)

    # Alder writes the id of Birch's payment into a payment in Alder's own account. The
    # message is really signed by the provider.
    pay.arrives(visitor, their_page, MINE[pay.name])
    # And the same as a payment in the platform's account, or in one that nobody knows.
    platform = {"stripe": None, "razorpay": "acc_platform"}[pay.name]
    pay.arrives(visitor, their_page, platform)
    pay.arrives(visitor, their_page, "acct_nobody")
    assert outcomes(db) == ["not ours"] * 3
    assert state(visitor, theirs) == state(visitor, ours) == "waiting_for_payment"
    assert db.query(CustomerRequest).filter(CustomerRequest.paid_at.is_not(None)).count() == 0

    # Its own payment marks only its own request.
    pay.arrives(visitor, our_page, MINE[pay.name])
    assert (state(visitor, theirs), state(visitor, ours)) == ("waiting_for_payment", "new")
    pay.arrives(visitor, their_page, THEIRS[pay.name])
    assert state(visitor, theirs) == "new"
    # Nobody sees the payments of the other company.
    assert len(team.get("/api/customer-payments").json()) == 1


def test_a_refund_from_another_account_changes_nothing(team, visitor, db, pay, birch):  # noqa: F811
    token = token_of(send(visitor))
    pay.arrives(visitor, go_pay(visitor, token), MINE[pay.name], intent="p_1")
    more = {"secret": "whsec_connect"} if pay.name == "stripe" else {}
    pay.refunded(visitor, "p_1", 4900, account=THEIRS[pay.name], **more)
    [row] = team.get("/api/customer-payments").json()
    assert row["status"] == "paid"
    pay.refunded(visitor, "p_1", 4900, account=MINE[pay.name], **more)
    [row] = team.get("/api/customer-payments").json()
    assert row["status"] == "refunded"


def test_another_amount_does_not_count(visitor, db, pay):  # noqa: F811
    token = token_of(send(visitor))
    ref = go_pay(visitor, token)
    change = {"amount_total": 100} if pay.name == "stripe" else {"amount": 100}
    pay.arrives(visitor, ref, MINE[pay.name], change=change)
    assert state(visitor, token) == "waiting_for_payment"


def test_a_second_click_and_a_second_payment(team, visitor, db, pay):  # noqa: F811
    token = token_of(send(visitor))
    one, two = go_pay(visitor, token), go_pay(visitor, token)
    assert one != two and db.query(Payment).count() == 1
    if pay.name == "stripe":  # the first page ends; the second still works
        thing = {
            "mode": "payment", "payment_status": "unpaid",
            "metadata": {"payment_id": pay.sessions[one]["metadata[payment_id]"]},
        }  # fmt: skip
        pay.send(visitor, "checkout.session.expired", thing, account=MINE["stripe"],
                 secret="whsec_connect")  # fmt: skip
        assert outcomes(db) == ["still open"]
    pay.arrives(visitor, two, MINE[pay.name])
    assert state(visitor, token) == "new"
    pay.arrives(visitor, one, MINE[pay.name])
    assert outcomes(db)[-1] == "paid twice"
    assert "A customer paid USD 49.00 twice" in subjects(db)


def test_what_cannot_be_paid(visitor, db, pay):  # noqa: F811
    def ask(token):
        return code(visitor.post("/api/public/follow/pay", json={"token": token}))

    token = token_of(send(visitor))
    assert ask("nonsense") == ask(pay_token(uuid.uuid4())) == (404, "request_not_found")
    company(db, customer_payment=False)
    assert ask(token) == (409, "nothing_to_pay")
    company(db, customer_payment=True)
    pay.down = True
    assert ask(token) == (503, "payment_down")
    pay.down = False
    db.execute(text("DELETE FROM payment_accounts"))
    db.commit()
    assert ask(token) == (409, "no_payment_account")
    assert follow(visitor, token).json()["can_pay"] is False


# --- a payment link for one project -----------------------------------------------------------------------------


def test_a_payment_link(team, visitor, db, pay):  # noqa: F811
    project = make_project(team)
    body = {"amount_minor": 25000, "currency": "USD", "email": "kim@example.com"}
    asked = team.post(f"/api/projects/{project}/payment-link", json=body)
    assert asked.status_code == 201, asked.text
    token = asked.json()["link"].split("#")[1]
    mail = db.execute(select(Email).where(Email.subject.contains("payment"))).scalar_one()
    assert mail.to_email == "kim@example.com" and mail.from_name == "Alder Roofing"
    assert token in mail.body and "USD 250.00" in mail.body and "Roofmetry" not in mail.body
    seen = visitor.post("/api/public/pay/open", json={"token": token}).json()
    assert (seen["company"], seen["amount"], seen["state"]) == (
        "Alder Roofing", "USD 250.00", "open",
    )  # fmt: skip
    ref = page(visitor.post("/api/public/pay", json={"token": token}))
    pay.arrives(visitor, ref, MINE[pay.name])
    assert visitor.post("/api/public/pay/open", json={"token": token}).json()["state"] == "paid"
    assert code(visitor.post("/api/public/pay", json={"token": token})) == (409, "paid_already")
    [row] = team.get("/api/customer-payments").json()
    assert row["project_id"] == project and row["status"] == "paid"
    # The link is in no log.
    assert token not in team.get("/api/audit").text


def make_project(team) -> str:  # noqa: F811
    return team.post(
        "/api/projects",
        data={"name": "Kim", "source_kind": "photo"},
        files={"file": ("a.png", picture())},
    ).json()["id"]


def test_withdrawing_a_link(team, visitor, db, pay):  # noqa: F811
    project = make_project(team)
    body = {"amount_minor": 100, "currency": "USD"}
    asked = team.post(f"/api/projects/{project}/payment-link", json=body).json()
    token = asked["link"].split("#")[1]
    assert not any("payment" in s for s in subjects(db))  # no email was given
    assert team.delete(f"/api/customer-payments/{asked['id']}").status_code == 204
    for path in ("/api/public/pay", "/api/public/pay/open"):
        assert code(visitor.post(path, json={"token": token})) == (404, "payment_not_found")
        changed = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
        assert code(visitor.post(path, json={"token": changed})) == (404, "payment_not_found")
    assert code(team.delete(f"/api/customer-payments/{asked['id']}")) == (409, "not_open")


@pytest.mark.parametrize(
    "change",
    [{"amount_minor": 0}, {"amount_minor": 1.5}, {"amount_minor": "100"}, {"currency": "usd"},
     {"email": "kim"}],
)  # fmt: skip
def test_odd_payment_links(team, shop, db, change):  # noqa: F811
    db.add(PaymentAccount(company_id=DEFAULT_COMPANY_ID, provider="stripe", account_ref="a"))
    db.commit()
    body = {"amount_minor": 100, "currency": "USD"} | change
    answer = team.post(f"/api/projects/{make_project(team)}/payment-link", json=body)
    assert answer.status_code == 422


def test_razorpay_takes_rupees_when_both_are_connected(team, visitor, db, shop):  # noqa: F811
    for name, ref in MINE.items():
        db.add(PaymentAccount(company_id=DEFAULT_COMPANY_ID, provider=name, account_ref=ref))
    db.commit()
    project = make_project(team)
    for currency, wanted in (("INR", "razorpay"), ("USD", "stripe")):
        body = {"amount_minor": 100, "currency": currency}
        answer = team.post(f"/api/projects/{project}/payment-link", json=body)
        assert answer.json()["provider"] == wanted


# --- connecting the account ----------------------------------------------------------------------------------------


def test_connecting_a_stripe_account(team, db, shop):  # noqa: F811
    stripe = shop["stripe"]
    assert team.get("/api/payment-accounts").json() == {"accounts": [], "can_connect": ["stripe"]}
    url = urlsplit(team.post("/api/payment-accounts/stripe/start").json()["url"])
    asked = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "connect.stripe.com" and asked["client_id"] == "ca_1"
    assert asked["scope"] == "read_write" and asked["redirect_uri"].endswith("/connected")
    done = team.post("/api/payment-accounts/stripe", json={"code": "ac_1", "state": asked["state"]})
    assert done.json()["accounts"] == [{"provider": "stripe", "account": "acct_new"}]
    # Now "customers pay first" can be switched on, and then the account is needed.
    on = {"products": ["roof"], "prices": {"roof": 4900}, "customer_payment": True}
    assert team.put("/api/ordering", json=on).status_code == 200
    assert code(team.delete("/api/payment-accounts/stripe")) == (409, "still_needed")
    team.put("/api/ordering", json=on | {"customer_payment": False})
    assert team.delete("/api/payment-accounts/stripe").json()["accounts"] == []
    assert stripe.asked[-1][1].endswith("/deauthorize")
    assert stripe.asked[-1][2]["stripe_user_id"] == ["acct_new"]


def test_nobody_connects_an_account_for_somebody_else(team, db, shop, person):  # noqa: F811
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    bob = person("owner", at=birch.id)
    state_of_bob = connect_state(birch.id, uuid.UUID(bob.id))
    url = "/api/payment-accounts/stripe"
    for wrong in (state_of_bob, "x", "", connect_state(DEFAULT_COMPANY_ID, uuid.uuid4())):
        assert code(team.post(url, json={"code": "a", "state": wrong})) == (409, "start_again")
    assert shop["stripe"].asked == []  # the code was not used up
    assert bob.post(url, json={"code": "a", "state": state_of_bob}).status_code == 200
    # One account belongs to one company.
    mine = team.post("/api/payment-accounts/stripe/start").json()["url"]
    state = parse_qs(urlsplit(mine).query)["state"][0]
    assert code(team.post(url, json={"code": "b", "state": state})) == (409, "account_taken")


def test_a_state_ends_after_an_hour(team, db, shop, monkeypatch):  # noqa: F811
    mine = team.post("/api/payment-accounts/stripe/start").json()["url"]
    state = parse_qs(urlsplit(mine).query)["state"][0]
    import time

    now = time.time()
    monkeypatch.setattr("app.payments.customers.time.time", lambda: now + 3700)
    answer = team.post("/api/payment-accounts/stripe", json={"code": "a", "state": state})
    assert code(answer) == (409, "start_again")


def test_access_taken_back_at_stripe(team, visitor, db, shop):  # noqa: F811
    db.add(
        PaymentAccount(company_id=DEFAULT_COMPANY_ID, provider="stripe", account_ref="acct_alder")
    )
    company(db, customer_payment=True)
    gone = "account.application.deauthorized"
    shop["stripe"].send(visitor, gone, {}, account="acct_other", secret="whsec_connect")
    assert team.get("/api/ordering").json()["customer_payment"] is True
    shop["stripe"].send(visitor, gone, {}, account="acct_alder", secret="whsec_connect")
    assert team.get("/api/ordering").json()["customer_payment"] is False
    assert team.get("/api/payment-accounts").json()["accounts"] == []
    assert "Your Stripe account is no longer connected" in subjects(db)


def test_off_without_the_connect_keys(team, visitor, db, shop):  # noqa: F811
    plain = {"stripe": FakeStripe(), "razorpay": FakeRazorpay()}
    plain["stripe"].provider = Stripe("sk", ["one secret"], plain["stripe"].ask)
    team.app.state.payment_providers = {k: f.provider for k, f in plain.items()}
    assert code(team.post("/api/payment-accounts/stripe/start")) == (409, "not_set_up")
    for name, ref in MINE.items():
        db.add(PaymentAccount(company_id=DEFAULT_COMPANY_ID, provider=name, account_ref=ref))
    db.commit()
    body = {"amount_minor": 100, "currency": "USD"}
    answer = team.post(f"/api/projects/{make_project(team)}/payment-link", json=body)
    assert code(answer) == (409, "no_payment_account")
