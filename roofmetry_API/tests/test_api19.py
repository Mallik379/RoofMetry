"""API-19, first part: side photos. And the logo script."""

import io
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Company
from app.sources.lidar import HeightSource
from app.storage import LocalStorage
from app.uploads import MAX_SIDE_BYTES, UploadRefused, clean_logo
from scripts.set_logo import set_logo, test_logo
from tests import files
from tests.made_heights import gable
from tests.test_api2 import upload
from tests.test_api9 import sign_up
from tests.test_api13 import (
    BOTH_FEET_WKT,
    FT,
    areas,
    is_the_gable,
    ky,
    ky_index,
    ky_tile,
    new_project,
    search,
    usgs,
    usgs_files,
)
from tests.test_api14 import get, prepare, put
from tests.test_api18 import drawn_project, facts, pages, seen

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
    assert len(page) == 10  # the 3D views and the materials came with API-18
    for side in ("NORTH", "SOUTH", "EAST", "WEST"):
        assert f"{side} SIDE" in page[7]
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
    assert "SOUTH SIDE, May 3, 2026" in pages(roof_pdf(facts(side_views=(view,))))[7]


# --- values checked on site -------------------------------------------------------------------


def test_a_value_from_the_site(ann):
    root = f"/api/projects/{drawn_project(ann)}"
    url = f"{root}/checked-values"
    body = {"key": "edge:c3|c4", "value": 34, "unit": "ft", "note": "Tape, two people"}
    assert ann.get(url).json() == []
    early = ann.post(url, json=body)
    assert (early.status_code, early.json()["code"]) == (409, "not_confirmed")
    ann.post(f"{root}/confirm", json={"revision": 1})
    before = ann.get(root).json()

    saved = ann.post(url, json=body)
    assert saved.status_code == 201
    check = saved.json()["check"]
    assert (check["calculated"], check["value"]) == (10.0, pytest.approx(10.3632))
    [issue] = [i for i in saved.json()["result"]["issues"] if i["code"] == "site_check_differs"]
    assert issue["level"] == "warning" and issue["edge_key"] == "c3|c4"
    assert "34.0 ft" in issue["message"] and "32.8 ft" in issue["message"]

    # The drawing, its number and its state are as before.
    after = ann.get(root).json()
    for same in ("outline", "revision", "status"):
        assert after[same] == before[same]
    assert after["result"]["totals"] == before["result"]["totals"]
    assert "site_check_differs" in str(after["result"]["issues"])
    # Saving the same drawing again keeps the warning.
    outline = {"revision": after["revision"], "outline": after["outline"]}
    again = ann.put(f"{root}/outline", json=outline).json()
    assert "site_check_differs" in str(again["result"]["issues"])

    # The newest value counts, and one within 2% is no warning.
    good = ann.post(url, json=body | {"value": 10.15, "unit": "m"}).json()
    assert "site_check_differs" not in str(good["result"]["issues"])
    assert [c["value"] for c in ann.get(url).json()] == [10.15]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"key": "edge:c1|c9"}, "unknown_key"),
        ({"key": "nonsense"}, "unknown_key"),
        ({"key": "pitch:sA"}, "wrong_unit"),
        ({"note": "    ok    "}, "invalid_request"),
        ({"value": -1}, "invalid_request"),
        ({"unit": "yard"}, "invalid_request"),
    ],
)
def test_wrong_values_are_refused(ann, change, code):
    root = f"/api/projects/{drawn_project(ann)}"
    ann.post(f"{root}/confirm", json={"revision": 1})
    body = {"key": "edge:c3|c4", "value": 10, "unit": "m", "note": "with a tape"} | change
    answer = ann.post(f"{root}/checked-values", json=body)
    assert (answer.status_code, answer.json()["code"]) == (422, code)


def test_a_later_report_shows_both_numbers(ann):
    root = f"/api/projects/{drawn_project(ann)}"
    ann.post(f"{root}/confirm", json={"revision": 1})
    for body in (
        {"key": "edge:c3|c4", "value": 34, "unit": "ft", "note": "Tape, two people"},
        {"key": "total_area", "value": 9.8, "unit": "squares", "note": "Old invoice"},
        {"key": "count:skylights", "value": 2, "unit": "count", "note": "Seen from the ladder"},
    ):
        assert ann.post(f"{root}/checked-values", json=body).status_code == 201
    report = ann.post(f"{root}/reports", json={}).json()["id"]
    got = pages(ann.get(f"/api/reports/{report}/download").content)
    [page] = [p for p in got if p.startswith("CHECKED ON SITE") or "CHECKED ON SITE" in p]
    for words in ("32.8 ft", "34.0 ft", "963 sq ft", "980 sq ft", "Skylights"):
        assert words in page
    # The notes are for the team. Customers get this report (API-25).
    for note in ("Tape", "Old invoice", "ladder"):
        assert note not in "".join(got)


# --- a second survey ----------------------------------------------------------------------------


def two_flights(older=gable, unit=1.0) -> HeightSource:
    names = areas("KY_Old_2019", "KY_New_2024")
    return usgs(
        {"resources.geojson": names}
        | usgs_files(name="KY_New_2024")
        | usgs_files(unit, name="KY_Old_2019", roof=older, seed=2)
    )


def steeper(e, n):
    return gable(e, n, pitch=8.0)


def raised(e, n):
    return gable(e, n) + 0.5


@pytest.mark.parametrize("unit", [1.0, 0.3048])
def test_two_surveys_that_agree(unit):
    found = search(two_flights(unit=unit))
    assert is_the_gable(found) and found.survey.provider.endswith("KY_New_2024")
    assert found.second["provider"].endswith("KY_Old_2019")
    for face in found.as_json()["faces"]:
        assert face["second"]["pitch12"] == pytest.approx(6, abs=0.15)
        assert abs(face["second"]["higher_m"]) < 0.05


def test_two_surveys_that_do_not_agree():
    # At the middle of a face, 2 m from the eave, 8/12 lies 2 m * 2/12 higher than 6/12.
    for older, pitch, higher in ((steeper, 8, 0.33), (raised, 6, 0.5)):
        found = search(two_flights(older))
        assert is_the_gable(found)  # the newest survey stays the one that is used
        for face in found.as_json()["faces"]:
            assert face["second"]["pitch12"] == pytest.approx(pitch, abs=0.15)
            assert face["second"]["higher_m"] == pytest.approx(higher, abs=0.06)


def test_a_second_survey_that_shows_nothing_or_is_down_changes_nothing():
    gone = search(two_flights(lambda e, n: np.zeros(len(e))))
    assert is_the_gable(gone) and gone.second is None and "second" not in gone.as_json()
    files = {"/query": ky_index(p3=2025), "p3.copc.laz": ky_tile(FT, BOTH_FEET_WKT)}
    down = search(ky(files), usgs({"resources.geojson": areas("KY_Old_2019")}))
    assert is_the_gable(down) and down.second is None and down.down == []


def test_a_second_survey_without_a_unit_beside_one_that_names_it():
    files = {"/query": ky_index(p3=2025), "p3.copc.laz": ky_tile(FT, BOTH_FEET_WKT)}
    other = {"resources.geojson": areas("KY_Old_2019")} | usgs_files(FT, name="KY_Old_2019")
    found = search(ky(files), usgs(other))
    assert found.survey.provider == "kyfromabove-lidar-p3" and found.second
    assert found.seen_twice[0]["pitch12"] == pytest.approx(6, abs=0.15)


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "data")


@pytest.fixture
def client(engine, storage, sign_in):
    yield sign_in(TestClient(create_app(engine, storage), raise_server_exceptions=False))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def test_surveys_disagree_is_a_warning_on_the_section(client, engine, storage):
    project_id = new_project(engine)
    prepare(engine, storage, heights=two_flights(steeper))
    body = get(client, project_id)
    found = [i for i in body["result"]["issues"] if i["code"] == "surveys_disagree"]
    assert {i["section_id"] for i in found} == {s["id"] for s in body["outline"]["sections"]}
    assert all(
        i["level"] == "warning" and "8.0/12 instead of 6.0/12" in i["message"] for i in found
    )
    # A person who types the pitch of the other survey only hears about the height.
    for section in body["outline"]["sections"]:
        section |= {"pitch12": 8, "pitch_source": "person"}
    saved = put(client, project_id, 1, body["outline"]).json()["result"]
    assert all(
        "/12" not in i["message"] for i in saved["issues"] if i["code"] == "surveys_disagree"
    )
