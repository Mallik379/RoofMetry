"""API-19, first part: side photos. And the logo script."""

import io
from datetime import date

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Company
from app.storage import LocalStorage
from app.uploads import MAX_SIDE_BYTES, UploadRefused, clean_logo
from scripts.set_logo import set_logo, test_logo
from tests import files
from tests.test_api2 import upload
from tests.test_api9 import sign_up
from tests.test_api18 import facts, pages, seen

made_logo = test_logo
del test_logo  # pytest would take it for a test


@pytest.fixture
def app(engine, tmp_path):
    yield create_app(engine, LocalStorage(tmp_path / "data"))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))
        conn.execute(text("DELETE FROM users"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})
        conn.execute(text("UPDATE companies SET name = 'My company', logo_key = NULL"))


@pytest.fixture
def ann(app):
    client = TestClient(app, raise_server_exceptions=False)
    assert sign_up(client).status_code == 201
    return client


@pytest.fixture
def root(ann):
    project = upload(ann, files.picture("PNG", (1600, 1400))).json()["id"]
    return f"/api/projects/{project}"


def drone_photo() -> bytes:
    """Lying on its side, with a place and a date in it."""
    image = Image.new("RGB", (800, 600), (255, 255, 255))
    image.paste((255, 0, 0), (0, 0, 100, 100))
    exif = Image.Exif()
    exif[0x0112] = 6  # turn a quarter to the right
    exif.get_ifd(0x8769)[0x9003] = "2026:05:03 10:20:30"
    exif.get_ifd(0x8825)[1] = "N"
    exif.get_ifd(0x8825)[2] = (29.0, 43.0, 12.0)
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif, quality=95)
    assert dict(Image.open(io.BytesIO(out.getvalue())).getexif().get_ifd(0x8825))
    return out.getvalue()


def test_the_location_is_gone_and_the_photo_stands_upright(ann, root):
    answer = ann.put(f"{root}/side-photos/north", files={"file": drone_photo()})
    assert answer.status_code == 200 and answer.json()["taken_on"] == "2026-05-03"
    got = ann.get(f"{root}/side-photos/north")
    assert got.headers["content-type"] == "image/jpeg"
    image = Image.open(io.BytesIO(got.content))
    assert not dict(image.getexif()) and b"Exif" not in got.content
    assert image.size == (600, 800)
    red, green, _ = image.getpixel((560, 40))
    assert red > 200 and green < 60


def test_a_second_photo_replaces_the_first_and_can_be_removed(ann, root, app):
    first = ann.put(f"{root}/side-photos/east", files={"file": files.picture("PNG")}).json()
    second = ann.put(
        f"{root}/side-photos/east",
        files={"file": files.picture("JPEG")},
        data={"taken_on": "2025-01-02"},
    ).json()
    assert first["tag"] != second["tag"]
    assert ann.get(f"{root}/side-photos").json() == [second]
    assert second["taken_on"] == "2025-01-02"
    folder = app.state.storage.root
    assert len(list(folder.glob("*/sides/*"))) == 1
    assert ann.delete(f"{root}/side-photos/east").status_code == 204
    assert ann.delete(f"{root}/side-photos/east").status_code == 204
    assert ann.get(f"{root}/side-photos/east").json()["code"] == "no_side_photo"
    assert not list(folder.glob("*/sides/*"))


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"", "unsupported_file"),
        (files.pdf(), "unsupported_file"),
        (files.picture("JPEG")[:900], "damaged_file"),
        (files.picture("JPEG", (90, 90)), "image_too_small"),
        (b"\xff\xd8\xff" + b"0" * MAX_SIDE_BYTES, "file_too_large"),
    ],
    ids=["empty", "pdf", "cut off", "small", "large"],
)
def test_what_is_refused_changes_nothing(ann, root, data, code):
    kept = ann.put(f"{root}/side-photos/west", files={"file": files.picture("JPEG")}).json()
    refused = ann.put(f"{root}/side-photos/west", files={"file": data})
    assert refused.json()["code"] == code
    assert ann.get(f"{root}/side-photos").json() == [kept]
    wrong = ann.put(f"{root}/side-photos/up", files={"file": files.picture("JPEG")})
    assert wrong.status_code == 422


def test_photos_and_logo_are_in_the_report(ann, root, engine, app):
    ann.put(f"{root}/outline", json={"revision": 0, "outline": seen()})
    assert ann.post(f"{root}/confirm", json={"revision": 1}).status_code == 201
    for side in ("north", "south", "east", "west"):
        ann.put(f"{root}/side-photos/{side}", files={"file": files.picture("JPEG")})
    plain = ann.post(f"{root}/reports", json={}).json()
    with Session(engine) as s:
        company = s.execute(select(Company)).scalars().one()
        set_logo(s, app.state.storage, company, made_logo())
    marked = ann.post(f"{root}/reports", json={}).json()
    page = pages(ann.get(f"/api/reports/{marked['id']}/download").content)
    assert len(page) == 8
    for side in ("NORTH", "SOUTH", "EAST", "WEST"):
        assert f"{side} SIDE" in page[6]
    assert marked["size_bytes"] > plain["size_bytes"] + 1000  # the logo is a picture now
    with Session(engine) as s:
        company = s.execute(select(Company)).scalars().one()
        set_logo(s, app.state.storage, company, made_logo())
        assert len(list(app.state.storage.root.glob("companies/*/*"))) == 1  # the old one went
        set_logo(s, app.state.storage, company, None)
        assert company.logo_key is None
    assert not list(app.state.storage.root.glob("companies/*/*"))


def test_a_logo_keeps_its_see_through_parts():
    logo = Image.open(io.BytesIO(clean_logo(made_logo())))
    assert logo.mode == "RGBA" and logo.getpixel((0, 0))[3] == 0
    with pytest.raises(UploadRefused):
        clean_logo(b"<svg onload=alert(1)>")


def test_the_day_is_printed_as_people_write_it():
    from app.reports.roof import SideView, roof_pdf

    view = SideView("south", files.picture("JPEG"), date(2026, 5, 3))
    assert "SOUTH SIDE, May 3, 2026" in pages(roof_pdf(facts(side_views=(view,))))[6]
