"""API-1: app skeleton, health and the shared error shape."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db import make_engine
from app.deps import get_db
from app.main import create_app
from app.settings import Settings, get_settings


@pytest.fixture
def app(engine) -> FastAPI:
    return create_app(engine)


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def down_client(main_url) -> TestClient:
    """The app pointed at a port where no PostgreSQL runs: the database is down."""
    url = make_url(main_url).set(host="127.0.0.1", port=1).render_as_string(False)
    return TestClient(create_app(make_engine(url)), raise_server_exceptions=False)


def assert_error_shape(response, status: int, code: str) -> dict:
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == code
    assert isinstance(body["message"], str) and body["message"].endswith(".")
    return body


# --- Done when: health 200 with the database up, 503 with it down -----------------


def test_health_is_200_with_the_database_up(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "up"}


def test_health_is_503_with_the_database_down(down_client, main_url):
    response = down_client.get("/api/health")
    body = assert_error_shape(response, 503, "database_down")
    password = make_url(main_url).password
    assert password not in response.text  # never leak connection details
    assert "127.0.0.1" not in body["message"]


# --- Done when: an invalid request returns {code, message} -------------------------


class Thing(BaseModel):
    name: str
    count: int


@pytest.fixture
def client_with_test_routes(app) -> TestClient:
    """The real app with two extra routes, only for these tests."""

    @app.post("/api/test-things")
    def make_thing(thing: Thing) -> dict:
        return thing.model_dump()

    @app.get("/api/test-crash")
    def crash() -> dict:
        raise RuntimeError("secret internal detail")

    return TestClient(app, raise_server_exceptions=False)


def test_wrong_type_returns_code_and_message(client_with_test_routes):
    response = client_with_test_routes.post("/api/test-things", json={"name": "x", "count": "many"})
    body = assert_error_shape(response, 422, "invalid_request")
    assert "'count'" in body["message"]


def test_missing_field_returns_code_and_message(client_with_test_routes):
    response = client_with_test_routes.post("/api/test-things", json={"count": 1})
    body = assert_error_shape(response, 422, "invalid_request")
    assert "'name'" in body["message"]


def test_broken_json_returns_code_and_message(client_with_test_routes):
    response = client_with_test_routes.post(
        "/api/test-things", content="{not json", headers={"content-type": "application/json"}
    )
    body = assert_error_shape(response, 422, "invalid_request")
    assert "not valid JSON" in body["message"]


def test_valid_request_still_works(client_with_test_routes):
    response = client_with_test_routes.post("/api/test-things", json={"name": "x", "count": 2})
    assert response.status_code == 200
    assert response.json() == {"name": "x", "count": 2}


def test_unknown_address_returns_code_and_message(client):
    assert_error_shape(client.get("/api/nothing-here"), 404, "not_found")


def test_wrong_method_returns_code_and_message(client):
    assert_error_shape(client.post("/api/health"), 405, "method_not_allowed")


def test_crash_returns_code_and_message_without_details(client_with_test_routes):
    response = client_with_test_routes.get("/api/test-crash")
    assert_error_shape(response, 500, "internal_error")
    assert "secret internal detail" not in response.text


# --- the rest of the skeleton ------------------------------------------------------


def test_docs_title_comes_from_product_name(client):
    assert client.get("/openapi.json").json()["info"]["title"] == (
        f"{get_settings().PRODUCT_NAME} API"
    )
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert f"{get_settings().PRODUCT_NAME} API" in docs.text


def test_product_name_setting_changes_the_title(engine, monkeypatch):
    monkeypatch.setenv("PRODUCT_NAME", "Other name")
    get_settings.cache_clear()
    try:
        app = create_app(engine)
        assert app.title == "Other name API"
    finally:
        get_settings.cache_clear()


def test_product_name_default():
    default = Settings.model_fields["PRODUCT_NAME"].default
    assert default and default == get_settings().PRODUCT_NAME


def test_one_session_per_request_closed_afterwards(app):
    seen: list[Session] = []

    @app.get("/api/test-session")
    def which_session(db: Session = Depends(get_db)) -> dict:  # noqa: B008
        seen.append(db)
        return {"open": db.is_active}

    client = TestClient(app)
    client.get("/api/test-session")
    client.get("/api/test-session")
    assert len(seen) == 2
    assert seen[0] is not seen[1]
    # Closed afterwards: the session no longer holds a connection.
    assert all(s.get_transaction() is None for s in seen)
