"""API-25: customer requests."""

import io
import json
import threading
import uuid

import pypdfium2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.customer_requests import follow_token
from app.models import DEFAULT_COMPANY_ID, Company, CustomerPrice, CustomerRequest, Email, Website
from tests import files
from tests.test_api10 import (  # noqa: F401
    LAT,
    LON,
    client_for,
    no_internet,
    overture,
    release_root,
)
from tests.test_api14 import confirm
from tests.test_api18 import seen

KEY = "public-key-of-the-page"
PLACE = {"label": "12 E Sample St, Lexington, KY", "match": "exact", "lon": LON, "lat": LAT}
BODY = {
    "products": ["roof"],
    "contact_name": "Kim Private",
    "contact_email": "kim@example.com",
    "contact_phone": "555 0100",
    "note": "The dog is friendly",
    "consent": True,
}


@pytest.fixture
def db(engine):
    with Session(engine, expire_on_commit=False) as s:
        yield s


@pytest.fixture
def team(client_for, engine, db):  # noqa: F811
    """A signed-in owner, and a request page of the company."""
    client = client_for()
    db.add(
        Website(
            company_id=DEFAULT_COMPANY_ID, kind="page", slug="alder", public_key=KEY,
            verify_token="x", products=["roof", "gutter", "fascia", "drawing"],
        )
    )  # fmt: skip
    company(db, name="Alder Roofing", notify_email="office@alder.example", contact="555 0199")
    yield client
    with engine.begin() as conn:
        for table in ("requests", "websites", "customer_prices", "emails", "audit_log", "projects"):
            conn.execute(text(f"DELETE FROM {table}"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})
    company(
        db, name="My company", notify_email="", contact="", customer_reports=False,
        customer_payment=False, closing_at=None,
    )  # fmt: skip


def company(db, **values):
    db.query(Company).filter(Company.id == DEFAULT_COMPANY_ID).update(values)
    db.commit()


def price(db, product, amount, currency="USD"):
    db.add(
        CustomerPrice(
            company_id=DEFAULT_COMPANY_ID, product=product, currency=currency, amount_minor=amount
        )
    )
    db.commit()


@pytest.fixture
def visitor(team):
    return TestClient(team.app, raise_server_exceptions=False)


def send(visitor, file=None, key=KEY, **change):
    body = BODY | ({} if file else {"place": PLACE, "building": {"building_id": "home"}}) | change
    return visitor.post(
        f"/api/public/{key}/requests",
        data={"data": json.dumps(body)},
        files={"file": ("plan of Kim.png", file)} if file else None,
    )


def picture() -> bytes:
    return files.picture("PNG", (1600, 1400))


def token_of(answer) -> str:
    assert answer.status_code == 201, answer.text
    return answer.json()["follow_url"].split("/o/")[1]


def follow(visitor, token):
    return visitor.post("/api/public/follow", json={"token": token})


def only(team) -> dict:
    [row] = team.get("/api/requests").json()["requests"]
    return row


def code(answer):
    return answer.status_code, answer.json()["code"]


def draw(team, project) -> int:
    url = f"/api/projects/{project}"
    revision = team.get(url).json()["revision"]
    saved = team.put(f"{url}/outline", json={"revision": revision, "outline": seen()})
    return saved.json()["revision"]


def started(team, visitor, **change) -> tuple[str, str]:
    token = token_of(send(visitor, picture(), **change))
    row = next(r for r in team.get("/api/requests").json()["requests"] if not r["project_id"])
    project = team.post(f"/api/requests/{row['id']}/start", json={})
    assert project.status_code == 201, project.text
    return token, project.json()["id"]


# --- sending ------------------------------------------------------------------------------


def test_a_request_arrives_with_everything(team, visitor, db):
    token = token_of(send(visitor))
    row = only(team)
    assert row["state"] == "new" and row["products"] == ["roof"] and row["came_from"] == "alder"
    assert (row["contact_name"], row["contact_email"]) == ("Kim Private", "kim@example.com")
    assert (row["address"], row["note"]) == (PLACE["label"], "The dog is friendly")
    assert row["follow_url"].endswith(f"/o/{token}")  # the company can copy the same link
    stored = db.execute(select(CustomerRequest)).scalar_one()
    assert stored.building_id == "home" and stored.building["type"] == "Polygon"
    assert stored.consent_at is not None
    # The link stands nowhere in the request itself.
    assert token not in str(db.execute(text("SELECT r::text FROM requests r")).all())


def test_both_get_an_email(team, visitor, db):
    token = token_of(send(visitor))
    mails = {m.to_email: m for m in db.execute(select(Email)).scalars()}
    assert set(mails) == {"kim@example.com", "office@alder.example"}
    kim = mails["kim@example.com"]
    assert kim.from_name == "Alder Roofing" and kim.reply_to == "office@alder.example"
    assert kim.subject == "Alder Roofing: we received your request"
    assert token in kim.body and "Whoever has this link can see the request" in kim.body
    # Anybody can enter a stranger's address, so nothing typed is passed on to it.
    for typed in ("Kim Private", "Sample", "dog", "Roofmetry"):
        assert typed not in kim.body
    office = mails["office@alder.example"]
    assert f"/requests/{only(team)['id']}" in office.body and token not in office.body


def test_without_an_address_for_requests_the_owners_are_told(team, visitor, db):
    company(db, notify_email="")
    send(visitor)
    owner = team.get("/api/auth/me").json()["user"]["email"]
    to = set(db.execute(select(Email.to_email)).scalars())
    assert to == {"kim@example.com", owner}


@pytest.mark.parametrize(
    ("change", "status", "word"),
    [
        ({"consent": False}, 422, "consent"),
        ({"contact_email": "kim"}, 422, "contact_email"),
        ({"contact_name": " \n "}, 422, "contact_name"),
        ({"note": "x" * 1001}, 422, "note"),
        ({"products": []}, 422, "products"),
        ({"products": ["roof", "roof"]}, 422, "once"),
        ({"products": ["siding"]}, 422, "does not offer"),
        ({"building": None}, 422, "building"),
        ({"place": None, "building": None}, 422, "address"),
        ({"building": {"building_id": "gone"}}, 404, "building"),
    ],
)
def test_what_is_refused(team, visitor, db, change, status, word):
    answer = send(visitor, **change)
    assert answer.status_code == status and word in answer.json()["message"]
    assert db.execute(select(CustomerRequest)).first() is None
    assert db.execute(select(Email)).first() is None


def test_zero_bytes_and_line_breaks_do_no_harm(team, visitor, db):
    send(visitor, contact_name="Kim\x00\nBcc: a@b.c", note="one\x00\ntwo")
    row = only(team)
    assert (row["contact_name"], row["note"]) == ("Kim Bcc: a@b.c", "one\ntwo")


def test_a_closed_form(team, visitor, db):
    assert code(send(visitor, key="other")) == (404, "form_closed")
    db.query(Website).update({"kind": "site", "slug": None, "domain": "alder.example"})
    db.commit()
    assert code(send(visitor)) == (404, "form_closed")  # its domain is not proved
    db.query(Website).update({"verified_at": text("now()")})
    db.commit()
    assert send(visitor).status_code == 201
    company(db, closing_at=text("now()"))
    assert code(send(visitor)) == (404, "form_closed")


def test_files(team, visitor, db):
    big = visitor.post(
        f"/api/public/{KEY}/requests",
        data={"data": json.dumps(BODY)},
        files={"file": ("a.pdf", b"%PDF-1.7" + b"\0" * (10 * 1024 * 1024))},
    )
    assert code(big) == (413, "file_too_large")
    assert code(send(visitor, b"not a drawing")) == (415, "unsupported_file")
    assert db.execute(select(CustomerRequest)).first() is None
    token_of(send(visitor, picture()))
    row = only(team)
    got = team.get(f"/api/requests/{row['id']}/file")
    assert got.content == picture() and "attachment" in got.headers["content-disposition"]
    assert row["file_name"] == "plan of Kim.png"


def test_a_simple_robot_is_fooled(team, visitor, db):
    answer = send(visitor, fax="cheap watches")
    assert set(answer.json()) == {"follow_url"} and answer.status_code == 201
    assert db.execute(select(CustomerRequest)).first() is None
    assert db.execute(select(Email)).first() is None
    assert code(follow(visitor, token_of(answer))) == (404, "request_not_found")


def test_limits_per_place_and_per_company(team, visitor):
    answers = [send(visitor).status_code for _ in range(12)]
    assert answers == [201] * 10 + [429] * 2
    other = TestClient(team.app, client=("203.0.113.9", 1))
    assert send(other).status_code == 201
    guard = team.app.state.guard
    while guard.requests_company.take(str(DEFAULT_COMPANY_ID)) == 0:
        pass
    third = TestClient(team.app, client=("203.0.113.10", 1))
    assert code(send(third)) == (429, "too_many_attempts")


# --- price ---------------------------------------------------------------------------------


def test_the_price_is_fixed_when_it_is_sent(team, visitor, db):
    price(db, "roof", 4900)
    price(db, "gutter", 1500)
    token = token_of(send(visitor, products=["roof", "gutter"]))
    db.query(CustomerPrice).update({"amount_minor": 1})
    db.commit()
    got = follow(visitor, token).json()
    assert (got["currency"], got["amount_minor"]) == ("USD", 6400)


def test_no_price_when_one_is_missing_and_drawings_have_their_own(team, visitor, db):
    price(db, "roof", 4900)
    price(db, "drawing", 2900)
    token = token_of(send(visitor, products=["roof", "gutter"]))
    assert follow(visitor, token).json()["amount_minor"] is None
    token = token_of(send(visitor, picture()))
    assert follow(visitor, token).json()["amount_minor"] == 2900
    price(db, "gutter", 1500, "EUR")
    token = token_of(send(visitor, products=["roof", "gutter"]))
    assert follow(visitor, token).json()["amount_minor"] is None  # two currencies


# --- starting --------------------------------------------------------------------------------


def test_start_with_an_address_fills_everything_in(team, visitor, db):
    send(visitor)
    row = only(team)
    project = team.post(f"/api/requests/{row['id']}/start", json={}).json()
    assert project["name"] == project["address"] == PLACE["label"]
    assert project["location"]["prep"]["status"] == "queued"
    place = db.execute(text("SELECT building_id, building_source, lon FROM locations")).one()
    assert (place.building_id, place.lon) == ("home", LON) and "overture" in place.building_source
    reports = team.get(f"/api/projects/{project['id']}/reports").json()
    assert reports["customer"] == "Kim Private"
    assert only(team)["project_id"] == project["id"] and only(team)["state"] == "in_work"
    again = team.post(f"/api/requests/{row['id']}/start", json={})
    assert code(again) == (409, "already_started")
    assert again.json()["project_id"] == project["id"]


def test_the_follow_page_shows_the_place(team, visitor):
    token = token_of(send(visitor))
    got = follow(visitor, token).json()
    assert got["photo"] and len(got["outline"]) >= 4
    assert got["steps"][0]["at"] and got["steps"][-1]["at"] is None
    photo = visitor.post("/api/public/follow/photo", json={"token": token})
    assert photo.status_code == 200 and photo.content[:2] == b"\xff\xd8"
    assert photo.headers["photo-by"]
    wrong = visitor.post("/api/public/follow/photo", json={"token": token[:-4] + "AAAA"})
    assert code(wrong) == (404, "request_not_found")
    token = token_of(send(visitor, picture()))
    got = follow(visitor, token).json()
    assert not got["photo"] and got["outline"] == []
    photo = visitor.post("/api/public/follow/photo", json={"token": token})
    assert code(photo) == (404, "no_photo_here")


def test_two_people_starting_at_once_get_one_project(team, visitor):
    send(visitor, picture())
    url = f"/api/requests/{only(team)['id']}/start"
    answers = []
    threads = [
        threading.Thread(target=lambda: answers.append(team.post(url, json={}).status_code))
        for _ in range(3)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(answers) == [201, 409, 409]
    assert len(team.get("/api/projects").json()) == 1


def test_start_with_a_file(team, visitor):
    send(visitor, picture(), place=PLACE, building={"building_id": "home"})
    row = only(team)
    url = f"/api/requests/{row['id']}/start"
    project = team.post(url, json={"source_kind": "photo"}).json()
    assert project["image"]["source_kind"] == "photo" and project["address"] == PLACE["label"]
    assert project["image"]["file_name"] == "plan of Kim.png"


def test_customers_pay_first(team, visitor, db):
    price(db, "roof", 4900)
    company(db, customer_payment=True)
    token = token_of(send(visitor))
    got = follow(visitor, token).json()
    assert got["state"] == "waiting_for_payment"
    assert [(s["name"], s["done"]) for s in got["steps"]] == [
        ("received", True), ("paid", False), ("being_measured", False), ("ready", False),
    ]  # fmt: skip
    url = f"/api/requests/{only(team)['id']}/start"
    assert code(team.post(url, json={})) == (409, "not_paid")
    db.query(CustomerRequest).update({"paid_at": text("now()")})
    db.commit()
    assert only(team)["state"] == "new"
    assert team.post(url, json={}).status_code == 201


def test_filters_and_counts(team, visitor, db):
    started(team, visitor)
    token_of(send(visitor))
    listed = team.get("/api/requests").json()
    assert listed["counts"] == {
        "new": 1, "waiting_for_payment": 0, "in_work": 1, "done": 0, "erased": 0,
    }  # fmt: skip
    for state, n in listed["counts"].items():
        if state != "erased":
            rows = team.get(f"/api/requests?state={state}").json()["requests"]
            assert [r["state"] for r in rows] == [state] * n
    assert len(team.get("/api/requests?limit=1&skip=1").json()["requests"]) == 1


# --- Done when: the follow page ---------------------------------------------------------------


def test_the_follow_page_shows_nothing_of_the_team(team, visitor, db):
    """At every state, nothing of a draft, a note or a person of the team."""
    company(db, customer_reports=True)
    token, project = started(team, visitor)
    url = f"/api/projects/{project}"
    me = team.get("/api/auth/me").json()["user"]["email"]
    team.post(
        f"{url}/checked-values",
        json={"key": "total_area", "value": 900, "unit": "sqft", "note": "INTERNAL customer fussy"},
    )
    revision = draw(team, project)
    area = team.get(url).json()["result"]["totals"]["area_m2"]

    def check(state):
        got = follow(visitor, token)
        assert got.json()["state"] == state
        for secret in (
            me,
            project,
            "INTERNAL",
            "Kim Private",
            "kim@",
            "555 0100",
            "dog",
            str(area),
        ):
            assert secret not in got.text, secret
        return got.json()

    assert check("in_work")["reports"] == []  # drawn, but only a draft
    report = {"token": token, "product": "roof"}
    asked = visitor.post("/api/public/follow/report", json=report)
    assert code(asked) == (409, "not_ready")

    assert confirm(team, project, revision).status_code == 201
    noted = team.post(
        f"{url}/checked-values",
        json={"key": "total_area", "value": 90, "unit": "m2", "note": "INTERNAL customer fussy"},
    )
    assert noted.status_code == 201, noted.text
    assert check("done")["reports"] == ["roof"]
    pdf = visitor.post("/api/public/follow/report", json=report)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    pages = pypdfium2.PdfDocument(io.BytesIO(pdf.content))
    words = "".join(page.get_textpage().get_text_range() for page in pages)
    assert "Alder Roofing" in words and "CHECKED ON SITE" in words
    assert "INTERNAL" not in words and me not in words

    # The roof is changed again: a draft, so the customer sees no numbers and no report.
    draw(team, project)
    assert check("in_work")["reports"] == []
    asked = visitor.post("/api/public/follow/report", json=report)
    assert code(asked) == (409, "not_ready")


def test_the_same_report_is_not_made_twice(team, visitor, db):
    company(db, customer_reports=True)
    token, project = started(team, visitor)
    confirm(team, project, draw(team, project))
    body = {"token": token, "product": "roof"}
    first, second = (visitor.post("/api/public/follow/report", json=body) for _ in range(2))
    assert first.content == second.content
    [row] = team.get(f"/api/projects/{project}/reports").json()["reports"]
    made = [e for e in team.get("/api/audit").json()["entries"] if e["action"] == "report_made"]
    assert [e["actor"] for e in made] == ["customer link"] and row["version"] == 1


def test_downloads_only_when_the_company_allows_them(team, visitor):
    token, project = started(team, visitor)
    confirm(team, project, draw(team, project))
    assert follow(visitor, token).json()["reports"] == []
    for product in ("roof", "gutter"):
        body = {"token": token, "product": product}
        assert code(visitor.post("/api/public/follow/report", json=body)) == (403, "no_download")


def test_made_up_links(team, visitor):
    token = token_of(send(visitor))
    changed = ("A" if token[-1] != "A" else "B") + token[1:]
    other = follow_token(uuid.uuid4())
    for wrong in ("", "x", "é" * 64, changed, token[:-4] + "AAAA", other, other[:20] + token[20:]):
        assert code(follow(visitor, wrong)) == (404, "request_not_found")


def test_every_product_must_be_ready_and_the_customer_is_told_once(team, visitor, db):
    token, project = started(team, visitor, products=["roof", "gutter"])

    def told() -> int:
        db.expire_all()
        subjects = db.execute(select(Email.subject)).scalars()
        return sum("is ready" in s for s in subjects)

    confirm(team, project, draw(team, project))
    assert follow(visitor, token).json()["state"] == "in_work" and told() == 0
    url = f"/api/projects/{project}/takeoffs/gutter"
    assert team.put(url, json={}).status_code == 200
    assert follow(visitor, token).json()["state"] == "done" and told() == 1
    # Corrected and confirmed again: ready again, but no second email.
    confirm(team, project, draw(team, project))
    assert follow(visitor, token).json()["state"] == "done" and told() == 1


# --- erasing ---------------------------------------------------------------------------------


def test_erasing_leaves_an_empty_row(team, visitor, db, tmp_path):
    token, project = started(team, visitor)
    row = only(team)
    assert team.delete(f"/api/requests/{row['id']}").status_code == 204
    listed = team.get("/api/requests").json()
    assert listed["requests"] == [] and listed["counts"]["erased"] == 1
    assert code(follow(visitor, token)) == (404, "request_not_found")
    assert team.get(f"/api/requests/{row['id']}").status_code == 404
    assert team.delete(f"/api/requests/{row['id']}").status_code == 404
    everything = ""
    for table in ("requests", "emails", "projects", "audit_log"):
        everything += str(db.execute(text(f"SELECT t::text FROM {table} t")).all())
    # The project keeps the name the person's own file and address gave it.
    for secret in ("kim@example.com", "555 0100", "dog", "plan of Kim"):
        assert secret not in everything, secret
    assert team.get(f"/api/projects/{project}/reports").json()["customer"] == ""
    assert not list((tmp_path / "data").glob("requests/*"))


def test_another_company_sees_nothing(team, visitor, client_for, db, sign_in):  # noqa: F811
    send(visitor)
    row = only(team)
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    birch = sign_in(TestClient(team.app, raise_server_exceptions=False), other.id)
    assert birch.get("/api/requests").json()["requests"] == []
    for method, path in (("GET", ""), ("GET", "/file"), ("POST", "/start"), ("DELETE", "")):
        answer = birch.request(method, f"/api/requests/{row['id']}{path}", json={})
        assert code(answer) == (404, "request_not_found")


def test_the_email_has_the_name_of_the_company(team, visitor, db, engine):
    from sqlalchemy.orm import sessionmaker

    from app.mail import Mailer
    from app.settings import get_settings

    company(db, name='Älder "Roofs", Inc.')
    send(visitor)
    sent = []
    mailer = Mailer(sessionmaker(engine), sent.append, get_settings())
    while mailer.work_one():
        pass
    kim = next(m for m in sent if m["To"] == "kim@example.com")
    assert kim["From"].addresses[0].display_name == 'Älder "Roofs", Inc.'
    assert kim["Reply-To"] == "office@alder.example"
    office = next(m for m in sent if m["To"] == "office@alder.example")
    assert office["From"].addresses[0].display_name == get_settings().PRODUCT_NAME


def test_the_outline_lies_on_the_quick_photo(team, visitor):
    send(visitor)
    [row] = team.get("/api/requests").json()["requests"]
    near = team.get(f"/api/address/buildings?lon={LON}&lat={LAT}").json()["buildings"]
    home = next(b for b in near if b["id"] == "home")["corners"]
    assert len(row["outline"]) == len(home) == 4
    for got, right in zip(row["outline"], home, strict=True):
        assert got == pytest.approx(right, abs=0.1)
    send(visitor, place=PLACE, building={"building_id": None, "x": 600, "y": 600})
    assert team.get("/api/requests").json()["requests"][0]["outline"] == []
