"""API-36: your data. The search at the end of each erasing looks into every table and every
file, so a new table that keeps something is noticed here."""

import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app import exporting, keeping
from app.accounts import hash_password
from app.alerts import raise_alert
from app.erasing import BOOKS
from app.exporting import LEFT_OUT, OF_MEASUREMENT, OF_PROJECT, WHOLE
from app.keeping import DataKeeper
from app.models import (
    DEFAULT_COMPANY_ID,
    AuditEntry,
    Base,
    Commission,
    Company,
    CreditEntry,
    CustomerRequest,
    Email,
    Export,
    FileDeletion,
    IdempotencyKey,
    Payment,
    PaymentAccount,
    Plan,
    Project,
    Subscription,
    User,
    WebhookDelivery,
    WebhookEndpoint,
)
from tests.test_api14 import confirm
from tests.test_api25 import (  # noqa: F401
    client_for,
    code,
    company,
    db,
    draw,
    follow,
    no_internet,
    overture,
    picture,
    release_root,
    send,
    started,
    team,
    token_of,
    visitor,
)
from tests.test_api28 import open_account, person  # noqa: F401
from tests.test_api31 import money_tables  # noqa: F401

PASSWORD = "correct horse battery"
HASH = hash_password(PASSWORD)
KIM = "kim@example.com"
PRIVATE = (KIM, "Kim Private", "555 0100", "dog is friendly")


@pytest.fixture
def files(team):  # noqa: F811
    return team.app.state.storage


@pytest.fixture
def ann(team, db, money_tables):  # noqa: F811
    """The owner, with a password."""
    db.execute(text("UPDATE users SET password_hash = :h"), {"h": HASH})
    db.commit()
    yield team
    db.rollback()
    for table in (
        "exports", "file_deletions", "alerts", "commissions", "payments", "subscriptions",
        "payment_accounts", "webhook_endpoints", "idempotency_keys", "building_groups",
    ):  # fmt: skip
        db.execute(text(f"DELETE FROM {table}"))
    db.execute(
        text("INSERT INTO companies (id, name) VALUES (:id, 'My company') ON CONFLICT DO NOTHING"),
        {"id": DEFAULT_COMPANY_ID},
    )
    db.execute(text("UPDATE companies SET closed_at = NULL, retention_days = NULL"))
    db.commit()


@pytest.fixture
def keeper(engine, files):
    return DataKeeper(sessionmaker(engine, expire_on_commit=False), files)


def work(keeper) -> int:
    keeper._next_look = 0.0
    count = 0
    while keeper.work_one():
        count += 1
        assert count < 50
    return count


def search(db, storage, *needles) -> list[str]:  # noqa: F811
    """Where any of these words stands: in every row of every table, and in the names and
    contents of all files."""
    db.rollback()
    found = []
    for table in Base.metadata.sorted_tables:
        rows = db.execute(text(f"SELECT t::text FROM {table.name} t")).scalars()
        for row in rows:
            found += [table.name for n in needles if n.lower() in row.lower()]
    for path in storage.root.rglob("*"):
        name = path.relative_to(storage.root).as_posix()
        data = path.read_bytes() if path.is_file() else b""
        found += [name for n in needles if n in name or n.encode() in data]
    return sorted(set(found))


def erase(client, project, password=PASSWORD):
    return client.post(f"/api/projects/{project}/erase", json={"password": password})


# --- Done when: after erasing, nothing is found ---------------------------------------------------------


@pytest.fixture
def lived(ann, visitor, db, files):  # noqa: F811
    """A project with a full life. Returns (project id, request id)."""
    hook = WebhookEndpoint(company_id=DEFAULT_COMPANY_ID, url="https://example.com/hook")
    account = PaymentAccount(
        company_id=DEFAULT_COMPANY_ID, provider="stripe", account_ref="acct_alder"
    )
    db.add_all([hook, account])
    db.commit()
    company(db, customer_reports=True)
    token = token_of(send(visitor, picture()))
    open_account(visitor, db, token)
    request = ann.get("/api/requests").json()["requests"][0]["id"]
    project = ann.post(f"/api/requests/{request}/start", json={}).json()["id"]
    root = f"/api/projects/{project}"
    confirm(ann, project, draw(ann, project))
    assert ann.post(f"{root}/reports", json={"customer": "Kim Private"}).status_code == 201
    assert ann.put(f"{root}/side-photos/north", files={"file": ("a.png", picture())}).is_success
    # A payment link to an address that stands nowhere else.
    db.add(
        Payment(
            id=uuid.uuid4(), company_id=DEFAULT_COMPANY_ID, kind="customer", provider="stripe",
            provider_ref="p_paid", request_id=uuid.UUID(request), project_id=uuid.UUID(project),
            currency="USD", amount_minor=4900, status="paid",
        )
    )  # fmt: skip
    db.add(
        Payment(
            id=uuid.uuid4(), company_id=DEFAULT_COMPANY_ID, kind="customer", provider="stripe",
            project_id=uuid.UUID(project), currency="USD", amount_minor=100,
        )
    )  # fmt: skip
    db.add(
        Email(to_email="spouse@example.com", subject="Alder Roofing: your payment", body="",
              status="sent", company_id=DEFAULT_COMPANY_ID)
    )  # fmt: skip
    db.add(
        CreditEntry(
            company_id=DEFAULT_COMPANY_ID, delta=-1, reason="measurement", ref=f"{project}:roof"
        )
    )
    db.add(
        IdempotencyKey(
            company_id=DEFAULT_COMPANY_ID, key="k", request_hash="x", status_code=201,
            response={"id": project, "name": "Kim Private"},
        )
    )  # fmt: skip
    db.commit()
    assert db.query(WebhookDelivery).count() >= 1
    group = ann.post(
        "/api/groups",
        json={
            "name": "Two houses",
            "buildings": [
                {"label": "A", "project_id": project},
                {"label": "B", "project_id": other_project(ann)},
            ],
        },
    )
    assert group.status_code == 201, group.text
    files.put(f"groups/{group.json()['id']}/reports/x.pdf", b"Kim Private")
    return project, request


def other_project(client, name="Somebody else") -> str:
    answer = client.post(
        "/api/projects",
        data={"name": name, "source_kind": "photo"},
        files={"file": ("a.png", picture())},
    )
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def test_after_erasing_a_search_finds_nothing(ann, visitor, db, files, keeper, lived):  # noqa: F811
    project, _ = lived
    ann.post("/api/data/exports")
    work(keeper)  # an export that holds it all
    words = (project, *PRIVATE, "spouse@example.com")
    before = search(db, files, *words)
    # The search itself works: it knows all these places.
    for place in (
        "projects", "images", "requests", "users", "emails", "audit_log", "webhook_deliveries",
        "idempotency_keys", "payments", "credit_ledger", "reports", "side_photos",
    ):  # fmt: skip
        assert place in before, place
    assert any(p.startswith(project) for p in before) and list(files.root.glob("exports/*/*"))

    assert erase(ann, project).status_code == 204

    # Only the books: the entry in the credits that says what was charged.
    assert search(db, files, project) == ["credit_ledger"]
    assert search(db, files, *PRIVATE, "spouse@example.com") == []
    assert not list(files.root.glob("exports/*/*")) and db.query(Export).count() == 0
    assert db.query(FileDeletion).count() == 0
    # The payment is still in the books, and no open link can be paid any more.
    paid, open_link = db.execute(select(Payment).order_by(Payment.amount_minor.desc())).scalars()
    assert (paid.status, paid.project_id) == ("paid", None) and open_link.status == "failed"
    # Kim's own way in is gone, and so is the follow page.
    assert visitor.get("/api/my/requests").status_code == 401
    # The rest of the company is as before.
    assert [p["name"] for p in ann.get("/api/projects").json()] == ["Somebody else"]
    assert ann.get("/api/groups").json()[0]["name"] == "Two houses"
    said = db.execute(select(AuditEntry).where(AuditEntry.action == "project_erased")).scalar_one()
    assert (said.target, said.detail) == ("", {})


def test_the_password_is_needed(ann, db, files, person):  # noqa: F811
    project = other_project(ann)
    assert code(erase(ann, project, "wrong password")) == (403, "wrong_password")
    assert ann.get(f"/api/projects/{project}").status_code == 200
    assert erase(person("manager"), project).status_code == 403
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    bob = person("owner", at=birch.id)
    db.execute(text("UPDATE users SET password_hash = :h"), {"h": HASH})
    db.commit()
    assert code(erase(bob, project)) == (404, "project_not_found")
    assert erase(ann, project).status_code == 204
    assert code(erase(ann, project)) == (404, "project_not_found")


def test_a_customer_with_another_project_stays(ann, visitor, db, files):  # noqa: F811
    first_link, first = started(ann, visitor)
    second_link, second = started(ann, visitor)
    assert erase(ann, first).status_code == 204
    assert follow(visitor, first_link).status_code == 404
    assert follow(visitor, second_link).status_code == 200
    assert "requests" in search(db, files, KIM)
    erase(ann, second)
    assert search(db, files, KIM) == []


def test_somebody_of_the_team_is_not_erased(ann, visitor, db, person):  # noqa: F811
    staff = person("staff", KIM)
    _, project = started(ann, visitor)
    assert erase(ann, project).status_code == 204
    assert staff.get("/api/projects").status_code == 200


def test_an_account_at_another_company_stays_there(ann, visitor, db, person):  # noqa: F811
    token = token_of(send(visitor))
    open_account(visitor, db, token)
    birch = Company(name="Birch")
    db.add(birch)
    db.flush()
    kim = db.execute(select(User).where(User.email == KIM)).scalar_one()
    db.execute(
        text("INSERT INTO memberships (company_id, user_id, role) VALUES (:c, :u, 'customer')"),
        {"c": birch.id, "u": kim.id},
    )
    db.commit()
    request = ann.get("/api/requests").json()["requests"][0]["id"]
    project = ann.post(f"/api/requests/{request}/start", json={}).json()["id"]
    erase(ann, project)
    left = db.execute(text("SELECT company_id FROM memberships WHERE user_id = :u"), {"u": kim.id})
    assert list(left.scalars()) == [birch.id]


def test_files_that_cannot_be_deleted_now(ann, db, files, keeper, monkeypatch):  # noqa: F811
    project = other_project(ann)
    right = type(files).delete

    def locked(*_):
        raise PermissionError("in use")

    monkeypatch.setattr(files, "delete", locked)
    assert erase(ann, project).status_code == 204
    assert (files.root / project).exists() and db.query(FileDeletion).count() == 1
    work(keeper)  # still locked: tried again in an hour
    db.rollback()
    assert db.query(FileDeletion).count() == 1
    monkeypatch.setattr(files, "delete", lambda key: right(files, key))
    db.execute(text("UPDATE file_deletions SET run_after = now()"))
    db.commit()
    work(keeper)
    assert not (files.root / project).exists() and search(db, files, project) == []


def test_a_project_that_is_being_prepared(ann, db, files, keeper):  # noqa: F811
    """The worker may still write a photo after the erasing."""
    project = other_project(ann)
    db.execute(
        text(
            "INSERT INTO locations (project_id, label, lon, lat, match, geocoder, prep_status)"
            " VALUES (:p, 'x', -84, 38, 'exact', 'x', 'running')"
        ),
        {"p": project},
    )
    db.commit()
    erase(ann, project)
    files.put(f"{project}/late/working-1.png", b"photo")
    db.execute(text("UPDATE file_deletions SET run_after = now()"))
    db.commit()
    work(keeper)
    assert search(db, files, project) == []


# --- the export ------------------------------------------------------------------------------------------------


def test_an_export_holds_everything(ann, visitor, db, files, keeper, lived):  # noqa: F811
    project, _ = lived
    asked = ann.post("/api/data/exports")
    assert asked.status_code == 202 and asked.json()["exports"][0]["state"] == "queued"
    assert code(ann.post("/api/data/exports")) == (409, "export_running")
    work(keeper)
    [row] = ann.get("/api/data").json()["exports"]
    assert row["state"] == "ready" and row["size_bytes"] > 1000
    ends = datetime.fromisoformat(row["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < ends <= timedelta(days=7)
    mail = db.execute(select(Email).where(Email.subject == "Your data is ready")).scalar_one()
    assert f"export={row['id']}" in mail.body

    got = ann.get(f"/api/data/exports/{row['id']}/file")
    assert got.status_code == 200 and int(got.headers["content-length"]) == len(got.content)
    book = zipfile.ZipFile(io.BytesIO(got.content))
    assert book.testzip() is None
    names = book.namelist()
    [about] = [n for n in names if n.endswith("project.json") and project[:8] in n]
    life = json.loads(book.read(about))
    assert life["id"] == project and len(life["measurements"]) == 1 and life["drawing"]
    assert len(life["reports"]) == 1 and life["images"][0]["storage_key"]
    folder = about.rsplit("/", 1)[0]
    # Every file, unchanged.
    for key in files.keys(project):
        assert book.read(f"{folder}/files/{key.removeprefix(project + '/')}") == files.get(key)
    asked_for = json.loads(book.read(next(n for n in names if n.endswith("request.json"))))
    assert asked_for["contact_email"] == KIM
    people = {p["email"]: p["role"] for p in json.loads(book.read("company.json"))["people"]}
    assert people[KIM] == "customer" and "owner" in people.values()
    # No secrets.
    everything = b"".join(book.read(n) for n in names if n.endswith(".json")).decode()
    for secret in ("password", "token_hash", "secret_hash", "totp", "argon2", "verify_token"):
        assert secret not in everything, secret


def test_every_table_is_exported_or_left_out_on_purpose():
    models = [*WHOLE.values(), *OF_PROJECT.values(), *OF_MEASUREMENT.values()]
    named = {m.__tablename__ for m in models}
    named |= {"companies", "projects", "building_groups", "requests", "memberships", "users"}
    named |= {"commissions"}
    assert not named & set(LEFT_OUT) - {"plans"}
    assert named | set(LEFT_OUT) == set(Base.metadata.tables)


def test_who_gets_the_export(ann, db, keeper, person):  # noqa: F811
    ann.post("/api/data/exports")
    work(keeper)
    [row] = ann.get("/api/data").json()["exports"]
    url = f"/api/data/exports/{row['id']}/file"
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    assert person("manager").get(url).status_code == 403
    assert code(person("owner", at=birch.id).get(url)) == (404, "export_not_found")
    assert TestClient(ann.app).get(url).status_code == 401


def test_after_seven_days_it_is_gone(ann, db, files, keeper):  # noqa: F811
    ann.post("/api/data/exports")
    work(keeper)
    [row] = ann.get("/api/data").json()["exports"]
    db.execute(text("UPDATE exports SET expires_at = now()"))
    db.commit()
    url = f"/api/data/exports/{row['id']}/file"
    assert code(ann.get(url)) == (404, "export_not_found")
    assert ann.get("/api/data").json()["exports"] == []
    work(keeper)
    assert not list(files.root.glob("exports/*/*")) and db.query(Export).count() == 0


def test_something_erased_while_the_zip_is_made(ann, db, files, keeper, monkeypatch):  # noqa: F811
    project = other_project(ann)
    ann.post("/api/data/exports")
    right = keeping.write_export

    def slow(*args):
        right(*args)
        assert erase(ann, project).status_code == 204

    monkeypatch.setattr(keeping, "write_export", slow)
    work(keeper)
    assert not list(files.root.glob("exports/*/*")) and search(db, files, project) == []


def test_an_export_that_fails(ann, db, files, keeper, monkeypatch):  # noqa: F811
    def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(keeping, "write_export", broken)
    ann.post("/api/data/exports")
    for _ in range(3):
        db.execute(text("UPDATE exports SET run_after = now()"))
        db.commit()
        keeper.work_one()
    assert ann.get("/api/data").json()["exports"][0]["state"] == "failed"
    assert ann.post("/api/data/exports").status_code == 202  # another try


def test_a_missing_file_does_not_stop_the_export(ann, db, files, keeper, monkeypatch):  # noqa: F811
    project = other_project(ann)
    right = files.get

    def lost(key):
        if key.endswith("original"):
            raise FileNotFoundError(key)
        return right(key)

    monkeypatch.setattr(files, "get", lost)
    ann.post("/api/data/exports")
    work(keeper)
    [row] = ann.get("/api/data").json()["exports"]
    book = zipfile.ZipFile(io.BytesIO(ann.get(f"/api/data/exports/{row['id']}/file").content))
    [missing] = json.loads(book.read("missing-files.json"))
    assert project[:8] in missing


@pytest.mark.parametrize("name", ["../../evil", "a/b\\c:d", "CON.", "", "日本 roof"])
def test_folder_names_are_safe(name):
    made = exporting._name(name, uuid.UUID(int=0))
    assert not set(made) & set('/\\:*?"<>|.') and made.endswith(" 00000000")


# --- how long -----------------------------------------------------------------------------------------------------


def age(db, project, days):  # noqa: F811
    for table, column in (("projects", "updated_at"), ("outlines", "updated_at")):
        key = "id" if table == "projects" else "project_id"
        db.execute(
            text(f"UPDATE {table} SET {column} = now() - make_interval(days => :d) WHERE {key}=:p"),
            {"d": days, "p": project},
        )
    db.commit()


def test_projects_go_after_the_chosen_time(ann, visitor, db, files, keeper):  # noqa: F811
    old, new, used = (other_project(ann, n) for n in ("Old", "New", "Used"))
    age(db, old, 91)
    age(db, new, 89)
    confirm(ann, used, draw(ann, used))
    age(db, used, 200)  # but it was measured today
    send(visitor)
    db.execute(text("UPDATE requests SET created_at = now() - interval '91 days'"))
    db.commit()
    work(keeper)  # no limit is set
    assert len(ann.get("/api/projects").json()) == 3
    assert ann.get("/api/data/keep?days=90").json() == {"projects": 1, "requests": 1}
    body = {"days": 90, "password": PASSWORD}
    assert code(ann.put("/api/data/keep", json=body | {"password": "x"})) == (403, "wrong_password")
    assert ann.put("/api/data/keep", json=body).json()["keep_days"] == 90
    work(keeper)
    assert {p["name"] for p in ann.get("/api/projects").json()} == {"New", "Used"}
    assert search(db, files, old, KIM) == []
    assert ann.put("/api/data/keep", json=body | {"days": None}).json()["keep_days"] is None


@pytest.mark.parametrize("days", [29, 3651, 90.5, "90", True])
def test_odd_times(ann, days):
    assert ann.put("/api/data/keep", json={"days": days, "password": PASSWORD}).status_code == 422


def test_what_stays_too_long_is_noticed(ann, db, keeper):  # noqa: F811
    project = other_project(ann)
    age(db, project, 40)
    company(db, retention_days=30)
    assert keeping.overdue(db) == {"projects kept too long": 1}
    work(keeper)
    db.rollback()
    assert keeping.overdue(db) == {}


def test_one_that_fails_does_not_stop_the_others(ann, db, keeper, monkeypatch):  # noqa: F811
    bad, good = other_project(ann), other_project(ann)
    age(db, bad, 41)
    age(db, good, 40)
    company(db, retention_days=30)
    right = keeping.erase_project

    def sometimes(session, project_id, actor):
        if str(project_id) == bad:
            raise RuntimeError
        return right(session, project_id, actor)

    monkeypatch.setattr(keeping, "erase_project", sometimes)
    work(keeper)
    assert [p["id"] for p in ann.get("/api/projects").json()] == [bad]


# --- closing the company -------------------------------------------------------------------------------------------


def close(client, password=PASSWORD):
    return client.post("/api/data/close", json={"password": password})


def test_closing_and_changing_their_mind(ann, visitor, db, keeper):  # noqa: F811
    assert code(close(ann, "wrong")) == (403, "wrong_password")
    done = close(ann)
    day = datetime.fromisoformat(done.json()["erased_on"]) - datetime.now(UTC)
    assert timedelta(days=29, hours=23) < day <= timedelta(days=30)
    mail = db.execute(select(Email).where(Email.subject.contains("will be erased"))).scalar_one()
    assert "Alder Roofing" in mail.body
    assert send(visitor).status_code == 404  # no new customers
    assert code(close(ann)) == (409, "closing_already")
    work(keeper)
    other_project(ann)  # the team works on until the day
    db.execute(text("UPDATE companies SET closing_at = now() + interval '1 minute'"))
    db.commit()
    work(keeper)
    assert ann.post("/api/data/keep-company").json()["erased_on"] is None
    assert code(ann.post("/api/data/keep-company")) == (409, "not_closing")
    work(keeper)
    assert len(ann.get("/api/projects").json()) == 1 and send(visitor).status_code == 201


def test_a_running_plan_is_ended_first(ann, db):  # noqa: F811
    db.add(Plan(id="m", title="M", period="month", credits=1, currency="USD", amount_minor=1))
    db.flush()
    plan = Subscription(
        company_id=DEFAULT_COMPANY_ID, plan_id="m", provider="stripe", status="active"
    )
    db.add(plan)
    db.commit()
    assert code(close(ann)) == (409, "plan_running")
    plan.ends_at_period_end = True
    db.commit()
    assert close(ann).status_code == 200


def closed_long_ago(db, keeper):  # noqa: F811
    db.execute(
        text("UPDATE companies SET closing_at = now() WHERE id = :i"), {"i": DEFAULT_COMPANY_ID}
    )
    db.commit()
    work(keeper)
    db.execute(text("UPDATE file_deletions SET run_after = now()"))
    db.commit()
    work(keeper)
    db.expire_all()


def test_after_30_days_nothing_is_left(ann, visitor, db, files, keeper, lived, person):  # noqa: F811
    project, _ = lived
    owner = ann.get("/api/auth/me").json()["user"]["email"]
    birch = Company(name="Birch")
    db.add(birch)
    db.commit()
    bob = person("owner", at=birch.id)
    theirs = other_project(bob)
    ann.post("/api/data/exports")
    closed_long_ago(db, keeper)
    words = (str(DEFAULT_COMPANY_ID), "Alder", "alder", project, owner, *PRIVATE)
    assert search(db, files, *words) == []
    assert db.get(Company, DEFAULT_COMPANY_ID) is None
    assert ann.get("/api/projects").status_code == 401
    # The other company is untouched.
    assert [p["id"] for p in bob.get("/api/projects").json()] == [theirs]
    assert (files.root / theirs).exists()


def test_the_books_stay(ann, visitor, db, files, keeper, lived):  # noqa: F811
    """Paid orders, their credits and the name on the receipt."""
    birch = Company(name="Birch", is_partner=True)
    db.add(birch)
    db.flush()
    paid = Payment(
        id=uuid.uuid4(), company_id=DEFAULT_COMPANY_ID, kind="platform", provider="stripe",
        provider_ref="p_books", currency="USD", amount_minor=4900, credits=25, status="paid",
        receipt_no=7,
    )  # fmt: skip
    db.add(paid)
    db.flush()
    db.add(
        Commission(payment_id=paid.id, partner_id=birch.id, company_id=DEFAULT_COMPANY_ID,
                   currency="USD", basis_minor=4900, rate_bp=1000, amount_minor=490)
    )  # fmt: skip
    db.commit()
    closed_long_ago(db, keeper)
    row = db.get(Company, DEFAULT_COMPANY_ID)
    assert (row.name, row.contact, row.notify_email) == ("Alder Roofing", "", "")
    assert row.closed_at and row.closing_at is None
    assert [p.receipt_no for p in db.execute(select(Payment)).scalars()] == [7]
    # Everything that still names the company belongs to the books.
    left = set(search(db, files, str(DEFAULT_COMPANY_ID)))
    assert left == {"companies", *BOOKS}
    assert search(db, files, *PRIVATE, "office@alder.example") == []


def test_checks_and_alerts_hold_nothing_about_anybody(ann, db, files, lived):  # noqa: F811
    raise_alert(db, "jobs", {"problem": "x"})
    db.commit()
    erase(ann, lived[0])
    assert search(db, files, lived[0]) == ["credit_ledger"]


def test_erasing_the_details_of_a_request_still_works(ann, visitor, db, files):  # noqa: F811
    send(visitor, picture())
    request = ann.get("/api/requests").json()["requests"][0]["id"]
    assert ann.delete(f"/api/requests/{request}").status_code == 204
    assert not (files.root / "requests").exists()
    assert db.execute(select(CustomerRequest.contact_email)).scalar_one() == ""
    assert db.query(Project).count() == 0
