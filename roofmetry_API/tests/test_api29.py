"""API-29: the API for other software."""

import ast
import json
import re
import threading
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app import accounts
from app.accounts import COOKIE
from app.models import (
    DEFAULT_COMPANY_ID,
    ApiKey,
    ApiUsage,
    Company,
    IdempotencyKey,
    LoginSession,
    Membership,
    Project,
    User,
)
from app.routes.v1 import ROUTES
from app.tokens import hash_token, new_login_token
from tests.test_api14 import confirm
from tests.test_api25 import (  # noqa: F401
    PLACE,
    client_for,
    code,
    db,
    draw,
    no_internet,
    overture,
    picture,
    release_root,
    team,
)

ALL = ["projects:read", "projects:write", "address:read"]
ORDER = {**PLACE, "name": "Order 1001", "building_id": "home"}


@pytest.fixture
def owner(team, db):  # noqa: F811
    yield team
    db.rollback()
    for table in ("api_keys", "api_usage", "idempotency_keys", "building_groups"):
        db.execute(text(f"DELETE FROM {table}"))
    db.execute(text("DELETE FROM users WHERE email LIKE '%@keys.example'"))
    db.commit()


def make(owner, scopes=ALL, name="Office") -> dict:
    made = owner.post("/api/keys", json={"name": name, "scopes": scopes})
    assert made.status_code == 201, made.text
    return made.json()


def with_key(owner, key: str, **headers) -> TestClient:
    client = TestClient(owner.app, raise_server_exceptions=False)
    client.headers["Authorization"] = f"Bearer {key}"
    client.headers.update(headers)
    return client


@pytest.fixture
def shop(owner):
    return with_key(owner, make(owner)["key"])


def member(db, app, role="owner", company_id=DEFAULT_COMPANY_ID):  # noqa: F811
    user = User(email=f"{uuid.uuid4().hex[:8]}@keys.example", password_hash="x")
    db.add(user)
    db.flush()
    token, token_hash = new_login_token()
    db.add(Membership(company_id=company_id, user_id=user.id, role=role))
    db.add(
        LoginSession(
            token_hash=token_hash, user_id=user.id, company_id=company_id,
            expires_at=func.now() + timedelta(hours=1),
        )
    )  # fmt: skip
    db.commit()
    client = TestClient(app, raise_server_exceptions=False)
    client.cookies.set(COOKIE, token)
    client.id = user.id
    return client


def order(client, key=None, **change):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post("/api/v1/projects/from-address", json=ORDER | change, headers=headers)


def projects(db) -> int:  # noqa: F811
    db.expire_all()
    return db.execute(select(func.count()).select_from(Project)).scalar_one()


# --- Done when: two identical orders at the same moment ----------------------------------------


@pytest.mark.parametrize("how_many", [2, 6])
def test_identical_orders_at_the_same_moment_create_one_project(owner, db, how_many):  # noqa: F811
    key = make(owner)["key"]
    start, answers = threading.Barrier(how_many), []

    def send():
        client = with_key(owner, key)
        start.wait()
        answers.append(order(client, "order-1001"))

    threads = [threading.Thread(target=send) for _ in range(how_many)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [a.status_code for a in answers] == [202] * how_many, [a.text for a in answers]
    assert all(a.json() == answers[0].json() for a in answers) and projects(db) == 1
    assert sum("idempotent-replay" in a.headers for a in answers) == how_many - 1


def test_the_same_key_later(owner, shop, db):  # noqa: F811
    first = order(shop, "a")
    again = order(shop, "a")
    assert first.status_code == again.status_code == 202 and first.json() == again.json()
    assert again.headers["idempotent-replay"] == "true"
    # The same content in another order and with other spaces.
    turned = json.dumps(dict(reversed(ORDER.items())), indent=3)
    more = {"Idempotency-Key": "a", "Content-Type": "application/json"}
    same = shop.post("/api/v1/projects/from-address", content=turned, headers=more)
    assert same.json() == first.json()
    assert code(order(shop, "a", name="Other")) == (409, "idempotency_key_reused")
    assert projects(db) == 1
    assert order(shop, "b").status_code == order(shop).status_code == 202
    assert projects(db) == 3


def test_an_upload_sent_twice(shop, db):  # noqa: F811
    def send(data, name="Lot 7"):
        return shop.post(
            "/api/v1/projects",
            data={"name": name, "source_kind": "photo"},
            files={"file": ("plan.png", data)},
            headers={"Idempotency-Key": "plan-7"},
        )

    photo = picture()
    first = send(photo)
    assert first.status_code == 201, first.text
    assert send(photo).json() == first.json() and projects(db) == 1
    assert code(send(photo, "Lot 8")) == (409, "idempotency_key_reused")
    assert code(send(photo + b" ")) == (409, "idempotency_key_reused")


def test_after_an_error_the_key_is_free_again(shop, db):  # noqa: F811
    assert order(shop, "a", lat=999).status_code == 422
    assert order(shop, "a").status_code == 202
    assert projects(db) == 1


def test_an_order_left_halfway(owner, shop, db, monkeypatch):  # noqa: F811
    """The server stopped in the middle: at first the key is taken, later it is free."""
    monkeypatch.setattr("app.only_once.WAIT_S", 0.4)
    order(shop, "a")
    db.query(IdempotencyKey).update({"status_code": None, "response": None})
    db.commit()
    waiting = order(shop, "a")
    assert code(waiting) == (409, "still_working") and waiting.headers["retry-after"] == "5"
    db.query(IdempotencyKey).update({"created_at": func.now() - timedelta(minutes=11)})
    db.commit()
    assert order(shop, "a").status_code == 202


def test_the_key_belongs_to_the_company_and_needs_the_right(owner, shop, db):  # noqa: F811
    assert order(shop, "a").status_code == 202
    reader = with_key(owner, make(owner, ["projects:read"])["key"])
    assert code(order(reader, "a")) == (403, "scope_missing")
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    bob = member(db, owner.app, company_id=birch.id)
    theirs = with_key(owner, make(bob)["key"])
    answer = order(theirs, "a", name="Birch 1")
    assert answer.status_code == 202 and answer.json()["name"] == "Birch 1"
    for bad in ("", "x" * 201, "a\tb"):
        sent = shop.post(
            "/api/v1/projects/from-address", json=ORDER, headers={"Idempotency-Key": bad}
        )
        assert code(sent) == (422, "bad_idempotency_key")


# --- keys --------------------------------------------------------------------------------------


def test_a_key_is_shown_once_and_stored_as_a_hash(owner, db):  # noqa: F811
    made = make(owner)
    assert made["key"].startswith("rk_") and made["key"].startswith(made["starts_with"])
    listed = owner.get("/api/keys")
    assert made["key"] not in listed.text and "secret" not in listed.text
    assert listed.json()[0]["works"] is True and listed.json()[0]["last_used_at"] is None
    assert db.execute(select(ApiKey.secret_hash)).scalar_one() == hash_token(made["key"])
    assert made["key"] not in owner.get("/api/audit").text
    for body in ({"name": " ", "scopes": ALL}, {"name": "a", "scopes": []},
                 {"name": "a", "scopes": ["everything"]}):  # fmt: skip
        assert owner.post("/api/keys", json=body).status_code == 422


def test_a_stopped_key_ends_at_once(owner):
    made = make(owner)
    shop = with_key(owner, made["key"])
    assert shop.get("/api/v1/projects").status_code == 200
    assert owner.delete(f"/api/keys/{made['id']}").status_code == 204
    assert code(shop.get("/api/v1/projects")) == (401, "key_not_valid")
    [row] = owner.get("/api/keys").json()
    assert row["works"] is False and row["last_used_at"] is not None


def test_a_key_stops_with_its_maker(owner, db):  # noqa: F811
    carl = member(db, owner.app)
    shop = with_key(owner, make(carl)["key"])
    assert shop.get("/api/v1/projects").status_code == 200
    # Switched off for a while.
    db.query(User).filter(User.id == carl.id).update({"disabled": True})
    db.commit()
    assert code(shop.get("/api/v1/projects")) == (401, "key_not_valid")
    db.query(User).filter(User.id == carl.id).update({"disabled": False})
    db.commit()
    assert shop.get("/api/v1/projects").status_code == 200
    assert owner.delete(f"/api/team/{carl.id}").status_code == 204
    assert code(shop.get("/api/v1/projects")) == (401, "key_not_valid")
    # Coming back does not bring the key back.
    db.add(Membership(company_id=DEFAULT_COMPANY_ID, user_id=carl.id, role="owner"))
    db.commit()
    assert code(shop.get("/api/v1/projects")) == (401, "key_not_valid")


@pytest.mark.parametrize("role", ["customer", "partner"])
def test_a_key_has_no_more_rights_than_its_maker(owner, db, role):  # noqa: F811
    carl = member(db, owner.app)
    shop = with_key(owner, make(carl)["key"])
    db.query(Membership).filter(Membership.user_id == carl.id).update({"role": role})
    db.commit()
    assert code(shop.get("/api/v1/projects")) == (401, "key_not_valid")


def test_the_key_opens_only_v1_and_a_cookie_does_not(owner, shop):
    assert code(owner.get("/api/v1/projects")) == (401, "key_missing")
    for path in ("/api/projects", "/api/keys", "/api/team", "/api/company", "/api/my/requests"):
        assert code(shop.get(path)) == (401, "not_signed_in"), path
    for bad in ("rk_", "rk_" + "x" * 43, "key_123", "", "rk_" + "x" * 900):
        assert with_key(owner, bad).get("/api/v1/projects").status_code == 401


@pytest.mark.parametrize("name", ROUTES)
def test_every_call_needs_its_right(owner, name):
    verb, path = name.split(" ")
    path = path.replace("{kind}", "json").replace("{product}", "roof")
    path = "/api/v1" + re.sub(r"{\w+}", str(uuid.uuid4()), path)
    nobody = TestClient(owner.app, raise_server_exceptions=False)
    assert code(nobody.request(verb, path)) == (401, "key_missing")
    for scope in ALL:
        answer = with_key(owner, make(owner, [scope])["key"]).request(verb, path)
        refused = answer.status_code == 403 and answer.json()["code"] == "scope_missing"
        assert refused is (scope != ROUTES[name]), (scope, answer.text)


def test_nobody_can_confirm_or_draw_with_a_key(owner):
    paths = owner.app.openapi  # the app of the UI has them
    assert "/api/projects/{project_id}/confirm" in paths()["paths"]
    listed = with_key(owner, "x").get("/api/v1/openapi.json").json()["paths"]
    assert {f"{m.upper()} {p}" for p, ms in listed.items() for m in ms} == set(ROUTES)
    assert not any("confirm" in p or "outline" in p for p in listed)


# --- an order from the address to the report ------------------------------------------------------


def test_an_order_from_start_to_end(owner, shop, db):  # noqa: F811
    where = {"lon": PLACE["lon"], "lat": PLACE["lat"]}
    near = shop.get("/api/v1/address/buildings", params=where).json()
    assert "home" in [b["id"] for b in near["buildings"]]
    if near["photo"]:
        assert near["photo"]["url"].startswith("/api/v1/address/photo?")
    project = order(shop).json()["id"]
    root = f"/api/v1/projects/{project}"
    assert shop.get(root).json()["status"] == "draft"  # it waits for a person
    assert code(shop.post(f"{root}/reports", json={}))[0] == 409

    plan = shop.post(
        "/api/v1/projects",
        data={"name": "Lot 7", "source_kind": "photo"},
        files={"file": ("plan.png", picture())},
    ).json()["id"]
    confirm(owner, plan, draw(owner, plan))
    root = f"/api/v1/projects/{plan}"
    state = shop.get(root).json()
    assert state["status"] == "confirmed" and state["result"]["totals"]["area_m2"] > 0
    report = shop.post(f"{root}/reports", json={"product": "roof"})
    assert report.status_code == 201, report.text
    pdf = shop.get(f"/api/v1/reports/{report.json()['id']}/download")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content[:4] == b"%PDF"
    assert shop.get(f"{root}/export/json").status_code == 200
    assert shop.put(f"{root}/takeoffs/gutter", json={}).status_code == 200
    # The log says that it was a key.
    made = [e for e in owner.get("/api/audit").json()["entries"] if e["action"] == "report_made"]
    assert made[0]["actor"] == "API key Office"


def test_the_project_of_another_company_is_not_found(owner, shop, db):  # noqa: F811
    project = order(shop).json()["id"]
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    theirs = with_key(owner, make(member(db, owner.app, company_id=birch.id))["key"])
    assert theirs.get("/api/v1/projects").json() == []
    for name in ROUTES:
        verb, path = name.split(" ")
        if verb == "GET" and path.startswith("/projects/{project_id}"):
            path = path.replace("{project_id}", project)
            path = path.replace("{kind}", "json").replace("{product}", "gutter")
            assert theirs.get(f"/api/v1{path}").status_code == 404, name


# --- limits and counting ----------------------------------------------------------------------------


def test_too_many_calls_have_to_wait(owner, monkeypatch):
    monkeypatch.setattr(owner.app.state, "guard", accounts.Guard())
    one, two = (with_key(owner, make(owner)["key"]) for _ in range(2))
    seen = [one.get("/api/v1/projects") for _ in range(accounts.KEY_CALLS + 1)]
    assert {a.status_code for a in seen[:-1]} == {200}
    assert code(seen[-1]) == (429, "too_many_requests")
    assert 1 <= int(seen[-1].headers["retry-after"]) <= 60
    assert two.get("/api/v1/projects").status_code == 200  # each key has its own


def test_address_lookups_have_a_smaller_limit(owner, shop, monkeypatch):
    monkeypatch.setattr(owner.app.state, "guard", accounts.Guard())
    codes = [
        shop.get("/api/v1/address/search", params={"q": ""}).status_code
        for _ in range(accounts.KEY_LOOKS + 1)
    ]
    assert codes[-1] == 429 and 429 not in codes[:-1]
    assert shop.get("/api/v1/projects").status_code == 200


def test_calls_are_counted_by_day(owner, shop, db):  # noqa: F811
    for _ in range(3):
        shop.get("/api/v1/projects")
    order(shop, "a")  # looked at by the idempotency step and by the route: one call
    assert [d["calls"] for d in owner.get("/api/usage").json()] == [4]
    db.add(ApiUsage(company_id=DEFAULT_COMPANY_ID, day=func.current_date() - 40, calls=9))
    db.commit()
    assert len(owner.get("/api/usage").json()) == 1
    assert [d["calls"] for d in owner.get("/api/usage?days=60").json()] == [9, 4]


# --- the documentation page --------------------------------------------------------------------------


def test_the_documentation_page(owner):
    page = TestClient(owner.app).get("/api/v1/docs")
    assert page.status_code == 200 and "<script" not in page.text
    for name in ROUTES:
        assert name.split(" ")[1] in page.text
    for words in ("curl", "Python", "JavaScript", "Idempotency-Key", "Retry-After"):
        assert words in page.text
    assert "{{" not in page.text and "/api/v1/api" not in page.text


def test_the_python_example_works(owner, monkeypatch):
    """The example as it stands on the page, run against this app."""
    import html

    page = TestClient(owner.app).get("/api/v1/docs").text
    example = html.unescape(page.split("<h3>Python</h3>")[1].split("<pre>")[1].split("</pre>")[0])
    ast.parse(example)
    shop = with_key(owner, make(owner)["key"])

    class Session:
        headers = {}  # noqa: RUF012

        def _path(self, url):
            return url[url.index("/api/v1") :]

        def get(self, url, params=None):
            if url.endswith("/address/search"):
                assert params["q"]
                return type("Answer", (), {"json": lambda _: {"matches": [PLACE]}})()
            return shop.get(self._path(url), params=params)

        def post(self, url, json=None, headers=None):
            return shop.post(self._path(url), json=json, headers=headers)

    import sys
    import types

    monkeypatch.setitem(sys.modules, "requests", types.SimpleNamespace(Session=Session))
    monkeypatch.setenv("KEY", "rk_x")
    names = {}
    exec(example, names)  # noqa: S102
    assert names["state"]["name"] == "Order 1001"
