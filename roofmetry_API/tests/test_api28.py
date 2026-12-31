"""API-28: customer accounts and sharing."""

import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.accounts import COOKIE
from app.models import (
    DEFAULT_COMPANY_ID,
    Company,
    CustomerRequest,
    Email,
    LoginSession,
    Membership,
    User,
)
from app.tokens import new_login_token
from tests.test_api14 import confirm
from tests.test_api25 import (  # noqa: F401
    PLACE,
    client_for,
    code,
    company,
    db,
    draw,
    follow,
    no_internet,
    only,
    overture,
    picture,
    release_root,
    send,
    started,
    team,
    token_of,
    visitor,
)

PASSWORD = "correct horse battery"


@pytest.fixture
def person(team, db):  # noqa: F811
    """A signed-in browser with an account of its own."""
    made = []

    def make(role="customer", email=None, at=DEFAULT_COMPANY_ID):
        user = User(email=email or f"{uuid.uuid4().hex[:8]}@example.com", password_hash="x")
        db.add(user)
        db.flush()
        made.append(user.id)
        token, token_hash = new_login_token()
        db.add(Membership(company_id=at, user_id=user.id, role=role))
        db.add(
            LoginSession(
                token_hash=token_hash, user_id=user.id, company_id=at,
                expires_at=text("now() + interval '1 hour'"),
            )
        )  # fmt: skip
        db.commit()
        client = TestClient(team.app, raise_server_exceptions=False)
        client.cookies.set(COOKIE, token)
        client.id, client.email = str(user.id), user.email
        return client

    yield make
    db.rollback()
    db.execute(text("DELETE FROM invites"))
    db.execute(
        text("DELETE FROM users WHERE id = ANY(:ids) OR email = 'kim@example.com'"), {"ids": made}
    )
    db.commit()


def account_link(db) -> str:  # noqa: F811
    db.expire_all()
    [mail] = db.execute(select(Email).where(Email.subject.contains("open your account"))).scalars()
    assert mail.to_email == "kim@example.com" and mail.from_name == "Alder Roofing"
    return re.search(r"/invite#(\S+)", mail.body)[1]


def open_account(visitor, db, token) -> TestClient:  # noqa: F811
    asked = visitor.post("/api/public/follow/account", json={"token": token})
    assert asked.status_code == 202 and asked.text == "null"  # the link is only in the email
    body = {"token": account_link(db), "password": PASSWORD}
    joined = visitor.post("/api/invites/accept", json=body)
    assert joined.status_code == 200, joined.text
    assert joined.json()["user"]["role"] == "customer"
    return visitor


def mine(client) -> dict:
    answer = client.get("/api/my/requests")
    assert answer.status_code == 200, answer.text
    return answer.json()


# --- from visitor to customer ----------------------------------------------------------------


def test_earlier_requests_come_along_after_the_email_is_proved(team, visitor, db, person):  # noqa: F811
    first, _project = started(team, visitor)
    token_of(send(visitor, contact_email="KIM@example.com"))
    token_of(send(visitor, contact_email="lee@example.com"))
    kim = open_account(visitor, db, first)
    seen = mine(kim)
    assert len(seen["requests"]) == 2 and seen["projects"] == []
    assert {r["address"] for r in seen["requests"]} == {"", PLACE["label"]}
    listed = team.get("/api/customers").json()
    assert [(c["email"], c["requests"], c["projects"]) for c in listed] == [
        ("kim@example.com", 2, 1)
    ]
    # A customer is no member of the team.
    assert "kim@example.com" not in team.get("/api/team").text
    assert code(kim.get("/api/projects")) == (403, "not_allowed")
    # The link works once.
    link = account_link(db)
    again = TestClient(team.app).post(
        "/api/invites/accept", json={"token": link, "password": PASSWORD}
    )
    assert code(again) == (404, "invite_not_valid")


def test_the_form_inside_the_app_and_who_sees_a_project(team, visitor, db, person):  # noqa: F811
    kim = person()
    page = kim.get("/api/my/form/page")
    assert page.status_code == 200 and 'data-mine="yes"' in page.text
    assert "frame-ancestors 'self'" in page.headers["content-security-policy"]
    assert code(team.get("/api/my/form/page")) == (403, "not_allowed")
    hosted = visitor.get("/r/alder")
    assert 'data-mine=""' in hosted.text
    assert "frame-ancestors 'none'" in hosted.headers["content-security-policy"]
    _, project = started(team, visitor)
    url = f"/api/projects/{project}/customer"
    assert team.get(url).json() == {"customer_id": None, "email": None}
    team.put(url, json={"customer_id": kim.id})
    assert team.get(url).json() == {"customer_id": kim.id, "email": kim.email}
    assert code(kim.get(url)) == (403, "not_allowed")


def test_asking_does_not_link_anything_yet(team, visitor, db, person):  # noqa: F811
    token = token_of(send(visitor))
    visitor.post("/api/public/follow/account", json={"token": token})
    assert db.execute(select(CustomerRequest.customer_user_id)).scalar_one() is None
    assert mine(person(email="other@example.com"))["requests"] == []
    answers = [
        visitor.post("/api/public/follow/account", json={"token": token}).status_code
        for _ in range(6)
    ]
    assert answers == [202] * 4 + [429] * 2  # nobody's mailbox is flooded


def test_somebody_from_the_team_stays_in_the_team(team, visitor, db, person):  # noqa: F811
    token = token_of(send(visitor))
    staff = person("staff", "kim@example.com")
    db.query(User).filter(User.id == staff.id).update({"password_hash": _hash()})
    db.commit()
    visitor.post("/api/public/follow/account", json={"token": token})
    body = {"token": account_link(db), "password": PASSWORD}
    assert visitor.post("/api/invites/accept", json=body).json()["user"]["role"] == "staff"
    assert db.execute(select(CustomerRequest.customer_user_id)).scalar_one() is None


def _hash():
    from app.accounts import hash_password

    return hash_password(PASSWORD)


# --- their own area ---------------------------------------------------------------------------


def test_a_customer_sends_a_request(team, person, db):  # noqa: F811
    import json

    ann = person(email="ann@example.com")
    form = ann.get("/api/my/form").json()
    assert form["company"] == "Alder Roofing" and form["public_key"]
    body = {
        "products": ["roof"], "contact_name": "Ann", "contact_email": "somebody@else.example",
        "consent": True, "place": PLACE, "building": {"building_id": "home"},
    }  # fmt: skip
    sent = ann.post("/api/my/requests", data={"data": json.dumps(body)})
    assert sent.status_code == 201, sent.text
    assert only(team)["contact_email"] == "ann@example.com"  # the address of the account
    assert [r["id"] for r in mine(ann)["requests"]] == [sent.json()["id"]]
    team.post(f"/api/requests/{sent.json()['id']}/start", json={})
    seen = ann.get(f"/api/my/requests/{sent.json()['id']}").json()
    assert seen["state"] == "in_work"
    for wrong in ("[]", "1", "{", "null", "[" * 9000):
        assert ann.post("/api/my/requests", data={"data": wrong}).status_code == 422


def test_a_customer_downloads_a_finished_report(team, visitor, db, person):  # noqa: F811
    token, project = started(team, visitor)
    kim = open_account(visitor, db, token)
    [row] = mine(kim)["requests"]
    url = f"/api/my/requests/{row['id']}/report/roof"
    assert code(kim.get(url)) == (403, "no_download")
    company(db, customer_reports=True)
    assert code(kim.get(url)) == (409, "not_ready")
    confirm(team, project, draw(team, project))
    assert mine(kim)["requests"][0]["reports"] == ["roof"]
    assert kim.get(url).headers["content-type"] == "application/pdf"
    assert code(kim.get(url.replace("roof", "gutter"))) == (403, "no_download")


# --- sharing --------------------------------------------------------------------------------------


def test_sharing_a_project_and_stopping_it(team, visitor, person, db):  # noqa: F811
    _, project = started(team, visitor, contact_email="lee@example.com")
    ann = person()
    url, share = f"/api/my/projects/{project}/report/roof", f"/api/projects/{project}/customer"
    assert team.put(share, json={"customer_id": ann.id}).json()["email"] == ann.email
    [seen] = mine(ann)["projects"]
    assert (seen["id"], seen["ready"], seen["reports"]) == (project, False, [])
    assert code(ann.get(url)) == (404, "report_not_found")
    revision = draw(team, project)
    confirm(team, project, revision)
    assert mine(ann)["projects"][0]["reports"] == []  # the company has made none yet
    team.post(f"/api/projects/{project}/reports", json={})
    assert mine(ann)["projects"][0] == seen | {"ready": True, "reports": ["roof"]}
    assert ann.get(url).status_code == 200
    draw(team, project)  # changed: the old report is not of this roof any more
    assert mine(ann)["projects"][0]["reports"] == [] and ann.get(url).status_code == 404
    confirm(team, project, revision + 1)
    team.post(f"/api/projects/{project}/reports", json={})
    assert ann.get(url).status_code == 200
    assert team.put(share, json={"customer_id": None}).json() == {
        "customer_id": None,
        "email": None,
    }
    assert mine(ann)["projects"] == [] and ann.get(url).status_code == 404
    done = [e["action"] for e in team.get("/api/audit").json()["entries"]]
    assert done.count("project_shared") == 2


def test_only_a_customer_of_the_company_can_be_given_a_project(team, visitor, person, db):  # noqa: F811
    _, project = started(team, visitor)
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    for somebody in (person("staff"), person("customer", at=other.id)):
        answer = team.put(f"/api/projects/{project}/customer", json={"customer_id": somebody.id})
        assert code(answer) == (404, "customer_not_found")


def test_the_team_invites_and_removes_customers(team, visitor, person, db):  # noqa: F811
    assert team.post("/api/customers", json={"email": "kim@example.com"}).status_code == 202
    assert team.post("/api/customers", json={"email": "kim"}).status_code == 422
    body = {"token": account_link(db), "password": PASSWORD}
    assert visitor.post("/api/invites/accept", json=body).status_code == 200
    [row] = team.get("/api/customers").json()
    assert team.delete(f"/api/customers/{row['id']}").status_code == 204
    assert code(visitor.get("/api/my/requests")) == (401, "not_signed_in")
    assert team.get("/api/customers").json() == []
    assert team.delete(f"/api/customers/{person('staff').id}").status_code == 404


# --- Done when: another id in the address bar -------------------------------------------------------


def test_everything_that_is_not_theirs_is_not_found(team, visitor, person, db):  # noqa: F811
    """Two customers of one company, one of another, and a project shared with nobody."""
    company(db, customer_reports=True)
    token, project = started(team, visitor)
    confirm(team, project, draw(team, project))
    team.post(f"/api/projects/{project}/reports", json={})
    kim = open_account(visitor, db, token)
    [row] = mine(kim)["requests"]
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    strangers = [person(), person(at=other.id)]
    # Kim herself also belongs to another company: signed in there, this is not hers.
    db.add(Membership(company_id=other.id, user_id=_id_of(db, "kim@example.com"), role="customer"))
    db.commit()

    paths = [
        f"/api/my/requests/{row['id']}",
        f"/api/my/requests/{row['id']}/report/roof",
        f"/api/my/projects/{project}/report/roof",
    ]
    for stranger in strangers:
        for path in paths:
            assert stranger.get(path).status_code == 404, path
        assert mine(stranger) == {"requests": [], "projects": []}
        for path in paths:  # and ids that never existed answer the same
            made_up = re.sub(r"[0-9a-f-]{36}", str(uuid.uuid4()), path)
            assert stranger.get(made_up).json() == stranger.get(path).json()
    assert kim.get(paths[0]).status_code == kim.get(paths[1]).status_code == 200
    assert kim.get(paths[2]).status_code == 404  # it is reached through her request

    kim.post("/api/session/company", json={"company_id": str(other.id)})
    assert mine(kim) == {"requests": [], "projects": []}
    assert [kim.get(p).status_code for p in paths] == [404] * 3
    # What belongs to the team is closed for every customer, whatever the id is.
    for path in (f"/api/projects/{project}", f"/api/requests/{row['id']}", "/api/customers"):
        assert strangers[0].get(path).status_code == 403


def _id_of(db, email):  # noqa: F811
    return db.execute(select(User.id).where(User.email == email)).scalar_one()


def test_erasing_a_request_ends_the_link_to_the_account(team, visitor, person, db):  # noqa: F811
    token = token_of(send(visitor))
    kim = open_account(visitor, db, token)
    team.delete(f"/api/requests/{mine(kim)['requests'][0]['id']}")
    assert mine(kim)["requests"] == []
    assert db.execute(text("SELECT count(*) FROM invites")).scalar_one() == 0
    assert follow(visitor, token).status_code == 404
