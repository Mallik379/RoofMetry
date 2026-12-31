"""API-15: team and roles."""

import re
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.accounts import COOKIE, hash_password
from app.main import create_app
from app.models import (
    DEFAULT_COMPANY_ID,
    AuditEntry,
    Company,
    Invite,
    LoginSession,
    Membership,
    User,
)
from app.storage import LocalStorage
from app.tokens import new_login_token
from tests import files
from tests.roofs import GABLE, outline
from tests.test_api2 import upload

PASSWORD = "correct horse battery"
ROLES = ("owner", "manager", "staff", "customer", "partner")
EVERYBODY = set(ROLES)
TEAM = {"owner", "manager", "staff"}
MANAGERS = {"owner", "manager"}
OWNER = {"owner"}
CUSTOMER = {"customer"}
PARTNER = {"partner"}
PLATFORM = "platform staff"  # no role in a company opens it (tests/test_api35.py)
OPEN = None  # also without signing in

# "Who may do what" in docs/prompts/05-backend-more.md, for every route of the app.
# A new route needs its line here.
RULES = {
    "GET /api/health": OPEN,
    "POST /api/auth/signup": OPEN,
    "POST /api/auth/login": OPEN,
    "POST /api/invites/open": OPEN,
    "POST /api/invites/accept": OPEN,
    "POST /api/auth/forgot": OPEN,
    "POST /api/auth/reset": OPEN,
    "GET /api/auth/account": EVERYBODY,
    "POST /api/auth/password": EVERYBODY,
    "POST /api/auth/logout-everywhere": EVERYBODY,
    "POST /api/auth/two-step/start": EVERYBODY,
    "POST /api/auth/two-step/on": EVERYBODY,
    "POST /api/auth/two-step/off": EVERYBODY,
    "POST /api/auth/two-step/recovery-codes": EVERYBODY,
    "GET /api/auth/me": EVERYBODY,
    "POST /api/auth/logout": EVERYBODY,
    "GET /api/companies": EVERYBODY,
    "POST /api/session/company": EVERYBODY,
    "GET /api/address/search": TEAM,
    "GET /api/address/buildings": TEAM,
    "GET /api/address/photo": TEAM,
    "GET /api/projects": TEAM,
    "POST /api/projects": TEAM,
    "POST /api/projects/from-address": TEAM,
    "GET /api/projects/{project_id}": TEAM,
    "DELETE /api/projects/{project_id}": TEAM,
    "PUT /api/projects/{project_id}/page": TEAM,
    "GET /api/projects/{project_id}/image": TEAM,
    "GET /api/projects/{project_id}/second-looks": TEAM,
    "POST /api/projects/{project_id}/second-looks": TEAM,
    "PUT /api/projects/{project_id}/second-looks/{look_id}/decision": TEAM,
    "PUT /api/projects/{project_id}/image": TEAM,
    "POST /api/projects/{project_id}/draft": TEAM,
    "PUT /api/projects/{project_id}/outline": TEAM,
    "POST /api/projects/{project_id}/confirm": TEAM,
    "GET /api/projects/{project_id}/measurements": TEAM,
    "POST /api/projects/{project_id}/prepare": TEAM,
    "GET /api/projects/{project_id}/reports": TEAM,
    "POST /api/projects/{project_id}/reports": TEAM,
    "GET /api/reports/{report_id}/download": TEAM,
    "GET /api/projects/{project_id}/export/{kind}": TEAM,
    "GET /api/projects/{project_id}/checked-values": TEAM,
    "POST /api/projects/{project_id}/checked-values": TEAM,
    "GET /api/projects/{project_id}/takeoffs/{product}": TEAM,
    "PUT /api/projects/{project_id}/takeoffs/{product}": TEAM,
    "GET /api/groups": TEAM,
    "POST /api/groups": TEAM,
    "GET /api/groups/{group_id}": TEAM,
    "DELETE /api/groups/{group_id}": TEAM,
    "POST /api/groups/{group_id}/buildings": TEAM,
    "DELETE /api/groups/{group_id}/buildings/{project_id}": TEAM,
    "POST /api/groups/{group_id}/reports": TEAM,
    "GET /api/projects/{project_id}/proposals": TEAM,
    "GET /api/projects/{project_id}/side-photos": TEAM,
    "GET /api/projects/{project_id}/side-photos/{side}": TEAM,
    "PUT /api/projects/{project_id}/side-photos/{side}": TEAM,
    "DELETE /api/projects/{project_id}/side-photos/{side}": TEAM,
    "GET /api/requests": TEAM,
    "GET /api/requests/{request_id}": TEAM,
    "GET /api/requests/{request_id}/file": TEAM,
    "POST /api/requests/{request_id}/start": TEAM,
    "DELETE /api/requests/{request_id}": TEAM,
    "POST /api/public/{public_key}/requests": OPEN,
    "GET /r/{slug}": OPEN,
    "GET /api/public/embed.js": OPEN,
    "GET /api/public/form.js": OPEN,
    "GET /api/public/form.css": OPEN,
    "GET /api/public/{public_key}/form": OPEN,
    "GET /api/public/{public_key}/info": OPEN,
    "GET /api/public/{public_key}/logo": OPEN,
    "GET /api/public/{public_key}/address/search": OPEN,
    "GET /api/public/{public_key}/address/buildings": OPEN,
    "GET /api/public/{public_key}/address/photo": OPEN,
    "POST /api/public/follow/account": OPEN,
    "GET /api/customers": TEAM,
    "POST /api/customers": TEAM,
    "DELETE /api/customers/{customer_id}": TEAM,
    "GET /api/projects/{project_id}/customer": TEAM,
    "PUT /api/projects/{project_id}/customer": TEAM,
    "GET /api/my/requests": CUSTOMER,
    "POST /api/my/requests": CUSTOMER,
    "GET /api/my/requests/{request_id}": CUSTOMER,
    "GET /api/my/requests/{request_id}/report/{product}": CUSTOMER,
    "GET /api/my/projects/{project_id}/report/{product}": CUSTOMER,
    "GET /api/my/form": CUSTOMER,
    "GET /api/my/form/page": CUSTOMER,
    "GET /api/websites": MANAGERS,
    "POST /api/websites": MANAGERS,
    "PUT /api/websites/page": MANAGERS,
    "POST /api/websites/{website_id}/check": MANAGERS,
    "DELETE /api/websites/{website_id}": MANAGERS,
    "GET /api/websites/{website_id}/plugin": MANAGERS,
    "GET /api/ordering": MANAGERS,
    "PUT /api/ordering": MANAGERS,
    "POST /api/public/follow": OPEN,
    "POST /api/public/follow/logo": OPEN,
    "POST /api/public/follow/photo": OPEN,
    "POST /api/public/follow/report": OPEN,
    "GET /api/team": MANAGERS,
    "PUT /api/team/{user_id}": MANAGERS,
    "DELETE /api/team/{user_id}": MANAGERS,
    "POST /api/team/invites": MANAGERS,
    "DELETE /api/team/invites/{invite_id}": MANAGERS,
    "GET /api/audit": OWNER,
    "GET /api/keys": OWNER,
    "POST /api/keys": OWNER,
    "DELETE /api/keys/{key_id}": OWNER,
    "GET /api/usage": OWNER,
    "GET /api/data": OWNER,
    "POST /api/data/exports": OWNER,
    "GET /api/data/exports/{export_id}/file": OWNER,
    "POST /api/projects/{project_id}/erase": OWNER,
    "GET /api/data/keep": OWNER,
    "PUT /api/data/keep": OWNER,
    "POST /api/data/close": OWNER,
    "POST /api/data/keep-company": OWNER,
    "GET /api/partner": PARTNER,
    "GET /api/platform": PLATFORM,
    "GET /api/platform/checks": PLATFORM,
    "GET /api/platform/checks/{check_name}": PLATFORM,
    "POST /api/platform/checks/{check_name}/run": PLATFORM,
    "GET /api/platform/sources": PLATFORM,
    "GET /api/platform/alerts": PLATFORM,
    "POST /api/platform/alerts/{alert_id}/close": PLATFORM,
    "GET /api/partner/commissions": PARTNER,
    "POST /api/partner/companies": PARTNER,
    "GET /api/payment-accounts": OWNER,
    "POST /api/payment-accounts/stripe/start": OWNER,
    "POST /api/payment-accounts/stripe": OWNER,
    "DELETE /api/payment-accounts/{provider}": OWNER,
    "GET /api/customer-payments": OWNER,
    "DELETE /api/customer-payments/{payment_id}": OWNER,
    "POST /api/projects/{project_id}/payment-link": OWNER,
    "POST /api/public/follow/pay": OPEN,
    "POST /api/public/pay/open": OPEN,
    "POST /api/public/pay": OPEN,
    "GET /api/billing/offers": OWNER,
    "POST /api/billing/buy": OWNER,
    "POST /api/billing/plan/end": OWNER,
    "POST /api/payments/{provider}/events": OPEN,
    "GET /api/billing": OWNER,
    "GET /api/billing/entries": OWNER,
    "GET /api/billing/receipts": OWNER,
    "GET /api/billing/receipts/{payment_id}": OWNER,
    "GET /api/webhooks": OWNER,
    "POST /api/webhooks": OWNER,
    "PUT /api/webhooks/{endpoint_id}": OWNER,
    "DELETE /api/webhooks/{endpoint_id}": OWNER,
    "GET /api/webhooks/{endpoint_id}/deliveries": OWNER,
    "POST /api/webhooks/{endpoint_id}/test": OWNER,
    "POST /api/webhooks/{endpoint_id}/deliveries/{delivery_id}/again": OWNER,
    # Customers see the name and logo of the company too.
    "GET /api/company": EVERYBODY,
    "GET /api/company/logo": EVERYBODY,
    "PUT /api/company": MANAGERS,
    "PUT /api/company/logo": MANAGERS,
    "DELETE /api/company/logo": MANAGERS,
}


@pytest.fixture
def app(engine, tmp_path):
    yield create_app(engine, LocalStorage(tmp_path / "data"))
    with engine.begin() as conn:
        for table in ("projects", "audit_log", "invites", "emails", "users"):
            conn.execute(text(f"DELETE FROM {table}"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})
        conn.execute(text("UPDATE companies SET name = 'My company'"))


@pytest.fixture
def db(engine):
    with Session(engine, expire_on_commit=False) as s:
        yield s


@pytest.fixture
def person(app, db):
    """A signed-in browser of somebody with this role. `.id` and `.email` say who."""

    def make(role: str, company=DEFAULT_COMPANY_ID, name=None):
        email = f"{name or role}-{uuid.uuid4().hex[:6]}@example.com"
        user = User(email=email, password_hash=HASH)
        db.add(user)
        db.flush()
        token, token_hash = new_login_token()
        db.add(Membership(company_id=company, user_id=user.id, role=role))
        ends = datetime.now(UTC) + timedelta(hours=1)
        db.add(
            LoginSession(
                token_hash=token_hash, user_id=user.id, company_id=company, expires_at=ends
            )
        )
        db.commit()
        client = TestClient(app, raise_server_exceptions=False)
        client.cookies.set(COOKIE, token)
        client.id, client.email = str(user.id), email
        return client

    return make


HASH = hash_password(PASSWORD)


def code(answer):
    return answer.status_code, answer.json()["code"]


def invite(client, email="new@example.com", role="staff"):
    return client.post("/api/team/invites", json={"email": email, "role": role})


def link_for(db, email="new@example.com") -> str:
    """The private part of the newest link sent to this person."""
    db.expire_all()
    body = db.execute(
        text("SELECT body FROM emails WHERE lower(to_email) = lower(:e) ORDER BY created_at DESC"),
        {"e": email},
    ).scalars()
    return re.search(r"/invite#(\S+)", body.first()).group(1)


def accept(client, token, password=PASSWORD):
    return client.post("/api/invites/accept", json={"token": token, "password": password})


def members(client) -> dict[str, str]:
    return {m["email"]: m["role"] for m in client.get("/api/team").json()["members"]}


# --- Done when: every route with every role ------------------------------------------------


def test_every_route_has_a_rule(app):
    routes = {
        f"{method.upper()} {path}"
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
    assert routes == set(RULES)


@pytest.mark.parametrize("route", RULES)
def test_every_route_lets_in_who_the_table_says(app, person, db, route):
    # The partner page also needs a company that is a partner (tests/test_api34.py).
    db.execute(text("UPDATE companies SET is_partner = true"))
    db.commit()
    method, path = route.split(" ")
    for name in (
        "project_id",
        "report_id",
        "user_id",
        "invite_id",
        "group_id",
        "request_id",
        "website_id",
        "customer_id",
        "key_id",
        "payment_id",
        "endpoint_id",
        "delivery_id",
        "check_name",
        "alert_id",
        "export_id",
        "look_id",
    ):
        path = path.replace(f"{{{name}}}", str(uuid.uuid4()))
    path = (
        path.replace("{side}", "north")
        .replace("{provider}", "stripe")
        .replace("{kind}", "json")
        .replace("{product}", "gutter")
    )
    let_in = set()
    for role in ROLES:
        answer = person(role).request(method, path)
        assert answer.status_code < 500
        if answer.status_code != 403:
            assert answer.status_code != 401
            let_in.add(role)
        else:
            assert answer.json()["code"] == "not_allowed"
    assert let_in == (set() if RULES[route] is PLATFORM else RULES[route] or EVERYBODY)
    stranger = TestClient(app, raise_server_exceptions=False).request(method, path)
    assert (stranger.status_code == 401) == (RULES[route] is not OPEN)


# --- Done when: the last owner -----------------------------------------------------------------


def test_the_last_owner_stays(person):
    owner, manager = person("owner"), person("manager")
    for role in ("manager", "staff"):
        answer = owner.put(f"/api/team/{owner.id}", json={"role": role})
        assert code(answer) == (409, "last_owner")
    assert code(owner.delete(f"/api/team/{owner.id}")) == (409, "last_owner")
    assert owner.put(f"/api/team/{owner.id}", json={"role": "owner"}).status_code == 200
    assert members(owner) == {owner.email: "owner", manager.email: "manager"}
    # With a second owner it works, and then that one is the last.
    assert owner.put(f"/api/team/{manager.id}", json={"role": "owner"}).status_code == 200
    assert owner.delete(f"/api/team/{owner.id}").status_code == 204
    assert code(manager.delete(f"/api/team/{manager.id}")) == (409, "last_owner")


def test_an_owner_who_is_switched_off_does_not_count(db, person):
    owner, other = person("owner"), person("owner")
    db.execute(text("UPDATE users SET disabled = true WHERE id = :id"), {"id": other.id})
    db.commit()
    assert code(owner.delete(f"/api/team/{owner.id}")) == (409, "last_owner")


def test_two_owners_leaving_at_once_do_not_leave_none(db, person):
    for _ in range(5):
        pair = [person("owner"), person("owner")]
        start = threading.Barrier(2)
        answers = []

        def leave(client, start=start, answers=answers):
            start.wait()
            answers.append(client.delete(f"/api/team/{client.id}").status_code)

        threads = [threading.Thread(target=leave, args=(c,)) for c in pair]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(answers) == [204, 409]
        left = pair[0] if pair[0].get("/api/team").status_code == 200 else pair[1]
        assert list(members(left).values()) == ["owner"]
        db.execute(text("DELETE FROM users"))
        db.commit()


# --- members ---------------------------------------------------------------------------------------


def test_a_manager_cannot_touch_owners_or_make_one(person):
    owner, manager, staff = person("owner"), person("manager"), person("staff")
    refused = (403, "owners_only")
    for who in (staff, manager):
        change = manager.put(f"/api/team/{who.id}", json={"role": "owner"})
        assert code(change) == refused
    assert code(manager.put(f"/api/team/{owner.id}", json={"role": "staff"})) == refused
    assert code(manager.delete(f"/api/team/{owner.id}")) == refused
    assert code(invite(manager, role="owner")) == refused
    row = invite(owner, "boss@example.com", "owner").json()
    assert code(manager.delete(f"/api/team/invites/{row['id']}")) == refused
    assert code(invite(manager, "BOSS@example.com", "staff")) == refused
    assert len(owner.get("/api/team").json()["invites"]) == 1
    assert manager.put(f"/api/team/{staff.id}", json={"role": "manager"}).status_code == 200


def test_somebody_removed_is_out_at_once(person):
    owner, staff = person("owner"), person("staff")
    assert staff.get("/api/projects").status_code == 200
    assert owner.delete(f"/api/team/{staff.id}").status_code == 204
    assert code(staff.get("/api/projects")) == (401, "not_signed_in")
    assert code(owner.delete(f"/api/team/{staff.id}")) == (404, "member_not_found")


def test_a_new_role_counts_at_once(person):
    owner, staff = person("owner"), person("staff")
    assert staff.get("/api/team").status_code == 403
    owner.put(f"/api/team/{staff.id}", json={"role": "manager"})
    assert staff.get("/api/team").status_code == 200


def test_other_companies_stay_apart(db, person):
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    owner, stranger = person("owner"), person("owner", other.id)
    staff = person("staff", other.id)
    sent = invite(stranger, "x@example.com").json()
    assert code(owner.put(f"/api/team/{staff.id}", json={"role": "staff"}))[0] == 404
    assert code(owner.delete(f"/api/team/{staff.id}"))[0] == 404
    assert code(owner.delete(f"/api/team/invites/{sent['id']}")) == (404, "invite_not_found")
    seen = owner.get("/api/team").json()
    assert ([m["email"] for m in seen["members"]], seen["invites"]) == ([owner.email], [])
    assert owner.get("/api/audit").json()["entries"] == []


def test_customers_are_not_part_of_the_team(person):
    owner, customer = person("owner"), person("customer")
    assert members(owner) == {owner.email: "owner"}
    answer = owner.put(f"/api/team/{customer.id}", json={"role": "owner"})
    assert code(answer) == (404, "member_not_found")


# --- invites ---------------------------------------------------------------------------------------


@pytest.fixture
def visitor(app):
    return TestClient(app, raise_server_exceptions=False)


def test_a_new_person_joins_with_an_invite(db, person, visitor):
    owner = person("owner")
    sent = invite(owner, " New@example.com ", "manager")
    assert sent.status_code == 201
    row = sent.json()
    days = datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["created_at"])
    assert days == timedelta(days=7)
    token = link_for(db)
    assert token not in sent.text + owner.get("/api/team").text  # only in the email
    assert len(token) >= 43  # 32 random bytes

    seen = visitor.post("/api/invites/open", json={"token": token}).json()
    assert seen == {
        "company": "My company",
        "email": "New@example.com",
        "role": "manager",
        "has_account": False,
    }
    assert code(accept(visitor, token, "short")) == (422, "password_too_short")
    joined = accept(visitor, token)
    assert joined.status_code == 200
    assert joined.json()["user"]["role"] == "manager"
    assert visitor.get("/api/projects").status_code == 200
    assert members(owner)["New@example.com"] == "manager"
    assert owner.get("/api/team").json()["invites"] == []
    login = {"email": "new@example.com", "password": PASSWORD}
    assert visitor.post("/api/auth/login", json=login).status_code == 200
    # The database never held the link.
    for table in ("invites", "audit_log"):
        assert token not in str(db.execute(text(f"SELECT t::text FROM {table} t")).all())


def test_somebody_with_an_account_uses_their_own_password(db, person, visitor):
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    owner, ann = person("owner"), person("staff", other.id, "ann")
    invite(owner, ann.email.upper())
    token = link_for(db, ann.email)
    seen = visitor.post("/api/invites/open", json={"token": token}).json()
    assert seen["has_account"] is True
    assert code(accept(visitor, token, "another password")) == (401, "wrong_password")
    assert accept(visitor, token).json()["company"]["name"] == "My company"
    rows = visitor.get("/api/companies").json()
    assert [(r["name"], r["role"], r["current"]) for r in rows] == [
        ("Birch", "staff", False),
        ("My company", "staff", True),
    ]
    count = select(User).where(User.email.ilike(ann.email))
    assert len(db.execute(count).scalars().all()) == 1


def test_a_link_is_no_way_to_guess_a_password(db, person, visitor):
    owner, ann = person("owner"), person("customer")
    invite(owner, ann.email)
    token = link_for(db, ann.email)
    answers = [accept(visitor, token, f"wrong password {i}").status_code for i in range(12)]
    assert answers == [401] * 10 + [429] * 2


def test_an_invite_works_once(db, person, visitor):
    invite(person("owner"))
    token = link_for(db)
    assert accept(visitor, token).status_code == 200
    assert code(accept(visitor, token)) == (404, "invite_not_valid")
    assert code(visitor.post("/api/invites/open", json={"token": token}))[0] == 404


def test_an_invite_clicked_twice_at_once_makes_one_account(app, db, person):
    invite(person("owner"))
    token = link_for(db)
    start, answers = threading.Barrier(2), []

    def click():
        client = TestClient(app, raise_server_exceptions=False)
        start.wait()
        answers.append(accept(client, token).status_code)

    threads = [threading.Thread(target=click) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(answers) == [200, 404]
    people = db.execute(select(User).where(User.email == "new@example.com")).scalars().all()
    assert len(people) == 1


@pytest.mark.parametrize("how", ["too old", "withdrawn", "replaced", "made up"])
def test_links_that_do_not_work(db, person, visitor, how):
    owner = person("owner")
    row = invite(owner).json()
    token = link_for(db)
    if how == "too old":
        db.execute(text("UPDATE invites SET expires_at = now()"))
        db.commit()
        assert owner.get("/api/team").json()["invites"] == []
    elif how == "withdrawn":
        assert owner.delete(f"/api/team/invites/{row['id']}").status_code == 204
    elif how == "replaced":
        invite(owner, "NEW@example.com", "manager")
        assert [i["role"] for i in owner.get("/api/team").json()["invites"]] == ["manager"]
    else:
        token = "x"
    assert code(accept(visitor, token)) == (404, "invite_not_valid")


def test_who_cannot_be_invited(person):
    owner = person("owner")
    assert code(invite(owner, owner.email.upper())) == (409, "already_member")
    assert invite(owner, "no email").status_code == 422
    for role in ("customer", "partner", "admin"):
        assert invite(owner, role=role).status_code == 422


def test_a_customer_can_become_a_colleague(db, person, visitor):
    owner, customer = person("owner"), person("customer")
    invite(owner, customer.email, "staff")
    token = link_for(db, customer.email)
    assert accept(visitor, token).json()["user"]["role"] == "staff"


def test_open_invites_are_limited(db, person):
    owner = person("owner")
    for i in range(100):
        db.add(
            Invite(
                company_id=DEFAULT_COMPANY_ID,
                email=f"p{i}@example.com",
                role="staff",
                token_hash=str(i).encode(),
                expires_at=datetime(2036, 1, 1, tzinfo=UTC),
            )
        )
    db.commit()
    assert code(invite(owner)) == (409, "too_many_invites")


# --- several companies ----------------------------------------------------------------------------


def test_switching_between_companies(db, person):
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    ann = person("owner")
    db.add(Membership(company_id=other.id, user_id=uuid.UUID(ann.id), role="staff"))
    db.commit()
    upload(ann, files.picture("PNG"))
    answer = ann.post("/api/session/company", json={"company_id": str(other.id)})
    assert (answer.json()["company"]["name"], answer.json()["user"]["role"]) == ("Birch", "staff")
    assert ann.get("/api/projects").json() == []
    assert ann.get("/api/audit").status_code == 403  # staff there
    back = {"company_id": str(DEFAULT_COMPANY_ID)}
    assert ann.post("/api/session/company", json=back).status_code == 200
    assert len(ann.get("/api/projects").json()) == 1

    third = Company(name="Cedar")
    db.add(third)
    db.commit()
    answer = ann.post("/api/session/company", json={"company_id": str(third.id)})
    assert code(answer) == (404, "company_not_found")


def test_work_comes_before_being_a_customer(db, person, visitor):
    """Somebody who was a customer first still starts in the company they work for."""
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    ann = person("customer")
    db.add(Membership(company_id=other.id, user_id=uuid.UUID(ann.id), role="staff"))
    db.commit()
    me = visitor.post("/api/auth/login", json={"email": ann.email, "password": PASSWORD}).json()
    assert me["company"]["name"] == "Birch"


# --- the activity log ------------------------------------------------------------------------------


def test_what_the_log_holds(db, person, visitor):
    owner, staff = person("owner"), person("staff")
    row = invite(owner).json()
    owner.delete(f"/api/team/invites/{row['id']}")
    invite(owner)
    token = link_for(db)
    accept(visitor, token)
    visitor.post("/api/auth/login", json={"email": "new@example.com", "password": PASSWORD})
    owner.put(f"/api/team/{staff.id}", json={"role": "manager"})
    owner.put(f"/api/team/{staff.id}", json={"role": "manager"})  # nothing changed
    owner.delete(f"/api/team/{staff.id}")
    project = upload(owner, files.picture("PNG"), source_kind="drawing").json()["id"]
    body = {"revision": 0, "outline": outline(GABLE)}
    assert owner.put(f"/api/projects/{project}/outline", json=body).status_code == 200
    for _ in range(2):  # the second time it is the same measurement
        done = owner.post(f"/api/projects/{project}/confirm", json={"revision": 1})
        assert done.status_code in (200, 201), done.text
    assert owner.post(f"/api/projects/{project}/reports", json={}).status_code == 201
    assert owner.delete(f"/api/projects/{project}").status_code == 204

    entries = owner.get("/api/audit").json()["entries"]
    assert [e["action"] for e in entries][::-1] == [
        "invite_sent",
        "invite_withdrawn",
        "invite_sent",
        "invite_accepted",
        "signed_in",
        "role_changed",
        "member_removed",
        "measurement_confirmed",
        "report_made",
        "project_deleted",
    ]
    change = next(e for e in entries if e["action"] == "role_changed")
    assert (change["actor"], change["target"]) == (owner.email, staff.email)
    assert (change["detail"]["before"], change["detail"]["after"]) == ("staff", "manager")
    everything = str(db.execute(text("SELECT t::text FROM audit_log t")).all())
    for secret in (PASSWORD, token, owner.cookies[COOKIE], visitor.cookies[COOKIE]):
        assert secret not in everything

    seen = {m["email"]: m["last_sign_in"] for m in owner.get("/api/team").json()["members"]}
    assert seen["new@example.com"] is not None
    assert seen[owner.email] is None  # signed in by the test itself


def test_a_refused_change_leaves_no_entry(db, person):
    owner = person("owner")
    owner.delete(f"/api/team/{owner.id}")
    assert db.execute(select(AuditEntry)).first() is None


def test_filter_and_pages(db, person):
    owner = person("owner")
    for i in range(7):
        db.add(
            AuditEntry(
                company_id=DEFAULT_COMPANY_ID,
                actor="ann@example.com" if i % 2 else "ben@example.com",
                action="signed_in" if i < 5 else "invite_sent",
                target=str(i),
            )
        )
    db.commit()

    def targets(**query):
        page = owner.get("/api/audit", params=query).json()
        return [e["target"] for e in page["entries"]], page["next_before"]

    first, more = targets(limit=3)
    second, more = targets(limit=3, before=more)
    third, end = targets(limit=3, before=more)
    assert (first, second, third) == (["6", "5", "4"], ["3", "2", "1"], ["0"])
    assert end is None
    assert targets(action="invite_sent") == (["6", "5"], None)
    assert targets(actor="ANN@example.com", action="signed_in") == (["3", "1"], None)
