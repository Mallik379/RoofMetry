"""DB-5: accounts."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from app.models import DEFAULT_COMPANY_ID, Company, LoginSession, Measurement, Membership, User
from app.projects import create_project
from app.tokens import hash_token, new_login_token
from tests.conftest import alembic_config

FINAL = "confirmed measurements cannot be changed"


def add_user(session, email="anna@example.com", **values) -> User:
    """A person in a company, by default the owner of the default one."""
    company_id = values.pop("company_id", DEFAULT_COMPANY_ID)
    role = values.pop("role", "owner")
    user = User(**{"email": email, "password_hash": "not-a-real-hash"} | values)
    session.add(user)
    session.flush()
    session.add(Membership(company_id=company_id, user_id=user.id, role=role))
    session.flush()
    session.refresh(user)
    return user


def add_measurement(session, project_id, confirmed_by, version=1) -> Measurement:
    m = Measurement(
        project_id=project_id,
        version=version,
        engine_version="1.0.0",
        outline={"corners": {"c1": {"x": 1, "y": 2}}},
        result={"can_confirm": True},
        plan_area_m2=80.0,
        area_m2=89.44,
        estimated_share=0.09,
        source={"provider": "test"},
        confirmed_by=confirmed_by,
    )
    session.add(m)
    session.flush()
    session.refresh(m)
    return m


def whole_row(session, measurement_id) -> dict:
    return dict(
        session.execute(text("SELECT * FROM measurements WHERE id = :id"), {"id": measurement_id})
        .mappings()
        .one()
    )


# --- Done when: email differing only in capital letters ---------------------------


@pytest.mark.parametrize("second", ["Anna@Example.com", "ANNA@EXAMPLE.COM", "anna@example.com"])
def test_two_users_cannot_share_an_email(session, second):
    add_user(session, "anna@example.com")
    with pytest.raises(IntegrityError, match="users_email"):
        add_user(session, second, role="staff")


def test_same_email_rule_holds_across_companies(session):
    other = Company(name="Other company")
    session.add(other)
    session.flush()
    add_user(session, "anna@example.com")
    with pytest.raises(IntegrityError, match="users_email"):
        add_user(session, "Anna@example.com", company_id=other.id)


def test_different_emails_are_fine(session):
    add_user(session, "anna@example.com")
    add_user(session, "ben@example.com", role="staff")


def test_email_is_kept_as_typed(session):
    assert add_user(session, "Anna@Example.com").email == "Anna@Example.com"


# --- Done when: deleting a user keeps their confirmed measurements ---------------


def test_deleting_a_user_keeps_their_measurements(session):
    user = add_user(session)
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    m = add_measurement(session, project.id, confirmed_by=user.id)
    before = whole_row(session, m.id)

    session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})

    after = whole_row(session, m.id)
    assert after["confirmed_by"] is None
    assert {k: v for k, v in after.items() if k != "confirmed_by"} == {
        k: v for k, v in before.items() if k != "confirmed_by"
    }


def test_deleting_a_user_keeps_all_their_versions(session):
    user = add_user(session)
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    for version in (1, 2, 3):
        add_measurement(session, project.id, confirmed_by=user.id, version=version)
    session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    rows = session.execute(
        select(Measurement.version, Measurement.confirmed_by)
        .where(Measurement.project_id == project.id)
        .order_by(Measurement.version)
    ).all()
    assert rows == [(1, None), (2, None), (3, None)]


# --- The trigger allows exactly that one change ------------------------------------


def try_update(session, measurement_id, assignment):
    nested = session.begin_nested()
    try:
        session.execute(
            text(f"UPDATE measurements SET {assignment} WHERE id = :id"), {"id": measurement_id}
        )
    finally:
        nested.rollback()


@pytest.mark.parametrize(
    "assignment",
    [
        "area_m2 = 1",
        "confirmed_by = NULL, area_m2 = 1",  # null plus another change
        "confirmed_by = NULL, source = '{}'",
        "confirmed_by = NULL, created_at = created_at - interval '1 day'",
        "confirmed_by = :other",  # another user
    ],
)
def test_other_changes_are_still_refused(session, assignment):
    user = add_user(session)
    other = add_user(session, "ben@example.com", role="staff")
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    m = add_measurement(session, project.id, confirmed_by=user.id)
    before = whole_row(session, m.id)
    nested = session.begin_nested()
    with pytest.raises(ProgrammingError, match=FINAL):
        session.execute(
            text(f"UPDATE measurements SET {assignment} WHERE id = :id"),
            {"id": m.id, "other": other.id},
        )
    nested.rollback()
    assert whole_row(session, m.id) == before


def test_a_user_cannot_be_added_to_an_old_measurement(session):
    user = add_user(session)
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    m = add_measurement(session, project.id, confirmed_by=None)
    with pytest.raises(ProgrammingError, match=FINAL):
        try_update(session, m.id, f"confirmed_by = '{user.id}'")


def test_null_stays_refused_when_already_null(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    m = add_measurement(session, project.id, confirmed_by=None)
    with pytest.raises(ProgrammingError, match=FINAL):
        try_update(session, m.id, "confirmed_by = NULL")


def test_deleting_a_company_removes_its_members_and_projects(session):
    company = Company(name="Closing company")
    session.add(company)
    session.flush()
    user = add_user(session, "closing@example.com", company_id=company.id)
    project = create_project(session, company.id, "Their roof")
    add_measurement(session, project.id, confirmed_by=user.id)
    session.execute(text("DELETE FROM companies WHERE id = :id"), {"id": company.id})
    assert session.execute(select(Membership)).first() is None
    # Since DB-7 the person stays: they may belong to another company too.
    assert session.execute(select(User.id)).scalars().all() == [user.id]
    assert (
        session.execute(select(Measurement).where(Measurement.project_id == project.id)).first()
        is None
    )


# --- users and login sessions ------------------------------------------------------


@pytest.mark.parametrize("role", ["admin", "Owner", ""])
def test_wrong_role_is_refused(session, role):
    with pytest.raises(IntegrityError, match="memberships_role_check"):
        add_user(session, role=role)


def test_user_needs_an_existing_company(session):
    with pytest.raises(IntegrityError, match="memberships_company_id_fkey"):
        add_user(session, company_id=uuid.uuid4())


def test_only_the_token_hash_is_stored(session):
    user = add_user(session)
    token, token_hash = new_login_token()
    session.add(
        LoginSession(
            token_hash=token_hash,
            user_id=user.id,
            company_id=DEFAULT_COMPANY_ID,
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
    )
    session.flush()
    stored = session.execute(text("SELECT token_hash FROM login_sessions")).scalars().all()
    assert stored == [hash_token(token)]
    assert token.encode() not in stored[0]
    assert len(stored[0]) == 32


def test_tokens_are_random():
    tokens = {new_login_token()[0] for _ in range(100)}
    assert len(tokens) == 100


def test_deleting_a_user_ends_their_login_sessions(session):
    user = add_user(session)
    for _ in range(2):
        session.add(
            LoginSession(
                token_hash=new_login_token()[1],
                user_id=user.id,
                company_id=DEFAULT_COMPANY_ID,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
    session.flush()
    session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    assert session.execute(select(LoginSession)).first() is None


# --- going down ---------------------------------------------------------------------


def test_downgrade_brings_back_the_strict_trigger(engine, migrated_url):
    cfg = alembic_config(migrated_url)
    command.downgrade(cfg, "0005")
    try:
        with Session(engine) as s:
            tables = (
                s.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
                )
                .scalars()
                .all()
            )
            assert "users" not in tables and "login_sessions" not in tables
            body = s.execute(
                text("SELECT prosrc FROM pg_proc WHERE proname = 'measurements_are_final'")
            ).scalar_one()
            assert "confirmed_by" not in body
            assert FINAL in body
    finally:
        command.upgrade(cfg, "head")
