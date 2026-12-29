"""DB-10: customer requests, websites and prices."""

import threading
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    DEFAULT_COMPANY_ID,
    Company,
    CustomerPrice,
    CustomerRequest,
    Measurement,
    Project,
    Website,
)
from app.projects import create_project
from tests.test_db5 import add_measurement, add_user
from tests.test_db8 import add

NOW = datetime(2026, 6, 30, 12, tzinfo=UTC)


def site(company_id=DEFAULT_COMPANY_ID, **values) -> Website:
    data = {
        "company_id": company_id,
        "kind": "site",
        "domain": "example.com",
        "public_key": uuid.uuid4().hex,
        "verify_token": uuid.uuid4().hex,
    }
    return Website(**data | values)


def page(slug="birch-roofs", **values) -> Website:
    return site(**{"kind": "page", "domain": None, "slug": slug} | values)


def request(**values) -> CustomerRequest:
    data = {
        "company_id": DEFAULT_COMPANY_ID,
        "products": ["roof"],
        "address": "1 Main Street",
        "contact_name": "Kim",
        "contact_email": "kim@example.com",
        "consent_at": NOW,
    }
    return CustomerRequest(**data | values)


@pytest.fixture
def other(session) -> Company:
    return add(session, Company(name="Birch Roofs"))


# --- Done when: one company at a time verifies a domain ------------------------------------


def test_a_domain_is_verified_for_one_company_at_a_time(session, other):
    first = add(session, site(verified_at=NOW))
    # Another company may enter it, but not verify it.
    second = add(session, site(other.id))
    nested = session.begin_nested()
    with pytest.raises(IntegrityError, match="websites_one_owner"):
        session.execute(update(Website).where(Website.id == second.id).values(verified_at=NOW))
    nested.rollback()
    # Once the first gives it up, the second may.
    first.disabled = True
    session.flush()
    session.execute(update(Website).where(Website.id == second.id).values(verified_at=NOW))
    nested = session.begin_nested()
    with pytest.raises(IntegrityError, match="websites_one_owner"):
        session.execute(update(Website).where(Website.id == first.id).values(disabled=False))
    nested.rollback()


def test_two_companies_verifying_at_the_same_moment(engine):
    with Session(engine) as s:
        birch = add(s, Company(name="Birch Roofs")).id
        ids = [add(s, site()).id, add(s, site(birch)).id]
        s.commit()
    results = []
    start = threading.Barrier(2)

    def verify(website_id):
        start.wait()
        try:
            with engine.begin() as conn:
                conn.execute(
                    update(Website).where(Website.id == website_id).values(verified_at=NOW)
                )
            results.append("verified")
        except IntegrityError:
            results.append("refused")

    threads = [threading.Thread(target=verify, args=(i,)) for i in ids]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM websites"))
        conn.execute(text("DELETE FROM companies WHERE id = :id"), {"id": birch})
    assert sorted(results) == ["refused", "verified"]


def test_capital_letters_do_not_make_another_domain(session):
    with pytest.raises(IntegrityError, match="websites_domain_check"):
        add(session, site(domain="Example.com"))


@pytest.mark.parametrize(
    ("website", "rule"),
    [
        (lambda: site(kind="page"), "websites_check"),
        (lambda: site(domain=None), "websites_check"),
        (lambda: site(slug="abc"), "websites_check"),
        (lambda: page(domain="example.com"), "websites_check"),
        (lambda: site(kind="shop"), "websites_"),
        (lambda: page("ab"), "websites_slug_check"),
        (lambda: page("-abc"), "websites_slug_check"),
        (lambda: page("a/b/c"), "websites_slug_check"),
    ],
)
def test_wrong_websites_are_refused(session, website, rule):
    with pytest.raises(IntegrityError, match=rule):
        add(session, website())


def test_website_defaults_and_slugs(session, other):
    first = add(session, page())
    assert (first.products, first.auto_prepare, first.disabled) == (["roof"], False, False)
    with pytest.raises(IntegrityError, match="websites_slug_key"):
        add(session, page(company_id=other.id))


# --- Done when: a request keeps its price ---------------------------------------------------


def test_a_request_keeps_its_price_when_the_list_changes(session):
    price = add(
        session,
        CustomerPrice(
            company_id=DEFAULT_COMPANY_ID, product="roof", currency="USD", amount_minor=4900
        ),
    )
    sent = add(session, request(currency=price.currency, amount_minor=price.amount_minor))
    price.amount_minor, price.currency = 9900, "EUR"
    session.flush()
    session.refresh(sent)
    assert (sent.amount_minor, sent.currency) == (4900, "USD")
    session.delete(price)
    session.flush()
    session.refresh(sent)
    assert (sent.amount_minor, sent.currency) == (4900, "USD")


@pytest.mark.parametrize(
    ("values", "rule"),
    [
        ({"product": "garden"}, "customer_prices_product_check"),
        ({"currency": "usd"}, "customer_prices_currency_check"),
        ({"amount_minor": 0}, "customer_prices_amount_minor_check"),
    ],
)
def test_wrong_prices_are_refused(session, values, rule):
    data = {"product": "roof", "currency": "USD", "amount_minor": 100} | values
    with pytest.raises(IntegrityError, match=rule):
        add(session, CustomerPrice(company_id=DEFAULT_COMPANY_ID, **data))


@pytest.mark.parametrize(
    ("values", "rule"),
    [
        ({"products": []}, "requests_products_check"),
        ({"currency": "USD"}, "requests_check"),
        ({"amount_minor": 5}, "requests_check"),
        ({"currency": "USD", "amount_minor": 0}, "requests_amount_minor_check"),
        ({"lat": 86}, "requests_lat_check"),
        ({"lon": 181}, "requests_lon_check"),
        ({"note": "x" * 1001}, "requests_note_check"),
        ({"consent_at": None}, "consent_at"),
    ],
)
def test_wrong_requests_are_refused(session, values, rule):
    with pytest.raises(IntegrityError, match=rule):
        add(session, request(**values))


def test_a_request_outlives_its_project_website_and_customer(session):
    customer = add_user(session, "kim@example.com")
    project = create_project(
        session, DEFAULT_COMPANY_ID, "Kim's roof", customer_user_id=customer.id
    )
    website = add(session, page())
    sent = add(
        session,
        request(project_id=project.id, website_id=website.id, customer_user_id=customer.id),
    )
    session.execute(text("DELETE FROM users WHERE id = :id"), {"id": customer.id})
    session.expire_all()
    assert session.get(Project, project.id).customer_user_id is None
    session.execute(text("DELETE FROM projects"))
    session.execute(text("DELETE FROM websites"))
    session.expire_all()
    kept = session.execute(select(CustomerRequest)).scalar_one()
    assert kept.id == sent.id
    assert (kept.project_id, kept.website_id, kept.customer_user_id) == (None, None, None)


# --- measurements nobody confirmed ------------------------------------------------------------


def test_older_measurements_count_as_confirmed_by_a_person(session):
    project = create_project(session, DEFAULT_COMPANY_ID, "Lot 7")
    m = add_measurement(session, project.id, confirmed_by=None)
    assert m.automatic is False
    # The mark cannot be changed afterwards, like everything else in the row.
    with pytest.raises(Exception, match="confirmed measurements cannot be changed"):
        session.execute(update(Measurement).values(automatic=True))
