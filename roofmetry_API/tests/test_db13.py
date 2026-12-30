"""DB-13: health checks, alerts and data keeping."""

import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.alerts import raise_alert
from app.models import Alert, CheckRun, Company, Schedule
from tests.test_db5 import add_user
from tests.test_db8 import add


@pytest.fixture
def clean(engine):
    yield
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM alerts"))


# --- Done when: a second problem updates the open alert --------------------------------------


def test_a_second_problem_updates_the_open_alert(engine, clean):
    ids = []
    for n in (1, 2):
        with Session(engine) as s:
            ids.append(raise_alert(s, "photos", {"down": n}))
            s.commit()
        time.sleep(0.02)
    assert ids[0] == ids[1]
    with Session(engine) as s:
        alert = s.execute(select(Alert)).scalar_one()
    assert alert.detail == {"down": 2} and alert.last_seen > alert.opened_at
    assert (alert.closed_at, alert.decision, alert.note) == (None, None, None)


def test_another_source_opens_its_own(session):
    assert raise_alert(session, "photos", {}) != raise_alert(session, "heights", {})


def test_after_closing_a_new_problem_opens_a_new_alert(session):
    first = raise_alert(session, "photos", {"n": 1})
    session.execute(
        text("UPDATE alerts SET closed_at = now(), decision = 'noted' WHERE id = :id"),
        {"id": first},
    )
    second = raise_alert(session, "photos", {"n": 2})
    assert second != first
    session.expire_all()
    assert session.get(Alert, first).detail == {"n": 1}  # history stays as it was
    # The closed one cannot be opened again beside the new one.
    with pytest.raises(IntegrityError, match="alerts_one_open"):
        session.execute(text("UPDATE alerts SET closed_at = NULL WHERE id = :id"), {"id": first})


def test_the_same_problem_seen_by_many_workers_at_once(engine, clean):
    ids = []
    start = threading.Barrier(6)

    def see(n):
        start.wait()
        with Session(engine) as s:
            ids.append(raise_alert(s, "photos", {"worker": n}))
            s.commit()

    threads = [threading.Thread(target=see, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    with Session(engine) as s:
        assert s.execute(select(func.count()).select_from(Alert)).scalar_one() == 1
    assert len(ids) == 6 and len(set(ids)) == 1


def test_an_unknown_decision_is_refused_and_a_decision_outlives_its_person(session):
    user = add_user(session)
    alert = add(session, Alert(source="photos", detail={}, decision="approved", decided_by=user.id))
    session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    session.refresh(alert)
    assert (alert.decision, alert.decided_by) == ("approved", None)
    with pytest.raises(IntegrityError, match="alerts_decision_check"):
        add(session, Alert(source="heights", detail={}, decision="maybe"))


# --- schedules and checks -----------------------------------------------------------------------


def test_a_schedule_is_due_at_once(session):
    row = add(session, Schedule(name="photos", every=timedelta(hours=6)))
    assert row.every == timedelta(hours=6)
    assert (row.enabled, row.failures) == (True, 0)
    assert row.next_run == session.execute(select(func.now())).scalar_one()


def test_check_runs(session):
    add(session, CheckRun(name="photos", status="ok", output={}, ms=12))
    with pytest.raises(IntegrityError, match="check_runs_status_check"):
        add(session, CheckRun(name="photos", status="fine", output={}, ms=12))


# --- keeping data ----------------------------------------------------------------------------------


@pytest.mark.parametrize("days", [None, 30, 3650])
def test_how_long_projects_are_kept(session, days):
    company = add(session, Company(name="Birch", retention_days=days))
    assert (company.retention_days, company.closing_at, company.closed_at) == (days, None, None)


@pytest.mark.parametrize("days", [0, 29, 3651])
def test_too_short_or_too_long_is_refused(session, days):
    with pytest.raises(IntegrityError, match="companies_retention_days_check"):
        add(session, Company(name="Birch", retention_days=days))
