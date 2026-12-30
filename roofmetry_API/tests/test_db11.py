"""DB-11: API keys, webhooks and usage."""

from datetime import date

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.models import (
    DEFAULT_COMPANY_ID,
    ApiKey,
    ApiUsage,
    Base,
    Company,
    IdempotencyKey,
    WebhookDelivery,
    WebhookEndpoint,
)
from app.tokens import hash_token, new_api_key
from tests.test_db5 import add_user
from tests.test_db8 import add


def api_key(company_id=DEFAULT_COMPANY_ID, **values) -> ApiKey:
    _, prefix, secret_hash = new_api_key()
    data = {
        "company_id": company_id,
        "name": "Office",
        "prefix": prefix,
        "secret_hash": secret_hash,
        "scopes": ["projects:read"],
    }
    return ApiKey(**data | values)


def endpoint(url="https://example.com/hook") -> WebhookEndpoint:
    return WebhookEndpoint(company_id=DEFAULT_COMPANY_ID, url=url)


# --- Done when: the plain key is nowhere in the database -------------------------------------


def test_the_plain_key_is_nowhere_in_the_database(session):
    key, prefix, secret_hash = new_api_key()
    add(session, api_key(prefix=prefix, secret_hash=secret_hash))
    secret = key.removeprefix(prefix)
    assert len(secret) == 32
    looked = 0
    for table in Base.metadata.sorted_tables:
        for row in session.execute(text(f'SELECT t::text FROM "{table.name}" t')).scalars():
            looked += 1
            assert secret not in row
            assert secret.encode().hex() not in row  # nor as bytes
    assert looked >= 2  # the company and the key
    # And yet the key can be found by what its owner sends.
    found = session.execute(select(ApiKey).where(ApiKey.secret_hash == hash_token(key)))
    assert found.scalar_one().prefix == prefix


def test_keys_are_random():
    made = [new_api_key() for _ in range(200)]
    assert len({key for key, _, _ in made}) == 200
    assert all(key.startswith(prefix) and len(prefix) == 12 for key, prefix, _ in made)


# --- Done when: an unknown scope is refused --------------------------------------------------


@pytest.mark.parametrize(
    "scopes", [["everything"], ["projects:read", "projects:delete"], ["Projects:read"], [""]]
)
def test_an_unknown_scope_is_refused(session, scopes):
    with pytest.raises(IntegrityError, match="api_keys_scopes_check"):
        add(session, api_key(scopes=scopes))


def test_every_known_scope_is_accepted(session):
    add(session, api_key(scopes=["projects:read", "projects:write", "address:read"]))


def test_a_key_outlives_the_person_who_made_it(session):
    user = add_user(session)
    key = add(session, api_key(created_by=user.id))
    session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    session.refresh(key)
    assert key.created_by is None and key.revoked_at is None


@pytest.mark.parametrize("name", ["", "x" * 81])
def test_a_key_needs_a_name(session, name):
    with pytest.raises(IntegrityError, match="api_keys_name_check"):
        add(session, api_key(name=name))


# --- usage and repeated requests ----------------------------------------------------------------


def test_one_row_of_usage_per_company_and_day(session):
    day = {"company_id": DEFAULT_COMPANY_ID, "day": date(2026, 6, 30)}
    add(session, ApiUsage(**day, calls=5_000_000_000))
    session.expunge_all()
    with pytest.raises(IntegrityError, match="api_usage_pkey"):
        add(session, ApiUsage(**day, calls=1))


def test_the_same_request_key_is_stored_once_per_company(session):
    other = add(session, Company(name="Birch Roofs"))
    first = {"company_id": DEFAULT_COMPANY_ID, "key": "order-1", "request_hash": "a"}
    kept = add(session, IdempotencyKey(**first))
    assert (kept.status_code, kept.response) == (None, None)
    add(session, IdempotencyKey(**first | {"company_id": other.id}))
    session.expunge_all()
    with pytest.raises(IntegrityError, match="idempotency_keys_pkey"):
        add(session, IdempotencyKey(**first))


# --- webhooks -----------------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["http://example.com", "ftp://example.com", "example.com", ""])
def test_a_webhook_needs_https(session, url):
    with pytest.raises(IntegrityError, match="webhook_endpoints_url_check"):
        add(session, endpoint(url))


def test_a_delivery_starts_waiting_and_ends_with_its_endpoint(session):
    target = add(session, endpoint())
    row = add(
        session, WebhookDelivery(endpoint_id=target.id, event="project.confirmed", payload={})
    )
    assert (row.status, row.attempts, row.last_error) == ("queued", 0, None)
    assert row.run_after == session.execute(select(func.now())).scalar_one()
    nested = session.begin_nested()
    with pytest.raises(IntegrityError, match="webhook_deliveries_status_check"):
        session.execute(text("UPDATE webhook_deliveries SET status = 'lost'"))
    nested.rollback()
    session.execute(text("DELETE FROM webhook_endpoints"))
    session.expire_all()
    assert session.execute(select(WebhookDelivery)).first() is None


def test_deleting_a_company_deletes_all_of_this(session):
    company = add(session, Company(name="Closing company"))
    add(session, api_key(company.id))
    add(session, ApiUsage(company_id=company.id, day=date(2026, 6, 30), calls=1))
    add(session, IdempotencyKey(company_id=company.id, key="k", request_hash="a"))
    session.execute(text("DELETE FROM companies WHERE id = :id"), {"id": company.id})
    session.expire_all()
    for table in (ApiKey, ApiUsage, IdempotencyKey):
        assert session.execute(select(table)).first() is None
