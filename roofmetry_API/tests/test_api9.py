"""API-9: accounts."""

import statistics
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

import app.main as main_module
from app import accounts
from app.accounts import COOKIE, Attempts, Guard, place_of
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Company, LoginSession, Measurement, User
from app.projects import create_project
from app.settings import Settings, get_settings
from app.storage import LocalStorage
from app.tokens import hash_token
from tests import files
from tests.roofs import GABLE, outline
from tests.test_api2 import upload

PASSWORD = "correct horse battery"
CLOSED = {"code": "not_signed_in", "message": "Sign in first."}


@pytest.fixture
def app(engine, tmp_path):
    yield create_app(engine, LocalStorage(tmp_path / "data"))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))
        conn.execute(text("DELETE FROM users"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})
        conn.execute(text("UPDATE companies SET name = 'My company'"))


@pytest.fixture
def browser(app):
    """Makes browsers that share nothing with each other."""
    return lambda: TestClient(app, raise_server_exceptions=False)


def sign_up(client, email="ann@example.com", company="Alder Roofing", password=PASSWORD, **more):
    body = {"company_name": company, "email": email, "password": password}
    return client.post("/api/auth/signup", json=body, **more)


def login(client, email="ann@example.com", password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def code(response):
    return response.status_code, response.json()["code"]


def count(engine, model) -> int:
    with Session(engine) as s:
        return s.execute(select(func.count()).select_from(model)).scalar_one()


# --- Done when: company B sees nothing of company A ---------------------------------------


def project_calls(project_id, image_id):
    """One good request for every endpoint of one project."""
    root = f"/api/projects/{project_id}"
    return {
        ("get", ""): lambda c: c.get(root),
        ("get", "/image"): lambda c: c.get(f"{root}/image"),
        ("get", "/measurements"): lambda c: c.get(f"{root}/measurements"),
        ("put", "/page"): lambda c: c.put(f"{root}/page", json={"page": 1}),
        ("put", "/image"): lambda c: c.put(
            f"{root}/image", json={"image_id": image_id, "revision": 1}
        ),
        ("put", "/outline"): lambda c: c.put(
            f"{root}/outline", json={"revision": 1, "outline": {}}
        ),
        ("post", "/confirm"): lambda c: c.post(f"{root}/confirm", json={"revision": 1}),
        ("post", "/draft"): lambda c: c.post(f"{root}/draft", json={"revision": 1}),
        ("get", "/checked-values"): lambda c: c.get(f"{root}/checked-values"),
        ("post", "/checked-values"): lambda c: c.post(
            f"{root}/checked-values",
            json={"key": "total_area", "value": 1, "unit": "m2", "note": "with a tape"},
        ),
        ("get", "/takeoffs/{product}"): lambda c: c.get(f"{root}/takeoffs/gutter"),
        ("put", "/takeoffs/{product}"): lambda c: c.put(f"{root}/takeoffs/gutter", json={}),
        ("get", "/proposals"): lambda c: c.get(f"{root}/proposals"),
        ("post", "/erase"): lambda c: c.post(f"{root}/erase", json={"password": "x"}),
        ("post", "/payment-link"): lambda c: c.post(
            f"{root}/payment-link", json={"amount_minor": 100, "currency": "USD"}
        ),
        ("get", "/customer"): lambda c: c.get(f"{root}/customer"),
        ("put", "/customer"): lambda c: c.put(f"{root}/customer", json={"customer_id": None}),
        ("get", "/side-photos"): lambda c: c.get(f"{root}/side-photos"),
        ("get", "/side-photos/{side}"): lambda c: c.get(f"{root}/side-photos/north"),
        ("delete", "/side-photos/{side}"): lambda c: c.delete(f"{root}/side-photos/north"),
        ("put", "/side-photos/{side}"): lambda c: c.put(
            f"{root}/side-photos/north", files={"file": files.picture("JPEG")}
        ),
        ("post", "/reports"): lambda c: c.post(f"{root}/reports", json={}),
        ("get", "/reports"): lambda c: c.get(f"{root}/reports"),
        ("get", "/export/{kind}"): lambda c: c.get(f"{root}/export/json"),
        ("get", "/second-looks"): lambda c: c.get(f"{root}/second-looks"),
        ("post", "/second-looks"): lambda c: c.post(f"{root}/second-looks", json={"revision": 1}),
        ("put", "/second-looks/{look_id}/decision"): lambda c: c.put(
            f"{root}/second-looks/{uuid.uuid4()}/decision",
            json={"edge_key": "a|b", "decision": "kept"},
        ),
        ("post", "/prepare"): lambda c: c.post(f"{root}/prepare"),
        ("delete", ""): lambda c: c.delete(root),
    }


def test_company_b_gets_404_for_every_project_endpoint_of_company_a(app, browser):
    ann, bob = browser(), browser()
    assert sign_up(ann).status_code == 201
    assert sign_up(bob, "bob@example.com", "Birch Roofs").status_code == 201
    # Company B signs in, as the plan says, and does not just stay signed in.
    bob = browser()
    assert login(bob, "bob@example.com").status_code == 200

    project_id = upload(ann, files.picture("PNG")).json()["id"]
    body = {"revision": 0, "outline": outline(GABLE)}
    assert ann.put(f"/api/projects/{project_id}/outline", json=body).status_code == 200
    before = ann.get(f"/api/projects/{project_id}").json()
    picture = ann.get(f"/api/projects/{project_id}/image").content

    calls = project_calls(project_id, before["images"][0]["id"])
    missing = {
        (method, path.removeprefix("/api/projects/{project_id}"))
        for path, methods in app.openapi()["paths"].items()
        if path.startswith("/api/projects/{project_id}")
        for method in methods
    } - set(calls)
    assert not missing, "a new project endpoint needs a line in project_calls"

    for name, call in calls.items():
        assert code(call(bob)) == (404, "project_not_found"), name
    for version in ("original", "brightened"):
        url = f"/api/projects/{project_id}/image?version={version}"
        assert code(bob.get(url)) == (404, "project_not_found")
    url = f"/api/projects/{project_id}/image?image_id={before['images'][0]['id']}"
    assert code(bob.get(url)) == (404, "project_not_found")
    # The picture's fingerprint must not open it either.
    tag = ann.get(f"/api/projects/{project_id}/image").headers["etag"]
    asked = bob.get(f"/api/projects/{project_id}/image", headers={"If-None-Match": tag})
    assert asked.status_code == 404
    assert bob.get("/api/projects").json() == []

    # Nothing changed for company A, and all of it works there.
    assert ann.get(f"/api/projects/{project_id}").json() == before
    assert ann.get(f"/api/projects/{project_id}/image").content == picture
    assert [p["id"] for p in ann.get("/api/projects").json()] == [project_id]
    assert ann.delete(f"/api/projects/{project_id}").status_code == 204


def test_a_picture_id_of_another_company_does_not_work_in_an_own_project(browser):
    ann, bob = browser(), browser()
    sign_up(ann)
    sign_up(bob, "bob@example.com")
    theirs = upload(ann, files.picture("PNG")).json()
    mine = upload(bob, files.picture("PNG")).json()["id"]
    image_id = ann.get(f"/api/projects/{theirs['id']}").json()["images"][0]["id"]
    assert bob.get(f"/api/projects/{mine}/image?image_id={image_id}").status_code == 404
    asked = bob.put(f"/api/projects/{mine}/image", json={"image_id": image_id, "revision": 0})
    assert asked.status_code == 404


# --- every endpoint needs a signed-in user -------------------------------------------------


def test_every_endpoint_but_a_few_needs_a_signed_in_user(app, browser):
    """Reads the list of endpoints from the app, so a new one is checked too."""
    open_to_all = set()
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            url = path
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
                url = url.replace(f"{{{name}}}", str(uuid.uuid4()))
            url = (
                url.replace("{side}", "north")
                .replace("{kind}", "json")
                .replace("{product}", "gutter")
                .replace("{public_key}", "none")
                .replace("{slug}", "none")
                .replace("{provider}", "stripe")
            )
            assert "{" not in url
            for client in (browser(), browser()):
                answer = client.request(method, url)
                if answer.status_code != 401 or answer.json()["code"] != "not_signed_in":
                    open_to_all.add((method, path))
            checked += 1
    assert open_to_all == {
        ("get", "/api/health"),
        ("post", "/api/auth/signup"),
        ("post", "/api/auth/login"),
        ("post", "/api/auth/forgot"),
        # Whoever has the private link from an email.
        ("post", "/api/auth/reset"),
        ("post", "/api/invites/open"),
        ("post", "/api/invites/accept"),
        # Customers of a company. See tests/test_api25.py for what they are told.
        ("post", "/api/public/{public_key}/requests"),
        ("get", "/r/{slug}"),
        ("get", "/api/public/embed.js"),
        ("get", "/api/public/form.js"),
        ("get", "/api/public/form.css"),
        ("get", "/api/public/{public_key}/form"),
        ("get", "/api/public/{public_key}/info"),
        ("get", "/api/public/{public_key}/logo"),
        ("get", "/api/public/{public_key}/address/search"),
        ("get", "/api/public/{public_key}/address/buildings"),
        ("get", "/api/public/{public_key}/address/photo"),
        ("post", "/api/public/follow"),
        ("post", "/api/public/follow/logo"),
        ("post", "/api/public/follow/photo"),
        ("post", "/api/public/follow/account"),
        ("post", "/api/public/follow/pay"),
        ("post", "/api/public/pay"),
        ("post", "/api/public/pay/open"),
        # Payment providers; the signature is checked (tests/test_api32.py).
        ("post", "/api/payments/{provider}/events"),
        ("post", "/api/public/follow/report"),
    }
    assert checked > 15


def test_a_made_up_or_ended_token_does_not_work(engine, browser):
    client = browser()
    for token in ("", "x", "é", "a" * 5000):
        answer = client.get("/api/projects", headers={"Cookie": f"{COOKIE}={token}".encode()})
        assert code(answer) == (401, "not_signed_in")
    sign_up(client)
    assert client.get("/api/projects").status_code == 200
    with engine.begin() as conn:
        conn.execute(text("UPDATE login_sessions SET expires_at = now() - interval '1 second'"))
    assert code(client.get("/api/projects")) == (401, "not_signed_in")
    # The next sign-in clears old rows away.
    login(client)
    assert count(engine, LoginSession) == 1


# --- sign up --------------------------------------------------------------------------------


def test_the_first_sign_up_keeps_the_projects_made_before(engine, browser):
    with Session(engine) as s:
        create_project(s, DEFAULT_COMPANY_ID, "From before")
        s.commit()
    ann, bob = browser(), browser()
    answer = sign_up(ann)
    assert answer.status_code == 201
    body = answer.json()
    assert body["company"] == {"id": str(DEFAULT_COMPANY_ID), "name": "Alder Roofing"}
    assert body["user"]["email"] == "ann@example.com" and body["user"]["role"] == "owner"
    assert set(body) == {"user", "company"}
    assert set(body["user"]) == {"id", "email", "role", "platform_staff"}
    assert body["user"]["platform_staff"] is False
    assert ann.get("/api/auth/me").json() == body  # signed in at once
    assert [p["name"] for p in ann.get("/api/projects").json()] == ["From before"]

    second = sign_up(bob, "bob@example.com", "Birch Roofs").json()
    assert second["company"]["id"] != str(DEFAULT_COMPANY_ID)
    assert bob.get("/api/projects").json() == []
    assert ann.get("/api/auth/me").json()["company"]["name"] == "Alder Roofing"


def test_two_first_sign_ups_at_once_get_two_companies(engine, browser):
    answers = []
    start = threading.Barrier(4)

    def go(n):
        client = browser()
        start.wait()
        answers.append(sign_up(client, f"p{n}@example.com", f"Company {n}"))

    threads = [threading.Thread(target=go, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert [a.status_code for a in answers] == [201] * 4
    ids = {a.json()["company"]["id"] for a in answers}
    assert len(ids) == 4 and str(DEFAULT_COMPANY_ID) in ids


def test_one_email_one_account(engine, browser):
    assert sign_up(browser()).status_code == 201
    companies = count(engine, Company)
    client = browser()
    assert code(sign_up(client, " ANN@Example.com ")) == (409, "email_taken")
    assert COOKIE not in client.cookies
    assert count(engine, Company) == companies  # no empty company is left


def test_the_same_email_twice_at_once(engine, browser):
    answers = []
    start = threading.Barrier(3)

    def go():
        client = browser()
        start.wait()
        answers.append(sign_up(client))

    threads = [threading.Thread(target=go) for _ in range(3)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert sorted(a.status_code for a in answers) == [201, 409, 409]
    assert count(engine, User) == 1 and count(engine, Company) == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("password", "elevenchars"),
        ("password", ""),
        ("password", "x" * 1025),
        ("email", "ann"),
        ("email", "ann@example"),
        ("email", "ann@exa mple.com"),
        ("email", "a\x00nn@example.com"),
        ("email", "ann@example.com\nBcc: x@example.com"),
        ("email", "a" * 300 + "@example.com"),
        ("company_name", "  "),
        ("company_name", "x" * 121),
    ],
)
def test_what_sign_up_refuses(engine, browser, field, value):
    body = {"company_name": "A", "email": "ann@example.com", "password": PASSWORD, field: value}
    client = browser()
    answer = client.post("/api/auth/signup", json=body)
    assert code(answer) == (422, "invalid_request")
    assert field in answer.json()["message"]
    if len(value) > 5:
        assert value not in answer.text  # above all, a password is never sent back
    assert count(engine, User) == 0


def test_twelve_characters_are_enough(browser):
    assert sign_up(browser(), password="twelve chars").status_code == 201


# --- passwords and cookies -------------------------------------------------------------------


def test_only_hashes_are_stored(engine, browser):
    client = browser()
    sign_up(client)
    token = client.cookies[COOKIE]
    assert len(token) >= 40
    with Session(engine) as s:
        user = s.execute(select(User)).scalar_one()
        session = s.execute(select(LoginSession)).scalar_one()
        days = s.execute(select(LoginSession.expires_at - func.now())).scalar_one().days
    assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
    assert session.token_hash == hash_token(token) and session.user_id == user.id
    assert days in (29, 30)


@pytest.mark.parametrize(("environment", "secure"), [("development", False), ("production", True)])
def test_the_cookie_rules(engine, tmp_path, monkeypatch, app, environment, secure):
    settings = get_settings().model_copy(update={"ENVIRONMENT": environment})
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    made = create_app(engine, LocalStorage(tmp_path / "data"))
    client = TestClient(made, base_url="https://testserver")
    for answer in (sign_up(client), login(client), client.post("/api/auth/logout")):
        cookie = answer.headers["set-cookie"].lower()
        assert cookie.startswith(f"{COOKIE}=") and "path=/" in cookie
        assert "httponly" in cookie and "samesite=lax" in cookie
        assert ("secure" in cookie) is secure


def test_a_server_without_the_setting_is_strict(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT")
    assert Settings(_env_file=None, DATABASE_URL="x").ENVIRONMENT == "production"


def test_nothing_secret_is_logged(browser, caplog):
    client = browser()
    with caplog.at_level("DEBUG"):
        sign_up(client)
        sign_up(browser())
        login(browser(), password="a wrong password")
    for secret in (PASSWORD, "a wrong password", client.cookies[COOKIE], "ann@example.com"):
        assert secret not in caplog.text


def test_letters_typed_in_two_ways_are_the_same_password(browser):
    sign_up(browser(), password="caf\u00e9 caf\u00e9 caf\u00e9")
    assert login(browser(), password="cafe\u0301 cafe\u0301 cafe\u0301").status_code == 200


def test_an_old_weak_hash_is_replaced_at_sign_in(engine, browser):
    from argon2 import PasswordHasher

    sign_up(browser())
    weak = PasswordHasher(time_cost=1, memory_cost=1024).hash(PASSWORD)
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET password_hash = :h"), {"h": weak})
    assert login(browser()).status_code == 200
    with Session(engine) as s:
        stored = s.execute(select(User.password_hash)).scalar_one()
    assert stored != weak and login(browser()).status_code == 200


# --- sign in and out ---------------------------------------------------------------------------


def test_sign_in_and_out(engine, browser):
    ann, phone = browser(), browser()
    made = sign_up(ann).json()
    assert login(phone, "Ann@EXAMPLE.com").json() == made
    kept = phone.cookies[COOKIE]
    answer = phone.post("/api/auth/logout")
    assert answer.status_code == 204 and COOKIE not in phone.cookies
    assert code(phone.get("/api/auth/me")) == (401, "not_signed_in")
    # The token itself is dead too, not only gone from the browser.
    phone.cookies.set(COOKIE, kept)
    assert phone.get("/api/auth/me").status_code == 401
    assert ann.get("/api/auth/me").json() == made  # the other browser stays signed in


def test_signing_in_again_ends_the_old_session_of_this_browser(engine, browser):
    client = browser()
    sign_up(client)
    first = client.cookies[COOKIE]
    login(client)
    assert client.cookies[COOKIE] != first and count(engine, LoginSession) == 1


def test_a_removed_user_is_signed_out(engine, browser):
    client = browser()
    sign_up(client)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM users"))
    assert client.get("/api/projects").status_code == 401


def test_a_wrong_email_and_a_wrong_password_look_the_same(app, browser, monkeypatch):
    sign_up(browser())
    checks = []
    real = accounts._hasher.verify.__func__

    def counting(self, stored, password):
        checks.append(stored.split("$")[:4])  # the kind of hash and its cost
        return real(self, stored, password)

    monkeypatch.setattr(type(accounts._hasher), "verify", counting)

    def tried(email):
        app.state.guard = Guard()
        client = browser()
        begin = time.perf_counter()
        answer = login(client, email, "a wrong password")
        return time.perf_counter() - begin, answer.status_code, answer.json(), dict(answer.cookies)

    known = [tried("ann@example.com") for _ in range(9)]
    unknown = [tried(f"nobody{n}@example.com") for n in range(9)]
    assert {str(t[1:]) for t in known} == {str(t[1:]) for t in unknown}
    assert known[0][1] == 401 and known[0][2]["code"] == "wrong_sign_in"
    # Exactly one check each, of equal cost.
    assert len(checks) == 18 and all(c == checks[0] for c in checks)
    a, b = (statistics.median(t[0] for t in tries) for tries in (known, unknown))
    assert 0.5 < a / b < 2


@pytest.mark.parametrize("email", ["", "ann", "a\x00b@example.com", "ü@example.com", "x" * 900])
def test_an_odd_email_is_just_wrong(browser, email):
    assert code(login(browser(), email)) == (401, "wrong_sign_in")


# --- repeated attempts -----------------------------------------------------------------------


def test_repeated_wrong_passwords_have_to_wait(app, browser):
    now = [1000.0]
    app.state.guard = Guard(clock=lambda: now[0])
    sign_up(browser())
    sign_up(browser(), "bob@example.com")
    client = browser()
    for _ in range(10):
        assert login(client, password="wrong").status_code == 401
    # Now even the right password waits, or trying would still pay off.
    refused = login(client, "ANN@example.com")
    assert code(refused) == (429, "too_many_attempts")
    assert 0 < refused.json()["retry_after_s"] <= 901
    assert "15 minutes" in refused.json()["message"] or "16 minutes" in refused.json()["message"]
    assert login(client, "bob@example.com").status_code == 200  # another account is free
    now[0] += 15 * 60 + 1
    assert login(client).status_code == 200


def test_attempts_at_the_same_moment_all_count(app, browser):
    sign_up(browser())
    answers = []
    threads = [
        threading.Thread(target=lambda: answers.append(login(browser(), password="wrong")))
        for _ in range(16)
    ]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(a.status_code for a in answers) == [401] * 10 + [429] * 6


def test_a_good_sign_in_clears_the_count(browser):
    sign_up(browser())
    client = browser()
    for _ in range(3):
        for _ in range(9):
            assert login(client, password="wrong").status_code == 401
        assert login(client).status_code == 200


def test_the_limits_of_a_place_and_of_an_account():
    guard = Guard(clock=lambda: 0.0)
    # One place trying many accounts.
    assert [guard.before_sign_in(f"u{n}@x.com", "1.1.1.1") for n in range(50)] == [0] * 50
    assert guard.before_sign_in("new@x.com", "1.1.1.1") > 0
    assert guard.before_sign_in("new@x.com", "2.2.2.2") == 0
    # Many places trying one account.
    guard = Guard(clock=lambda: 0.0)
    assert not any(guard.before_sign_in("ann@x.com", f"1.1.{n}.1") for n in range(100))
    assert guard.before_sign_in("Ann@x.com", "9.9.9.9") > 0
    # A refused attempt used nothing up elsewhere.
    assert guard.before_sign_in("bob@x.com", "9.9.9.9") == 0
    assert len(guard.place._times["9.9.9.9"]) == 1


def test_old_attempts_do_not_fill_the_memory():
    now = [0.0]
    attempts = Attempts(3, 60, clock=lambda: now[0])
    for n in range(500):
        attempts.take(str(n))
    now[0] = 121
    attempts.take("new")
    assert len(attempts._times) == 1


def test_what_counts_as_one_place():
    assert place_of("10.1.2.3") == "10.1.2.3"
    assert place_of("2001:db8:1:2:aaaa::1") == place_of("2001:db8:1:2:bbbb::9")
    assert place_of("2001:db8:1:2::1") != place_of("2001:db8:1:3::1")
    assert place_of(None) == "unknown"


def test_sign_ups_are_limited_too(browser):
    answers = [sign_up(browser(), "not an email") for _ in range(12)]
    assert {a.status_code for a in answers} == {422}  # a typing mistake does not count
    for n in range(10):
        assert sign_up(browser(), f"p{n}@example.com").status_code == 201
    assert code(sign_up(browser(), "p99@example.com")) == (429, "too_many_attempts")


# --- changes from another website ---------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "http://testserver.evil.example"},
        {"Origin": "http://testserver:8080"},
        {"Origin": "null"},
        {"Origin": "http://[bad"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_changes_from_another_site_are_refused(engine, browser, headers):
    client = browser()
    sign_up(client)
    project_id = upload(client, files.picture("PNG")).json()["id"]
    url = f"/api/projects/{project_id}"
    assert code(client.delete(url, headers=headers)) == (403, "other_site")
    body = {"revision": 0, "outline": {}}
    assert code(client.put(f"{url}/outline", json=body, headers=headers)) == (403, "other_site")
    assert code(client.post("/api/auth/logout", headers=headers)) == (403, "other_site")
    assert code(sign_up(browser(), "eve@example.com", headers=headers)) == (403, "other_site")
    assert client.get(url).json()["revision"] == 0 and count(engine, User) == 1
    assert client.get(url, headers=headers).status_code == 200  # reading changes nothing


def test_changes_from_the_app_itself_work(browser):
    client = browser()
    assert sign_up(client, headers={"Origin": "http://testserver"}).status_code == 201
    # In development Vite passes the browser's own Host on.
    dev = {"Origin": "http://localhost:5173", "Host": "localhost:5173"}
    assert client.post("/api/auth/logout", headers=dev).status_code == 204


# --- who confirmed ---------------------------------------------------------------------------


def test_a_confirmed_measurement_knows_who_confirmed_it(engine, browser):
    client = browser()
    user_id = sign_up(client).json()["user"]["id"]
    picture = files.picture("PNG", (700, 600))
    project_id = upload(client, picture, source_kind="drawing").json()["id"]
    body = {"revision": 0, "outline": outline(GABLE)}
    saved = client.put(f"/api/projects/{project_id}/outline", json=body).json()
    assert saved["result"]["can_confirm"], saved["result"]["issues"]
    answer = client.post(f"/api/projects/{project_id}/confirm", json={"revision": 1})
    assert answer.status_code == 201
    with Session(engine) as s:
        assert str(s.execute(select(Measurement.confirmed_by)).scalar_one()) == user_id
