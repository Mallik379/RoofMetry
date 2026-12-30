"""API-17: branding and safe uploads."""

import io
import json
import socketserver
import struct
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.main import create_app
from app.materials import MaterialSettings
from app.models import DEFAULT_COMPANY_ID, Membership, Website
from app.scanner import clamav, no_scan, scanner_from
from app.settings import get_settings
from app.storage import LocalStorage
from app.uploads import UploadRefused
from tests import files
from tests.test_api2 import stored_files, upload

# The harmless file every scanner reports as a virus. In two pieces, so that the antivirus
# of the computer does not remove this test.
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-" + b"ANTIVIRUS-TEST-FILE!$H+H*"


class Clamd(socketserver.BaseRequestHandler):
    """Speaks the INSTREAM language of clamd, and knows one virus."""

    def handle(self):
        file = self.request.makefile("rb")
        assert file.read(10) == b"zINSTREAM\0"
        data = b""
        while size := struct.unpack(">I", file.read(4))[0]:
            data += file.read(size)
        self.server.seen.append(len(data))
        if self.server.say is not None:
            self.request.sendall(self.server.say)
        elif EICAR in data:
            self.request.sendall(b"stream: Eicar-Test-Signature FOUND\0")
        else:
            self.request.sendall(b"stream: OK\0")


@pytest.fixture
def clamd():
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Clamd) as server:
        server.daemon_threads = True
        server.seen, server.say = [], None
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture
def make(engine, tmp_path, sign_in):
    def client(scan=None, role="owner"):
        app = create_app(engine, LocalStorage(tmp_path / "data"), scan=scan)
        browser = sign_in(TestClient(app, raise_server_exceptions=False))
        if role != "owner":
            with Session(engine) as s:
                s.query(Membership).update({"role": role})
                s.commit()
        return browser

    yield client
    with engine.begin() as conn:
        for table in ("projects", "audit_log", "requests", "websites", "emails"):
            conn.execute(text(f"DELETE FROM {table}"))
        conn.execute(
            text(
                "UPDATE companies SET name = 'My company', brand_colour = '#1b1d1a', contact = '',"
                " logo_key = NULL, materials = '{}' WHERE id = :id"
            ),
            {"id": DEFAULT_COMPANY_ID},
        )


def code(answer):
    return answer.status_code, answer.json()["code"]


def put_logo(client, data):
    return client.put("/api/company/logo", files={"file": ("logo.png", data)})


# --- name, colour, contact, materials -------------------------------------------------------


def test_a_new_company_has_the_usual_values(make):
    body = make().get("/api/company").json()
    assert body == {
        "id": str(DEFAULT_COMPANY_ID),
        "name": "My company",
        "brand_colour": "#1b1d1a",
        "contact": "",
        "logo_tag": None,
        "materials": {
            "bundles_per_square": 3,
            "underlayment_sqft_per_roll": 1000,
            "cap_ft_per_bundle": 31,
            "starter_ft_per_bundle": 105,
            "ice_water_ft_per_roll": 66.7,
            "drip_edge_ft_per_piece": 10,
        },
    }


def test_changing_the_company(make, engine):
    client = make()
    body = {
        "name": "  Alder\n Roofing ",
        "brand_colour": "#1F4E79",
        "contact": "555-0100 · hello@alder.example",
        "materials": {"cap_ft_per_bundle": 25, "bundles_per_square": 3},
    }
    answer = client.put("/api/company", json=body)
    assert answer.status_code == 200
    seen = client.get("/api/company").json()
    assert (seen["name"], seen["brand_colour"]) == ("Alder Roofing", "#1f4e79")
    assert seen["contact"] == body["contact"]
    assert seen["materials"]["cap_ft_per_bundle"] == 25
    assert seen["materials"]["starter_ft_per_bundle"] == 105
    with engine.connect() as conn:  # only what is not the usual value
        stored = conn.execute(text("SELECT materials FROM companies WHERE name LIKE 'Alder%'"))
        assert stored.scalar_one() == {"cap_ft_per_bundle": 25}
    assert client.get("/api/auth/me").json()["company"]["name"] == "Alder Roofing"
    del body["materials"]  # keeps them
    client.put("/api/company", json=body)
    assert client.get("/api/company").json()["materials"]["cap_ft_per_bundle"] == 25
    client.put("/api/company", json=body | {"materials": {}})
    assert client.get("/api/company").json()["materials"] == MaterialSettings().model_dump()


@pytest.mark.parametrize(
    "change",
    [
        {"name": " "},
        {"name": "x" * 121},
        {"brand_colour": "red"},
        {"brand_colour": "#12345"},
        {"contact": "x" * 201},
        {"materials": {"cap_ft_per_bundle": 0}},
        {"materials": {"cap_ft_per_bundle": -1}},
        {"materials": {"cap": 1}},
    ],
)
def test_what_is_refused(make, change):
    body = {"name": "Alder", "brand_colour": "#1f4e79", "contact": ""} | change
    client = make()
    assert client.put("/api/company", json=body).status_code == 422
    assert client.get("/api/company").json()["name"] == "My company"


# --- the logo ---------------------------------------------------------------------------------


def test_nothing_but_the_pixels_of_a_logo_survives(make, tmp_path):
    notes = PngInfo()
    notes.add_text("Comment", "a secret note")
    picture = Image.new("RGBA", (300, 100), (200, 30, 30, 128))
    out = io.BytesIO()
    picture.save(out, "PNG", pnginfo=notes)
    client = make()
    first = put_logo(client, out.getvalue() + b"<script>a second secret</script>")
    assert first.status_code == 200
    answer = client.get("/api/company/logo")
    assert answer.headers["content-type"] == "image/png"
    assert b"secret" not in answer.content
    seen = Image.open(io.BytesIO(answer.content))
    assert (seen.size, seen.getpixel((5, 5)), seen.info) == ((300, 100), (200, 30, 30, 128), {})

    second = put_logo(client, files.picture("JPEG"))
    assert second.json()["logo_tag"] != first.json()["logo_tag"]
    assert len(stored_files(LocalStorage(tmp_path / "data"))) == 1  # the old file is gone
    assert client.delete("/api/company/logo").status_code == 204
    assert client.delete("/api/company/logo").status_code == 204
    assert code(client.get("/api/company/logo")) == (404, "no_logo")
    assert stored_files(LocalStorage(tmp_path / "data")) == []


@pytest.mark.parametrize(
    ("data", "answer"),
    [
        (b"<svg onload='x'/>", (415, "unsupported_file")),
        (files.picture("PNG")[:300], (422, "damaged_file")),
        (b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024), (413, "file_too_large")),
    ],
)
def test_a_bad_logo_changes_nothing(make, data, answer):
    client = make()
    tag = put_logo(client, files.picture("PNG")).json()["logo_tag"]
    assert code(put_logo(client, data)) == answer
    assert client.get("/api/company").json()["logo_tag"] == tag


def test_staff_see_the_brand_but_do_not_change_it(make):
    client = make(role="staff")
    assert client.get("/api/company").status_code == 200
    assert code(put_logo(client, files.picture("PNG"))) == (403, "not_allowed")


# --- Done when: the test virus is refused ---------------------------------------------------------


A_REQUEST = json.dumps(
    {
        "products": ["roof"],
        "contact_name": "Kim",
        "contact_email": "kim@example.com",
        "consent": True,
    }
)


def page_for(app) -> str:
    """The public key of a request page."""
    with app.state.session_factory() as s:
        key = uuid.uuid4().hex
        s.add(
            Website(company_id=DEFAULT_COMPANY_ID, kind="page", slug=f"p-{key}", public_key=key, products=["roof", "drawing"],
                    verify_token="x")
        )  # fmt: skip
        s.commit()
    return key


def as_customer(client, data: bytes):
    """The same browser, for a moment as a customer of the company."""
    page_for(client.app)
    sessions = client.app.state.session_factory

    def role(name):
        with sessions() as s:
            s.query(Membership).update({"role": name})
            s.commit()

    role("customer")
    try:
        files = {"file": ("a.png", data)}
        return client.post("/api/my/requests", data={"data": A_REQUEST}, files=files)
    finally:
        role("owner")


def uploads(client, data: bytes):
    """Every way to send a file to the app."""
    project = getattr(client, "project", None)
    calls = {
        "POST /api/projects": lambda: upload(client, data),
        "PUT /api/company/logo": lambda: put_logo(client, data),
        "POST /api/my/requests": lambda: as_customer(client, data),
        "POST /api/public/{public_key}/requests": lambda: client.post(
            f"/api/public/{page_for(client.app)}/requests",
            data={"data": A_REQUEST},
            files={"file": ("a.png", data)},
        ),
        "PUT /api/projects/{project_id}/side-photos/{side}": lambda: client.put(
            f"/api/projects/{project}/side-photos/north", files={"file": ("a.jpg", data)}
        ),
    }
    with_files = {
        f"{method.upper()} {path}"
        for path, methods in client.app.openapi()["paths"].items()
        for method, route in methods.items()
        if "multipart/form-data" in route.get("requestBody", {}).get("content", {})
    }
    assert with_files == set(calls), "a new upload needs a line here, and the scanner"
    return {name: call() for name, call in calls.items()}


def test_the_test_virus_is_refused_everywhere(make, clamd, tmp_path):
    client = make(clamav("127.0.0.1", clamd.server_address[1]))
    good = files.picture("PNG")
    client.project = upload(client, good).json()["id"]
    before = stored_files(LocalStorage(tmp_path / "data"))
    assert before
    # The virus alone, and behind a good picture.
    for data in (EICAR, good + EICAR):
        for name, answer in uploads(client, data).items():
            assert code(answer) == (422, "virus_found"), name
            assert "virus" in answer.json()["message"]
    assert stored_files(LocalStorage(tmp_path / "data")) == before
    for name, answer in uploads(client, good).items():
        assert answer.status_code < 300, name


def test_a_scanner_that_does_not_answer_refuses_everything(make, clamd):
    port = clamd.server_address[1]
    client = make(clamav("127.0.0.1", port))
    for say in (b"", b"INSTREAM size limit exceeded. ERROR\0", b"stream: OK maybe\0"):
        clamd.say = say
        assert code(upload(client, files.picture("PNG"))) == (503, "scanner_down")
    clamd.shutdown()
    clamd.server_close()
    assert code(upload(client, files.picture("PNG"))) == (503, "scanner_down")
    assert client.get("/api/projects").json() == []


def test_a_large_file_reaches_the_scanner_whole(clamd):
    clamav("127.0.0.1", clamd.server_address[1])(b"x" * 1_000_003)
    assert clamd.seen == [1_000_003]
    with pytest.raises(UploadRefused, match="virus"):
        clamav("127.0.0.1", clamd.server_address[1])(b"x" * 200_000 + EICAR)


def test_without_the_setting_nothing_is_scanned():
    settings = get_settings()
    assert scanner_from(settings) is no_scan
    assert scanner_from(settings.model_copy(update={"CLAMAV_HOST": "localhost"})) is not no_scan
