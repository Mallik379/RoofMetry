"""API-31: credits and receipts."""

import threading
import uuid
from datetime import UTC, datetime

import pypdfium2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app import credits
from app.credits import balance
from app.models import (
    DEFAULT_COMPANY_ID,
    AuditEntry,
    Company,
    CreditEntry,
    Payment,
    Project,
    User,
)
from app.operator import Wrong, run
from app.receipts import give_number, money
from app.settings import get_settings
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
    started,
    team,
    token_of,
    visitor,
)


@pytest.fixture
def money_tables(team, db):  # noqa: F811
    yield
    db.rollback()
    for table in (
        "credit_ledger", "credit_prices", "credit_packs", "plans", "payments", "payment_accounts",
        "audit_log",
    ):  # fmt: skip
        db.execute(text(f"DELETE FROM {table}"))
    db.execute(
        text("UPDATE companies SET is_partner = false, commission_bp = 0, partner_id = NULL")
    )
    db.commit()


@pytest.fixture
def billing(money_tables, monkeypatch):
    on = get_settings().model_copy(
        update={"BILLING_ENABLED": True, "SELLER": "Roof Software Ltd | 1 Main St | Tax 42"}
    )
    monkeypatch.setattr(credits, "get_settings", lambda: on)
    monkeypatch.setattr("app.routes.billing.get_settings", lambda: on)


def op(db, *words) -> str:  # noqa: F811
    said = run(db, [str(w) for w in words])
    db.expire_all()
    return said


def left(db) -> int:  # noqa: F811
    db.rollback()
    return balance(db, DEFAULT_COMPANY_ID)


def ready(team, name="Kim") -> tuple[str, int]:  # noqa: F811
    made = team.post(
        "/api/projects",
        data={"name": name, "source_kind": "photo"},
        files={"file": ("a.png", picture())},
    ).json()["id"]
    return made, draw(team, made)


def grant(db, amount):  # noqa: F811
    op(db, "grant", DEFAULT_COMPANY_ID, amount, "--reason", "test")


# --- Done when: 20 at once with 10 credits ---------------------------------------------------------


def test_twenty_confirmations_at_once_with_ten_credits(team, db, billing):  # noqa: F811
    op(db, "price", "roof", 1)
    grant(db, 10)
    projects = [ready(team, f"Roof {i}") for i in range(20)]
    start, answers = threading.Barrier(20), []

    def go(project, revision):
        client = TestClient(team.app, raise_server_exceptions=False)
        client.cookies.update(team.cookies)
        start.wait()
        answers.append(confirm(client, project, revision))

    threads = [threading.Thread(target=go, args=p) for p in projects]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(a.status_code for a in answers)
    assert codes == [201] * 10 + [402] * 10, [a.text for a in answers if a.status_code > 402]
    assert left(db) == 0
    rows = db.execute(select(CreditEntry).where(CreditEntry.reason == "measurement")).scalars()
    assert [r.delta for r in rows] == [-1] * 10
    # The refused ones are not confirmed, and can be confirmed later.
    states = [p["status"] for p in team.get("/api/projects").json()]
    assert states.count("confirmed") == 10 and states.count("draft") == 10
    refused = next(a for a in answers if a.status_code == 402).json()
    assert (refused["code"], refused["balance"], refused["needed"]) == ("not_enough_credits", 0, 1)


# --- charged once ---------------------------------------------------------------------------------------


def test_correcting_is_free(team, db, billing):  # noqa: F811
    op(db, "price", "roof", 3)
    grant(db, 10)
    project, revision = ready(team)
    assert left(db) == 10  # drawing costs nothing
    confirm(team, project, revision)
    confirm(team, project, revision)  # twice the same
    assert left(db) == 7
    assert confirm(team, project, draw(team, project)).status_code == 201
    assert left(db) == 7
    team.post(f"/api/projects/{project}/reports", json={})
    assert left(db) == 7


def test_a_roof_confirmed_while_it_was_free_stays_free(team, db, billing, monkeypatch):  # noqa: F811
    project, revision = ready(team)
    with monkeypatch.context() as m:
        m.setattr(credits, "billing_on", lambda: False)
        assert confirm(team, project, revision).status_code == 201
    op(db, "price", "roof", 3)
    assert confirm(team, project, draw(team, project)).status_code == 201
    assert left(db) == 0


def test_an_extra_product_costs_at_its_first_report(team, db, billing):  # noqa: F811
    op(db, "price", "roof", 1)
    op(db, "price", "gutter", 2)
    grant(db, 4)
    project, revision = ready(team)
    confirm(team, project, revision)
    root = f"/api/projects/{project}"
    assert team.put(f"{root}/takeoffs/gutter", json={}).status_code == 200
    assert left(db) == 3  # trying it out is free
    for _ in range(2):
        assert team.post(f"{root}/reports", json={"product": "gutter"}).status_code == 201
    assert left(db) == 1
    team.put(f"{root}/takeoffs/fascia", json={})
    assert code(team.post(f"{root}/reports", json={"product": "fascia"})) == (409, "no_price")
    op(db, "price", "fascia", 2)
    refused = team.post(f"{root}/reports", json={"product": "fascia"})
    assert code(refused) == (402, "not_enough_credits")
    assert left(db) == 1 and len(team.get(f"{root}/reports").json()["reports"]) == 2


def test_the_price_of_a_drawing_and_of_a_company(team, db, billing):  # noqa: F811
    op(db, "price", "roof", 5)
    op(db, "price", "drawing", 2)
    grant(db, 10)
    confirm(team, *ready(team))
    assert left(db) == 8  # from an uploaded file
    op(db, "price", "drawing", 1, "--company", DEFAULT_COMPANY_ID)
    confirm(team, *ready(team))
    assert left(db) == 7
    op(db, "price", "drawing", 0, "--company", DEFAULT_COMPANY_ID)
    confirm(team, *ready(team))
    assert left(db) == 7
    op(db, "price", "drawing", "none", "--company", DEFAULT_COMPANY_ID)
    confirm(team, *ready(team))
    assert left(db) == 5


def test_a_customer_is_not_told_about_credits(team, visitor, db, billing):  # noqa: F811
    op(db, "price", "roof", 1)
    op(db, "price", "gutter", 5)
    grant(db, 1)
    company(db, customer_reports=True)
    token, project = started(team, visitor, products=["roof", "gutter"])
    confirm(team, project, draw(team, project))
    team.put(f"/api/projects/{project}/takeoffs/gutter", json={})
    body = {"token": token, "product": "gutter"}
    answer = visitor.post("/api/public/follow/report", json=body)
    assert code(answer) == (409, "not_ready") and "credit" not in answer.text


# --- off ------------------------------------------------------------------------------------------------


def test_everything_is_free_while_it_is_off(team, db, money_tables):  # noqa: F811
    assert get_settings().BILLING_ENABLED is False
    op(db, "price", "roof", 5)
    assert confirm(team, *ready(team)).status_code == 201
    assert left(db) == 0 and db.query(CreditEntry).count() == 0
    assert team.get("/api/billing").json() == {"enabled": False, "balance": 0, "prices": {}}
    for path in ("entries", "receipts", f"receipts/{uuid.uuid4()}"):
        assert code(team.get(f"/api/billing/{path}")) == (404, "billing_off")


# --- what the owner sees ------------------------------------------------------------------------------------


def test_balance_prices_and_movements(team, db, billing):  # noqa: F811
    op(db, "price", "roof", 2)
    op(db, "price", "gutter", 1)
    grant(db, 10)
    project, revision = ready(team, "Kim's house")
    confirm(team, project, revision)
    seen = team.get("/api/billing").json()
    assert seen == {"enabled": True, "balance": 8, "prices": {"roof": 2, "gutter": 1}}
    page = team.get("/api/billing/entries?limit=1").json()
    [row] = page["entries"]
    assert (row["delta"], row["reason"], row["product"]) == (-2, "measurement", "roof")
    assert (row["project_id"], row["project_name"]) == (project, "Kim's house")
    older = team.get(f"/api/billing/entries?before={page['next_before']}").json()
    assert [(e["delta"], e["reason"]) for e in older["entries"]] == [(10, "grant")]
    assert older["next_before"] is None
    team.delete(f"/api/projects/{project}")
    [row, _] = team.get("/api/billing/entries").json()["entries"]
    assert row["delta"] == -2 and row["project_id"] is None and row["project_name"] is None


def paid(db, company_id=DEFAULT_COMPANY_ID, **values) -> Payment:  # noqa: F811
    row = Payment(
        **{
            "company_id": company_id, "kind": "platform", "provider": "stripe",
            "provider_ref": f"pi_{uuid.uuid4().hex}", "currency": "USD", "amount_minor": 123456,
            "credits": 250, "status": "paid", "paid_at": datetime(2026, 12, 30, tzinfo=UTC),
        } | values
    )  # fmt: skip
    db.add(row)
    db.flush()
    give_number(db, row)
    db.commit()
    return row


def test_receipts(team, db, billing):  # noqa: F811
    first, second = paid(db), paid(db, status="refunded")
    assert second.receipt_no == first.receipt_no + 1
    number = first.receipt_no
    give_number(db, first)
    assert first.receipt_no == number  # for ever
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    theirs = paid(db, birch.id)
    db.add(Payment(company_id=DEFAULT_COMPANY_ID, kind="platform", provider="stripe",
                   currency="USD", amount_minor=1))  # not paid yet  # fmt: skip
    db.commit()
    listed = team.get("/api/billing/receipts").json()
    assert [(r["number"], r["refunded"]) for r in listed] == [(number + 1, True), (number, False)]
    pdf = team.get(f"/api/billing/receipts/{first.id}")
    assert pdf.headers["content-type"] == "application/pdf"
    words = pypdfium2.PdfDocument(pdf.content)[0].get_textpage().get_text_range()
    for part in (f"Receipt {number}", "Roof Software Ltd", "Tax 42", "Alder Roofing", "250 credits",
                 "USD 1,234.56", "December 30, 2026", first.provider_ref):  # fmt: skip
        assert part in words, part
    assert "refunded" not in words
    again = team.get(f"/api/billing/receipts/{second.id}").content
    assert "refunded" in pypdfium2.PdfDocument(again)[0].get_textpage().get_text_range()
    assert code(team.get(f"/api/billing/receipts/{theirs.id}")) == (404, "receipt_not_found")


@pytest.mark.parametrize(
    ("currency", "amount", "words"),
    [("USD", 5, "USD 0.05"), ("INR", 250000, "INR 2,500.00"), ("JPY", 1500, "JPY 1,500"),
     ("KWD", 1234, "KWD 1.234"), ("EUR", -999, "EUR -9.99")],
)  # fmt: skip
def test_amounts_in_words(currency, amount, words):
    assert money(currency, amount) == words


# --- the operator command ---------------------------------------------------------------------------------------


def test_grants_and_giving_back(team, db, billing):  # noqa: F811
    op(db, "price", "roof", 4)
    assert "now has 10 credits" in op(db, "grant", "alder roofing", 10, "--reason", "Welcome")
    project, revision = ready(team)
    confirm(team, project, revision)
    back = ("give-back", "Alder Roofing", project, "--reason", "The photo was old")
    assert "now has 10" in op(db, *back)
    for wrong in (back, ("give-back", "Alder Roofing", uuid.uuid4(), "--reason", "x"),
                  ("give-back", "Alder Roofing", "nonsense", "--reason", "x"),
                  ("grant", "Alder Roofing", -11, "--reason", "x"),
                  ("grant", "Alder Roofing", 5, "--reason", " "),
                  ("grant", "Alder Roofing", 0, "--reason", "x"),
                  ("grant", "Nobody Ltd", 5, "--reason", "x")):  # fmt: skip
        with pytest.raises(Wrong):
            op(db, *wrong)
    assert left(db) == 10
    op(db, "grant", "Alder Roofing", -10, "--reason", "A mistake")
    # Confirming it again after that is still free.
    assert confirm(team, project, draw(team, project)).status_code == 201 and left(db) == 0
    told = [
        (e["actor"], e["action"], e["target"]) for e in team.get("/api/audit").json()["entries"]
    ]
    assert ("operator", "credits_returned", "The photo was old") in told


def test_two_companies_with_one_name(team, db, billing):  # noqa: F811
    db.add_all([Company(name="Twin"), Company(name="twin")])
    db.commit()
    with pytest.raises(Wrong, match="Use the id"):
        op(db, "grant", "Twin", 1, "--reason", "x")
    assert "Twin" in op(db, "companies", "twin")


def test_packs_and_plans(team, db, billing):  # noqa: F811
    with pytest.raises(Wrong, match="--credits"):
        op(db, "pack", "small", "--currency", "usd")
    said = op(db, "pack", "small", "--credits", 10, "--currency", "usd", "--amount", 4900)
    assert said == "Pack small: 10 credits, 4900 USD, not for sale."
    assert "for sale" in op(db, "pack", "small", "--active", "yes")
    for wrong in (("--currency", "US"), ("--amount", 0), ("--credits", -1)):
        with pytest.raises(Wrong):
            op(db, "pack", "small", *wrong)
    said = op(
        db, "plan", "pro", "--title", "Pro", "--period", "month", "--credits", 50, "--currency",
        "USD", "--amount", 19900, "--stripe-price", "price_1", "--active", "yes",
    )  # fmt: skip
    assert said == "Plan pro: 50 credits every month, 19900 USD, for sale."


def test_staff_partners_and_accounts(team, db, billing):  # noqa: F811
    person = db.execute(select(User)).scalars().first()
    said = op(db, "staff", person.email.upper(), "admin")
    assert "two-step" in said and person.platform_role == "admin"
    op(db, "staff", person.email, "none")
    assert person.platform_role is None
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    with pytest.raises(Wrong, match="not a partner"):
        op(db, "partner", "Birch", "--of", "Alder Roofing")
    op(db, "partner", "Alder Roofing", "--share", "12.5")
    assert db.get(Company, DEFAULT_COMPANY_ID).commission_bp == 1250
    op(db, "partner", "Birch", "--of", "Alder Roofing")
    assert db.get(Company, birch.id).partner_id == DEFAULT_COMPANY_ID
    for wrong in ("101", "-1", "1.234", "ten", ""):
        with pytest.raises((Wrong, SystemExit)):
            op(db, "partner", "Birch", f"--share={wrong}")
    op(db, "account", "Birch", "stripe", "acct_1")
    with pytest.raises(Wrong, match="Another company"):
        op(db, "account", "Alder Roofing", "stripe", "acct_1")
    op(db, "account", "Birch", "stripe", "none")
    op(db, "account", "Alder Roofing", "stripe", "acct_1")


def test_a_refused_command_changes_nothing(team, db, billing):  # noqa: F811
    before = db.query(AuditEntry).count()
    with pytest.raises(Wrong):
        op(db, "grant", "Alder Roofing", -5, "--reason", "x")
    db.rollback()
    assert db.query(AuditEntry).count() == before and db.query(Project).count() == 0
