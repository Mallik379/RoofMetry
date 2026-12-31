"""API-35: the platform page, checks that run by themselves, numbers and logs."""

import http.client
import json
import logging
import os
import time
import uuid
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app import cleaning, health_checks, metrics
from app.alerts import raise_alert
from app.health_checks import PLACES, HealthChecks, all_checks
from app.logs import JsonLines
from app.models import (
    DEFAULT_COMPANY_ID,
    Alert,
    CheckRun,
    CreditEntry,
    Email,
    Invite,
    Payment,
    Schedule,
)
from app.settings import get_settings
from app.sources import PHOTO_SOURCES, ROUGH_PHOTOS
from app.sources.base import PhotoFound, PhotoSource, SourceDown
from app.storage import LocalStorage
from tests.test_api25 import (  # noqa: F401
    client_for,
    code,
    company,
    db,
    no_internet,
    overture,
    release_root,
    team,
    visitor,
)
from tests.test_api28 import person  # noqa: F401


class Photos(PhotoSource):
    """Kentucky's name, without the internet."""

    def __init__(self) -> None:
        super().__init__(name="kyfromabove-ortho", area="Kentucky")
        self.down = self.empty = False
        self.asked = 0

    def list_photos(self, lon, lat, grid):
        self.asked += 1
        if self.down:
            raise SourceDown(self.name)
        day = date(2024, 3, 1)
        return [] if self.empty else [PhotoFound(self.name, "1", day, day)]

    def fetch(self, found, grid):
        return np.zeros((2, 2, 3))


@pytest.fixture
def world(engine, tmp_path, db):  # noqa: F811
    """The runner with one photo source, and a way to say "run this check now"."""
    source = Photos()
    settings = get_settings().model_copy(update={"BACKUP_DIR": None, "DATABASE_MAX_GB": 0})
    storage = LocalStorage(tmp_path / "files")
    checks = all_checks(settings, storage, [source], [], pause_s=0)
    runner = HealthChecks(sessionmaker(engine, expire_on_commit=False), checks)

    def run(name: str) -> CheckRun:
        db.rollback()
        runner.work_one() if not runner._planned else None
        db.execute(text("UPDATE schedules SET next_run = now() + interval '1 day'"))
        db.execute(text("UPDATE schedules SET next_run = now() WHERE name = :n"), {"n": name})
        db.commit()
        assert runner.work_one() is True
        assert runner.work_one() is False
        db.expire_all()
        return db.execute(
            select(CheckRun).where(CheckRun.name == name).order_by(CheckRun.created_at.desc())
        ).scalars().first()  # fmt: skip

    run.source, run.runner, run.storage = source, runner, storage
    yield run
    db.rollback()
    for table in ("schedules", "check_runs", "alerts", "credit_ledger", "payments"):
        db.execute(text(f"DELETE FROM {table}"))
    db.commit()


@pytest.fixture
def boss(person, db):  # noqa: F811
    """Platform staff, signed in with two steps. Only a customer in the company."""
    client = person("customer")
    db.execute(
        text("UPDATE users SET platform_role = 'admin', totp_on = true WHERE id = :id"),
        {"id": client.id},
    )
    db.execute(
        text("UPDATE login_sessions SET second_factor = true WHERE user_id = :id"),
        {"id": client.id},
    )
    db.commit()
    return client


PHOTO = "photos:kyfromabove-ortho"


def open_alerts(boss):
    answer = boss.get("/api/platform/alerts")
    assert answer.status_code == 200, answer.text
    return answer.json()


# --- Done when: one source off, one alert ----------------------------------------------------------


def test_a_source_that_is_off_opens_one_alert(world, boss, db):  # noqa: F811
    assert world(PHOTO).status == "ok" and open_alerts(boss) == []
    world.source.down = True
    assert world(PHOTO).status == "problem"
    [alert] = open_alerts(boss)
    assert alert["source"] == PHOTO and "does not answer" in alert["what"] and alert["todo"]
    # The second failure opens no other one.
    world(PHOTO)
    [same] = open_alerts(boss)
    assert same["id"] == alert["id"] and same["since"] == alert["since"]
    assert same["last_seen"] > alert["last_seen"]
    assert db.query(Alert).count() == 1
    [shown] = [s for s in boss.get("/api/platform/sources").json() if s["name"] in PHOTO]
    assert (shown["state"], shown["area"]) == ("problem", "Kentucky") and shown["checked_at"]
    # It works again: the alert says so and stays until a person closes it.
    world.source.down = False
    world(PHOTO)
    [again] = open_alerts(boss)
    assert again["works_again"] is True


def test_one_hiccup_is_no_problem(world, monkeypatch):
    seen = []

    def once(lon, lat, grid):
        seen.append(1)
        if len(seen) == 1:
            raise SourceDown("x")
        return [PhotoFound("x", "1", date(2024, 1, 1), date(2024, 1, 1))]

    monkeypatch.setattr(world.source, "list_photos", once)
    assert world(PHOTO).status == "ok" and len(seen) == 2


def test_a_closed_alert_does_not_come_back_at_once(world, boss, db):  # noqa: F811
    world.source.down = True
    world(PHOTO)
    [alert] = open_alerts(boss)
    url = f"/api/platform/alerts/{alert['id']}/close"
    for wrong in ({"decision": "noted"}, {"decision": "noted", "note": "  "},
                  {"decision": "maybe", "note": "x"}):  # fmt: skip
        assert boss.post(url, json=wrong).status_code == 422
    done = boss.post(url, json={"decision": "noted", "note": "Their server moves this week."})
    assert done.status_code == 200 and done.json()["decision"] == "noted"
    assert code(boss.post(url, json={"decision": "noted", "note": "x"})) == (409, "closed_already")
    world(PHOTO)
    assert open_alerts(boss) == []
    [closed] = boss.get("/api/platform/alerts?closed=true").json()
    assert closed["note"] == "Their server moves this week."
    # Another problem of the same source is news.
    world.source.down, world.source.empty = False, True
    world(PHOTO)
    [other] = open_alerts(boss)
    boss.post(f"/api/platform/alerts/{other['id']}/close", json={"decision": "noted", "note": "x"})
    # So is the old one, once it had worked, or after a week.
    world.source.empty = False
    world(PHOTO)
    world.source.down = True
    world(PHOTO)
    [third] = open_alerts(boss)
    boss.post(f"/api/platform/alerts/{third['id']}/close", json={"decision": "noted", "note": "x"})
    world(PHOTO)
    assert open_alerts(boss) == []
    db.execute(text("UPDATE alerts SET closed_at = closed_at - interval '8 days'"))
    db.commit()
    world(PHOTO)
    assert len(open_alerts(boss)) == 1
    row = db.execute(text("SELECT actor, target FROM audit_log LIMIT 1")).one()
    assert row == (boss.email, PHOTO)


def test_a_check_that_breaks_is_a_problem_too(world, boss, db, monkeypatch):  # noqa: F811
    def broken(*_):
        raise RuntimeError("Kim, 12 Sample St")

    monkeypatch.setattr(world.source, "list_photos", broken)
    row = world(PHOTO)
    assert row.status == "failed" and "Kim" not in json.dumps(row.output)
    [alert] = open_alerts(boss)
    assert alert["facts"] == {"error": "RuntimeError"}
    # The others still run.
    assert world("jobs").status == "ok"


# --- the timetable --------------------------------------------------------------------------------------------


def test_each_check_runs_when_its_time_comes(world, db):  # noqa: F811
    while world.runner.work_one():
        pass
    names = set(db.execute(select(CheckRun.name)).scalars())
    assert names == {
        PHOTO, "jobs", "emails", "webhooks", "storage", "database", "backups", "ledger",
        "websites", "old_data",
    }  # fmt: skip
    assert set(db.execute(select(CheckRun.status)).scalars()) == {"ok"}
    db.commit()
    db.execute(text("UPDATE schedules SET next_run = now() - interval '1 s' WHERE name = 'jobs'"))
    db.commit()
    assert [world.runner.work_one(), world.runner.work_one()] == [True, False]
    assert db.query(CheckRun).filter(CheckRun.name == "jobs").count() == 2


def test_two_workers_do_not_run_one_check_twice(world, db, engine):  # noqa: F811
    while world.runner.work_one():
        pass
    db.execute(text("UPDATE schedules SET next_run = now() WHERE name = 'jobs'"))
    db.commit()
    with engine.begin() as other:  # another worker has just taken it
        other.execute(text("SELECT 1 FROM schedules WHERE name = 'jobs' FOR UPDATE"))
        assert world.runner.work_one() is False


def test_a_check_that_is_gone_leaves_the_list(world, db):  # noqa: F811
    db.add(Schedule(name="photos:old", every=timedelta(hours=1)))
    db.commit()
    world.runner.work_one()
    db.expire_all()
    assert db.get(Schedule, "photos:old") is None


def test_every_source_has_a_place_to_ask_about():
    for source in (*PHOTO_SOURCES, ROUGH_PHOTOS):
        assert source.covers(*PLACES[source.name]), source.name


# --- what each check finds ----------------------------------------------------------------------------------------


def test_emails_that_wait(world, db):  # noqa: F811
    old = datetime.now(UTC) - timedelta(hours=1)
    db.add(Email(to_email="kim@example.com", subject="Hello Kim", body="x", run_after=old))
    db.commit()
    row = world("emails")
    assert row.status == "problem" and row.output["facts"] == {"waiting": 1, "late": 1}
    assert "kim" not in json.dumps(row.output).lower()
    db.execute(text("DELETE FROM emails"))
    for status, count in (("failed", 3), ("sent", 1)):
        for _ in range(count):
            db.add(Email(to_email="a@example.com", subject="x", body="", status=status))
    db.commit()
    assert "could not be sent" in world("emails").output["says"]


def test_projects_that_wait(world, team, db):  # noqa: F811
    db.execute(
        text(
            "WITH p AS (INSERT INTO projects (company_id, name) VALUES (:c, 'Kim') RETURNING id)"
            " INSERT INTO locations (project_id, label, lon, lat, match, geocoder, prep_changed_at)"
            " SELECT id, '12 Sample St', -84.5, 38, 'exact', 'x', now() - interval '31 min' FROM p"
        ),
        {"c": DEFAULT_COMPANY_ID},
    )
    db.commit()
    row = world("jobs")
    assert row.status == "problem" and row.output["facts"]["late"] == 1
    assert "Sample" not in json.dumps(row.output)


def test_payments_and_credits_that_do_not_agree(world, db):  # noqa: F811
    def pay(**more):
        row = Payment(
            id=uuid.uuid4(), company_id=DEFAULT_COMPANY_ID, kind="platform", provider="stripe",
            currency="USD", amount_minor=100, credits=10, **more,
        )  # fmt: skip
        db.add(row)
        db.flush()
        return row

    def entry(row, delta, reason="purchase", ref=None):
        ref = ref or str(row.id)
        db.add(CreditEntry(company_id=DEFAULT_COMPANY_ID, delta=delta, reason=reason, ref=ref))
        db.commit()

    good, back, part = pay(status="paid"), pay(status="refunded"), pay(status="paid")
    pay(status="pending")
    for row in (good, back, part):
        entry(row, 10)
    entry(back, -4, "refund", f"{back.id}:40")
    entry(back, -6, "refund", f"{back.id}:100")
    entry(part, -5, "refund", f"{part.id}:50")
    assert world("ledger").status == "ok"
    none = pay(status="paid")  # paid, and no credits came
    db.commit()
    row = world("ledger")
    assert row.output["facts"]["payments"] == [str(none.id)]
    entry(none, 10)
    assert world("ledger").status == "ok"
    ghost = uuid.uuid4()  # credits without a payment
    entry(None, 10, ref=str(ghost))
    assert world("ledger").output["facts"]["payments"] == [str(ghost)]
    # It only tells. Nothing was put right.
    assert db.query(CreditEntry).count() == 8


def test_backups(tmp_path):
    look = health_checks._backups
    assert look(None, True).ok and not look(None, False).ok
    folder = tmp_path / "backups"
    assert look(folder, False).key == "none"
    folder.mkdir()
    (folder / "empty.dump").write_bytes(b"")
    assert look(folder, False).key == "none"
    file = folder / "a.dump"
    file.write_bytes(b"x")
    assert look(folder, False).ok
    old = time.time() - 27 * 3600
    os.utime(file, (old, old))
    assert look(folder, False).key == "old"


def test_room(world, tmp_path, db, monkeypatch):  # noqa: F811
    assert world("storage").status == "ok" and not list(world.storage.root.rglob("*.*"))
    monkeypatch.setattr(health_checks, "free_space", lambda _: (1024**3, 100 * 1024**3))
    assert health_checks._storage(world.storage).key == "full"

    def broken(*_):
        raise OSError

    monkeypatch.setattr(world.storage, "put", broken)
    assert health_checks._storage(world.storage).key == "broken"
    assert health_checks._database(db, 0).ok
    assert health_checks._database(db, 0.001).key == "full"
    db.rollback()


# --- old rows ----------------------------------------------------------------------------------------------------------


def test_old_rows_are_removed_and_missed_when_not(world, db):  # noqa: F811
    old = datetime.now(UTC) - timedelta(days=40)
    db.add_all(
        [
            Email(to_email="old@example.com", subject="x", body="", status="sent", created_at=old),
            Email(to_email="new@example.com", subject="x", body="", status="sent"),
            Email(to_email="waits@example.com", subject="x", body="x", created_at=old),
            Invite(company_id=DEFAULT_COMPANY_ID, email="old@example.com", role="staff",
                   token_hash=b"1", expires_at=old),
            Invite(company_id=DEFAULT_COMPANY_ID, email="new@example.com", role="staff",
                   token_hash=b"2", expires_at=datetime.now(UTC) + timedelta(days=1)),
        ]
    )  # fmt: skip
    db.commit()
    row = world("old_data")
    assert row.status == "problem"
    assert row.output["facts"] == {"old emails": 1, "old invites": 1}
    db.execute(text("UPDATE schedules SET next_run = now() WHERE name = :n"), {"n": cleaning.NAME})
    db.commit()
    assert world.runner.work_one() is True
    left = set(db.execute(select(Email.to_email)).scalars())
    assert left == {"new@example.com", "waits@example.com"}
    assert list(db.execute(select(Invite.email)).scalars()) == ["new@example.com"]
    assert world("old_data").status == "ok"


# --- who sees it --------------------------------------------------------------------------------------------------------


def test_only_staff_with_two_steps(world, boss, person, team, db):  # noqa: F811
    assert code(team.get("/api/platform")) == (403, "not_allowed")
    db.execute(text("UPDATE users SET platform_role = 'super_admin'"))
    db.commit()
    assert code(team.get("/api/platform")) == (403, "two_step_needed")
    db.execute(text("UPDATE users SET totp_on = true"))
    db.commit()
    # Switched on, but this browser signed in before with the password alone.
    assert code(team.get("/api/platform")) == (403, "two_step_needed")
    fresh = person("staff")
    db.execute(
        text("UPDATE users SET platform_role = 'admin', totp_on = true WHERE id = :i"),
        {"i": fresh.id},
    )
    db.commit()
    assert code(fresh.get("/api/platform")) == (403, "two_step_needed")
    assert boss.get("/api/platform").status_code == 200
    # The platform role opens no projects.
    assert boss.get("/api/projects").status_code == 403


def test_the_numbers(world, boss, team, db):  # noqa: F811
    db.execute(text("INSERT INTO projects (company_id, name) VALUES (:c, 'Kim Private')"),
               {"c": DEFAULT_COMPANY_ID})  # fmt: skip
    db.commit()
    seen = boss.get("/api/platform").json()
    assert seen["companies"]["all"] == 1 and seen["worker_running"] is False
    world("jobs")
    raise_alert(db, f"payment:{uuid.uuid4()}", {"problem": "This was paid twice.", "ref": "p_1"})
    db.commit()
    seen = boss.get("/api/platform").json()
    assert seen["worker_running"] is True and seen["open_alerts"] == 1
    [alert] = open_alerts(boss)
    assert alert["what"] == "This was paid twice." and alert["facts"] == {"ref": "p_1"}
    assert "provider" in alert["todo"]
    paths = ("", "/checks", "/checks/jobs", "/sources", "/alerts")
    for path in paths:
        answer = boss.get(f"/api/platform{path}")
        assert answer.status_code == 200 and "Kim" not in answer.text, path


def test_run_now(world, boss, db):  # noqa: F811
    world("jobs")
    assert boss.post("/api/platform/checks/jobs/run").status_code == 202
    assert world.runner.work_one() is True
    assert len(boss.get("/api/platform/checks/jobs").json()) == 2
    assert code(boss.post("/api/platform/checks/none/run")) == (404, "check_not_found")
    photo = boss.get(f"/api/platform/checks/{PHOTO}")
    assert photo.status_code == 200 and photo.json() == []


# --- numbers for Prometheus -------------------------------------------------------------------------------------------------


def test_numbers_for_prometheus(world, engine, db):  # noqa: F811
    world.source.down = True
    world(PHOTO)
    server = metrics.serve("127.0.0.1:0", sessionmaker(engine), world.storage)

    def ask(path):
        # Plain http: urllib would prepare https too, which antivirus programs can break.
        line = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        line.request("GET", path)
        answer = line.getresponse()
        return answer.status, answer.headers["Content-Type"], answer.read().decode()

    try:
        status, kind, words = ask("/metrics")
        assert status == 200 and kind.startswith("text/plain; version=0.0.4")
        assert ask("/api")[0] == 404
        lines = words.splitlines()
    finally:
        server.shutdown()
        server.server_close()
    assert "app_companies 1" in lines and "app_open_alerts 1" in lines
    assert f'app_check_ok{{check="{PHOTO}"}} 0' in lines
    assert all(line.startswith("#") or len(line.rsplit(" ", 1)) == 2 for line in lines)


@pytest.mark.parametrize("address", ["0.0.0.0:9100", "8.8.8.8:9100", "9100", "example.com:1"])
def test_numbers_are_not_for_the_internet(address):
    with pytest.raises(ValueError):
        metrics.internal(address)


# --- logs ------------------------------------------------------------------------------------------------------------------------


def line(record) -> dict:
    return json.loads(JsonLines().format(record))


def test_a_log_line_is_json_without_personal_data():
    def record(name, words, args, error=None):
        return logging.LogRecord(name, logging.WARNING, "x.py", 1, words, args, error)

    seen = line(record("app.mail", "not sent to %s", ("kim.p+1@example.co.uk",)))
    assert seen["message"] == "not sent to (email)" and seen["level"] == "warning"
    assert datetime.fromisoformat(seen["time"]).tzinfo is not None
    web = ("203.0.113.9:5000", "GET", "/api/projects?q=12+Sample+St", "1.1", 200)
    seen = line(record("uvicorn.access", '%s - "%s %s HTTP/%s" %d', web))
    assert (seen["method"], seen["path"], seen["status"]) == ("GET", "/api/projects", 200)
    assert "203.0" not in json.dumps(seen) and "Sample" not in json.dumps(seen)
    try:
        raise ValueError("Kim lives at 12 Sample St")
    except ValueError as error:
        seen = line(record("app", "failed", (), (type(error), error, error.__traceback__)))
    assert seen["error"] == "ValueError" and "test_api35.py" in seen["at"][-1]
    assert "Kim" not in json.dumps(seen)


def test_the_web_server_writes_json_on_a_server(tmp_path):
    """The real programs, as on a server: every line can be read as JSON."""
    import subprocess
    import sys

    words = (
        "import logging, uvicorn\n"
        "uvicorn.Config('app.main:app')\n"  # sets its own lines up first
        "import app.main\n"
        "logging.getLogger('uvicorn.error').info('started')\n"
        "logging.getLogger('uvicorn.access').info('%s - \"%s %s HTTP/%s\" %d',"
        " '203.0.113.9:1', 'GET', '/api/health?a=b', '1.1', 200)\n"
        "logging.getLogger('app.x').warning('to %s', 'kim@example.com')\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", words], check=False, capture_output=True, text=True, timeout=120,
        env=os.environ | {"ENVIRONMENT": "production"},
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    lines = [json.loads(one) for one in done.stderr.strip().splitlines()]
    assert [one.get("path") or one["message"] for one in lines] == [
        "started", "/api/health", "to (email)",
    ]  # fmt: skip
    assert "203.0" not in done.stdout + done.stderr


def test_the_app_knows_whether_somebody_runs_the_platform(boss, team):  # noqa: F811
    assert boss.get("/api/auth/me").json()["user"]["platform_staff"] is True
    assert team.get("/api/auth/me").json()["user"]["platform_staff"] is False
