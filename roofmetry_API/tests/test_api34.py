"""API-34: partners."""

import uuid

import pytest
from sqlalchemy import select, text

from app.models import DEFAULT_COMPANY_ID, Commission, Company, Email, Invite, Payment
from app.operator import Wrong
from tests.test_api14 import confirm
from tests.test_api25 import (  # noqa: F401
    client_for,
    code,
    company,
    db,
    draw,
    no_internet,
    overture,
    picture,
    release_root,
    team,
    visitor,
)
from tests.test_api28 import PASSWORD, person  # noqa: F401
from tests.test_api31 import billing, money_tables, op  # noqa: F401
from tests.test_api32 import buy, outside, share, shop  # noqa: F401


@pytest.fixture
def birch(db, shop):  # noqa: F811
    """A partner with 12.5%, who brought Alder Roofing."""
    row = Company(name="Birch Partners", is_partner=True, commission_bp=1250)
    db.add(row)
    db.flush()
    company(db, partner_id=row.id)
    return row


@pytest.fixture
def bob(birch, person):  # noqa: F811
    return person("partner", at=birch.id)


SECRETS = ("Kim Private", "12 E Sample St", "kim@example.com", "Order 1001", "the customer")


# --- Done when: no address, no customer, no project ------------------------------------------------------


def test_a_partner_sees_numbers_and_nothing_else(team, outside, db, shop, bob):  # noqa: F811
    op(db, "price", "roof", 0)
    made = [
        team.post(
            "/api/projects",
            data={"name": "Kim Private", "source_kind": "photo", "address": "12 E Sample St"},
            files={"file": ("a.png", picture())},
        ).json()["id"]
        for _ in range(3)
    ]
    for project in made[:2]:
        confirm(team, project, draw(team, project))
    confirm(team, made[0], draw(team, made[0]))  # corrected: still one measurement
    team.post(f"/api/projects/{made[0]}/reports", json={"customer": "the customer"})
    shop["stripe"].paid(outside, buy(team, shop["stripe"], pack="small"), intent="p_1")

    seen = bob.get("/api/partner").json()
    [row] = seen["companies"]
    assert (row["name"], row["measurements"], row["measurements_30_days"]) == (
        "Alder Roofing", 2, 2,
    )  # fmt: skip
    assert seen["share_percent"] == 12.5
    assert seen["totals"] == [
        {"state": "due", "currency": "USD", "amount_minor": 612, "amount": "USD 6.12"}
    ]
    [one] = bob.get("/api/partner/commissions").json()
    assert (one["company"], one["amount"], one["state"]) == ("Alder Roofing", "USD 6.12", "due")
    # Whatever a partner can open, none of it is in there.
    payment = db.execute(select(Payment.id)).scalar_one()
    answers = [bob.get(p) for p in ("/api/partner", "/api/partner/commissions", "/api/auth/me")]
    for answer in answers:
        assert answer.status_code == 200
        for secret in (
            *SECRETS,
            *made,
            str(payment),
            "p_1",
            team.get("/api/auth/me").json()["user"]["email"],
        ):
            assert secret not in answer.text, secret


def test_every_other_address_is_closed(team, db, bob):  # noqa: F811
    project = team.post(
        "/api/projects",
        data={"name": "A", "source_kind": "photo"},
        files={"file": ("a.png", picture())},
    ).json()["id"]
    for path in (
        "projects", f"projects/{project}", "requests", "customers", "groups", "team",
        "audit", "billing", "customer-payments", "keys", "my/requests",
        f"projects/{project}/reports", "address/search?q=12+Sample",
    ):  # fmt: skip
        assert bob.get(f"/api/{path}").status_code == 403, path


def test_a_partner_does_not_see_companies_of_others(db, bob, person):  # noqa: F811
    cedar = Company(name="Cedar", is_partner=True)
    db.add(cedar)
    db.commit()
    other = person("partner", at=cedar.id)
    assert other.get("/api/partner").json()["companies"] == []
    assert other.get("/api/partner/commissions").json() == []
    assert len(bob.get("/api/partner").json()["companies"]) == 1


def test_a_partnership_that_ended(db, bob):  # noqa: F811
    op(db, "partner", "Birch Partners", "--share", "none")
    assert code(bob.get("/api/partner")) == (403, "no_partner")
    body = {"company_name": "New", "owner_email": "x@example.com"}
    assert code(bob.post("/api/partner/companies", json=body)) == (403, "no_partner")


# --- adding a company ----------------------------------------------------------------------------------------


def test_adding_a_company(team, visitor, db, bob, birch):  # noqa: F811
    body = {"company_name": " Dale  Roofs ", "owner_email": "kim@example.com"}
    added = bob.post("/api/partner/companies", json=body)
    assert added.status_code == 201 and added.json()["name"] == "Dale Roofs"
    assert "token" not in added.text and "invite" not in added.text
    mail = db.execute(select(Email).where(Email.to_email == "kim@example.com")).scalar_one()
    token = mail.body.split("/invite#")[1].split()[0]
    joined = visitor.post("/api/invites/accept", json={"token": token, "password": PASSWORD})
    assert joined.json()["user"]["role"] == "owner", joined.text
    dale = db.execute(select(Company).where(Company.name == "Dale Roofs")).scalar_one()
    assert dale.partner_id == birch.id
    assert visitor.get("/api/projects").json() == []
    # The partner has no way into it.
    answer = bob.post("/api/session/company", json={"company_id": str(dale.id)})
    assert code(answer) == (404, "company_not_found")


@pytest.mark.parametrize("change", [{"company_name": " "}, {"company_name": "x" * 121},
                                    {"owner_email": "kim"}])  # fmt: skip
def test_a_company_that_cannot_be_added(db, bob, change):  # noqa: F811
    body = {"company_name": "Dale", "owner_email": "kim@example.com"} | change
    assert bob.post("/api/partner/companies", json=body).status_code == 422
    assert db.query(Invite).count() == 0


def test_twenty_companies_a_day(db, bob, team):  # noqa: F811
    codes = [
        bob.post(
            "/api/partner/companies",
            json={"company_name": f"C{i}", "owner_email": f"c{i}@example.com"},
        ).status_code
        for i in range(21)
    ]
    assert codes == [201] * 20 + [429]


# --- settling ----------------------------------------------------------------------------------------------------


def settle(db, amount):  # noqa: F811
    return op(db, "settle", "Birch Partners", "usd", amount, "--reason", "transfer 7")


def test_settling(team, outside, db, shop, bob):  # noqa: F811
    pay = shop["stripe"]
    for intent in ("p_1", "p_2"):
        pay.paid(outside, buy(team, pay, pack="small"), intent=intent)
    assert "smallest unit 1224" in op(db, "commissions", "Birch Partners")
    with pytest.raises(Wrong, match="The open amount is 1224"):
        settle(db, 612)
    db.rollback()
    assert settle(db, 1224) == "2 settled, USD 12.24 in all."
    with pytest.raises(Wrong, match="Nothing is open"):
        settle(db, 0)
    # One is refunded, a new one comes in: the next time only the difference is paid.
    pay.refunded(outside, "p_1", 4900)
    pay.paid(outside, buy(team, pay, pack="small"), intent="p_3")
    pay.refunded(outside, "p_3", 900)
    states = {t["state"]: t["amount_minor"] for t in bob.get("/api/partner").json()["totals"]}
    assert states == {"settled": 612, "owed_back": 612, "due": 500}
    assert "2 settled, USD -1.12" in settle(db, -112)
    states = {t["state"]: t["amount_minor"] for t in bob.get("/api/partner").json()["totals"]}
    assert states == {"settled": 612 + 500, "reversed": 612}


def test_a_second_refund_after_settling(team, outside, db, shop, bob):  # noqa: F811
    """What was returned once is never asked for again."""
    pay = shop["razorpay"]
    pay.paid(outside, buy(team, pay, pack="small"), intent="p_1")
    settle(db, 612)
    pay.refunded(outside, "p_1", 1000)
    pay.refunded(outside, "p_1", 1000)  # in another message
    assert share(db) == ("owed_back", 1000, 125)
    settle(db, -125)
    assert share(db) == ("settled", 3900, 487)
    pay.refunded(outside, "p_1", 4900)
    assert share(db) == ("owed_back", 3900, 487)
    settle(db, -487)
    assert share(db)[0] == "reversed"


def test_who_sees_the_partner_page(team, db, birch, person):  # noqa: F811
    ann = person("staff")
    assert code(ann.get("/api/partner")) == (403, "not_allowed")
    said = op(db, "partner-user", ann.email, "Birch Partners")
    assert "sees the partner page" in said
    ann.post("/api/session/company", json={"company_id": str(birch.id)})
    assert ann.get("/api/partner").status_code == 200
    for wrong in ((ann.email, "Alder Roofing"), ("nobody@example.com", "Birch Partners")):
        with pytest.raises(Wrong):
            op(db, "partner-user", *wrong)
    # The owner of a company with projects would lose the way to them.
    dale = Company(name="Dale", is_partner=True)
    db.add(dale)
    db.commit()
    owner = person("owner", at=dale.id)
    owner.post(
        "/api/projects",
        data={"name": "A", "source_kind": "photo"},
        files={"file": ("a.png", picture())},
    )
    with pytest.raises(Wrong, match="has projects"):
        op(db, "partner-user", owner.email, "Dale")


def test_the_books_keep_the_commission_of_a_closed_company(db, birch, shop):  # noqa: F811
    row = Payment(
        id=uuid.uuid4(), company_id=DEFAULT_COMPANY_ID, kind="platform", provider="stripe",
        currency="USD", amount_minor=100, status="paid",
    )  # fmt: skip
    db.add(row)
    db.flush()
    db.add(
        Commission(payment_id=row.id, partner_id=birch.id, company_id=None, currency="USD",
                   basis_minor=100, rate_bp=1000, amount_minor=10)
    )  # fmt: skip
    db.commit()
    assert "USD 0.10" in op(db, "commissions", "Birch Partners")
    db.execute(text("DELETE FROM commissions"))
    db.commit()
