"""DB-7: people, roles, sign-in and email."""

import uuid
from datetime import UTC, datetime

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.accounts import hash_password
from app.main import create_app
from app.models import (
    DEFAULT_COMPANY_ID,
    AuditEntry,
    Company,
    Email,
    Invite,
    LoginSession,
    Membership,
    PasswordReset,
    User,
)
from app.projects import create_project
from app.storage import LocalStorage
from tests.conftest import alembic_config
from tests.test_db5 import add_user
from tests.test_db8 import add

PASSWORD = "correct horse battery"
SOON = datetime(2036, 1, 1, tzinfo=UTC)


def empty(engine):
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))
        conn.execute(text("DELETE FROM users"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})


# --- Done when: everybody keeps their company and role --------------------------------------


@pytest.fixture
def before(engine, migrated_url):
    """The database as it was before DB-7, with people in it."""
    cfg = alembic_config(migrated_url)
    command.downgrade(cfg, "0013")
    try:
        with engine.begin() as conn:
            other = conn.execute(
                text("INSERT INTO companies (name) VALUES ('Birch') RETURNING id")
            ).scalar_one()
            people = {
                "ann@example.com": (DEFAULT_COMPANY_ID, "owner"),
                "ben@example.com": (DEFAULT_COMPANY_ID, "staff"),
                "cy@example.com": (other, "owner"),
            }
            for email, (company, role) in people.items():
                user_id = conn.execute(
                    text(
                        "INSERT INTO users (company_id, email, password_hash, role, created_at) "
                        "VALUES (:c, :e, 'hash', :r, '2026-01-02') RETURNING id"
                    ),
                    {"c": company, "e": email, "r": role},
                ).scalar_one()
                conn.execute(
                    text("INSERT INTO login_sessions VALUES (:t, :u, now() + interval '1 day')"),
                    {"t": email.encode(), "u": user_id},
                )
        yield cfg, people
    finally:
        command.upgrade(cfg, "head")
        empty(engine)


def test_everybody_from_before_keeps_their_company_and_role(engine, before):
    cfg, people = before
    command.upgrade(cfg, "head")
    with Session(engine) as s:
        rows = s.execute(
            select(User, Membership).join(Membership, Membership.user_id == User.id)
        ).all()
        assert {u.email: (m.company_id, m.role) for u, m in rows} == people
        assert all(m.created_at == u.created_at and u.password_hash == "hash" for u, m in rows)
        assert not any(u.disabled or u.totp_on or u.platform_role for u, _ in rows)
        assert s.execute(select(LoginSession)).first() is None  # signed out once
    # And back again.
    command.downgrade(cfg, "0013")
    with engine.connect() as conn:
        old = conn.execute(text("SELECT email, company_id, role FROM users")).all()
    assert {e: (c, r) for e, c, r in old} == people


@pytest.mark.parametrize("problem", ["several companies", "no company", "a new role"])
def test_going_down_is_refused_when_something_would_be_lost(engine, migrated_url, problem):
    cfg = alembic_config(migrated_url)
    version = text("SELECT version_num FROM alembic_version")
    with engine.connect() as conn:
        before = conn.execute(version).scalar_one()
    try:
        with Session(engine) as s:
            user = add_user(s, role="manager" if problem == "a new role" else "owner")
            if problem == "several companies":
                other = add(s, Company(name="Birch"))
                add(s, Membership(company_id=other.id, user_id=user.id, role="staff"))
            elif problem == "no company":
                s.execute(text("DELETE FROM memberships"))
            s.commit()
        with pytest.raises(DBAPIError, match="cannot go back"):
            command.downgrade(cfg, "0013")
        with engine.connect() as conn:  # nothing was half done
            assert conn.execute(version).scalar_one() == before
            assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 1
            conn.execute(text("SELECT * FROM audit_log"))
    finally:
        command.upgrade(cfg, "head")
        empty(engine)


# --- Done when: removed from one company, still in the other ----------------------------------


def test_removing_a_person_from_one_company_keeps_them_in_the_other(session):
    other = add(session, Company(name="Birch"))
    user = add_user(session)
    add(session, Membership(company_id=other.id, user_id=user.id, role="staff"))
    session.execute(
        text("DELETE FROM memberships WHERE company_id = :c"), {"c": DEFAULT_COMPANY_ID}
    )
    session.expire_all()
    left = session.execute(select(Membership)).scalar_one()
    assert (left.company_id, left.user_id, left.role) == (other.id, user.id, "staff")
    assert session.get(User, user.id).email == "anna@example.com"


def test_one_role_per_person_and_company(session):
    user = add_user(session)
    session.expunge_all()
    with pytest.raises(IntegrityError, match="memberships_pkey"):
        add(session, Membership(company_id=DEFAULT_COMPANY_ID, user_id=user.id, role="staff"))


# --- signing in with the new tables --------------------------------------------------------------


@pytest.fixture
def ann(engine, tmp_path):
    """Ann owns the default company and works for Birch, which she joined later."""
    app = create_app(engine, LocalStorage(tmp_path / "data"))
    with Session(engine) as s:
        birch = add(s, Company(name="Birch"))
        user = add_user(s, "ann@example.com", password_hash=hash_password(PASSWORD))
        later = datetime(2036, 1, 1, tzinfo=UTC)
        add(
            s,
            Membership(company_id=birch.id, user_id=user.id, role="staff", created_at=later),
        )
        create_project(s, DEFAULT_COMPANY_ID, "Ann's roof")
        create_project(s, birch.id, "Birch's roof")
        s.commit()
        ids = {"user": user.id, "birch": birch.id}
    yield lambda: TestClient(app, raise_server_exceptions=False), ids
    empty(engine)


def login(client):
    body = {"email": "ann@example.com", "password": PASSWORD}
    return client.post("/api/auth/login", json=body)


def names(client) -> list[str]:
    return [p["name"] for p in client.get("/api/projects").json()]


def run(engine, sql, **values):
    with engine.begin() as conn:
        conn.execute(text(sql), values)


def test_a_session_belongs_to_one_company(engine, ann):
    browser, _ = ann
    client = browser()
    body = login(client).json()
    assert (body["company"]["id"], body["user"]["role"]) == (str(DEFAULT_COMPANY_ID), "owner")
    assert client.get("/api/auth/me").json() == body and names(client) == ["Ann's roof"]
    with Session(engine) as s:
        assert s.execute(select(LoginSession.company_id)).scalar_one() == DEFAULT_COMPANY_ID


def test_somebody_removed_from_a_company_is_out_at_once(engine, ann):
    browser, _ = ann
    client = browser()
    login(client)
    run(engine, "DELETE FROM memberships WHERE company_id = :c", c=DEFAULT_COMPANY_ID)
    # Not signed in, and above all not suddenly inside the other company.
    assert client.get("/api/projects").status_code == 401
    # Signing in again leads to the company that is left.
    body = login(client).json()
    assert (body["company"]["name"], body["user"]["role"]) == ("Birch", "staff")
    assert names(client) == ["Birch's roof"]


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE users SET disabled = true",
        "DELETE FROM memberships",
    ],
)
def test_who_may_not_work_with_projects_does_not_get_in(engine, ann, change):
    browser, _ = ann
    client = browser()
    login(client)
    run(engine, change)
    assert client.get("/api/projects").status_code == 401
    answer = login(client)
    assert (answer.status_code, answer.json()["code"]) == (403, "no_company")
    assert client.get("/api/projects").status_code == 401
    # Without the right password nobody learns about it.
    wrong = client.post("/api/auth/login", json={"email": "ann@example.com", "password": "no"})
    assert (wrong.status_code, wrong.json()["code"]) == (401, "wrong_sign_in")


@pytest.mark.parametrize("role", ["customer", "partner"])
def test_customers_and_partners_sign_in_but_see_no_projects(engine, ann, role):
    browser, _ = ann
    client = browser()
    login(client)
    run(engine, f"UPDATE memberships SET role = '{role}'")
    for _ in range(2):  # at once in the open browser, and after signing in again
        answer = client.get("/api/projects")
        assert (answer.status_code, answer.json()["code"]) == (403, "not_allowed")
        assert login(client).json()["user"]["role"] == role


def test_a_manager_gets_in(engine, ann):
    browser, _ = ann
    run(engine, "UPDATE memberships SET role = 'manager'")
    assert login(browser()).json()["user"]["role"] == "manager"


# --- the other tables ------------------------------------------------------------------------------


def test_an_invite(session):
    user = add_user(session)
    data = {"company_id": DEFAULT_COMPANY_ID, "email": "new@example.com", "expires_at": SOON}
    made = add(session, Invite(**data, role="customer", token_hash=b"1", created_by=user.id))
    assert made.accepted_at is None
    for values, rule in (
        ({"role": "partner", "token_hash": b"2"}, "invites_role_check"),
        ({"role": "staff", "token_hash": b"1"}, "invites_token_hash_key"),
    ):
        nested = session.begin_nested()
        with pytest.raises(IntegrityError, match=rule):
            add(session, Invite(**data, **values))
        nested.rollback()
    session.execute(text("DELETE FROM users"))
    session.expire_all()
    assert session.get(Invite, made.id).created_by is None


def test_a_password_reset_ends_with_its_user(session):
    user = add_user(session)
    add(session, PasswordReset(token_hash=b"1", user_id=user.id, expires_at=SOON))
    session.execute(text("DELETE FROM users"))
    session.expire_all()
    assert session.execute(select(PasswordReset)).first() is None


def test_an_email_starts_waiting(session):
    row = add(session, Email(to_email="a@example.com", subject="Hi", body="link"))
    assert (row.status, row.attempts, row.last_error) == ("queued", 0, None)


def test_the_activity_log_outlives_the_company(session):
    company = add(session, Company(name="Closing company"))
    row = add(session, AuditEntry(company_id=company.id, actor="ann", action="sign_in"))
    assert (row.target, row.detail) == ("", {})
    session.execute(text("DELETE FROM companies WHERE id = :id"), {"id": company.id})
    session.refresh(row)
    assert (row.company_id, row.actor) == (None, "ann")


def test_an_unknown_platform_role_is_refused(session):
    add_user(session, "boss@example.com", platform_role="super_admin")
    with pytest.raises(IntegrityError, match="users_platform_role_check"):
        add_user(session, f"{uuid.uuid4()}@example.com", platform_role="owner")
