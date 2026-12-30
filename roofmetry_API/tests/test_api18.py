"""API-18: the roof report as a PDF."""

import io
from dataclasses import replace
from datetime import UTC, date, datetime

import pypdfium2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.engine import Outline, measure
from app.engine.edges import edge_keys
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID
from app.reports.roof import (
    ReportFacts,
    SideView,
    buildings,
    by_pitch,
    plain,
    roof_pdf,
    short_length,
    summary,
    waste_levels,
)
from app.storage import LocalStorage
from tests import files
from tests.roofs import GABLE, HIP, WING, outline
from tests.test_api2 import upload
from tests.test_api9 import sign_up

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)


def pages(data: bytes) -> list[str]:
    return [p.get_textpage().get_text_range() for p in pypdfium2.PdfDocument(io.BytesIO(data))]


def facts(roof=GABLE, **more) -> ReportFacts:
    drawn = outline(roof)
    drawn.update(more.pop("drawn", {}))
    shape = Outline.model_validate(drawn)
    return ReportFacts(
        **{
            "company": "Alder Roofing",
            "address": "18 Alder Lane, Gainesville, FL",
            "units": "ft",
            "version": 1,
            "made_at": NOW,
            "measurement_version": 1,
            "confirmed_at": NOW,
            "outline": shape,
            "result": measure(shape),
            "picture": files.picture("PNG", (1600, 1400)),
        }
        | more
    )


# --- the numbers ----------------------------------------------------------------------


def test_the_pages_come_in_the_order_of_the_sample():
    data = roof_pdf(facts(customer="Dana Reed\n352-555-0100"))
    got = pages(data)
    titles = ["ROOF REPORT", "REPORT SUMMARY", "3D DIAGRAM", "LENGTHS", "PITCHES", "AREAS"]
    assert len(got) == 7
    for page, title in zip(got, [*titles, "HOW MEASURED"], strict=True):
        assert title in page and "18 Alder Lane, Gainesville, FL" in page
        assert "Alder Roofing" in page and "±" not in page
    assert "Dana Reed" in got[0] and "352-555-0100" in got[0]


def test_the_numbers_are_those_of_the_measurement():
    f = facts()
    # 89.44 m² = 962.7 sq ft; two eaves of 10 m; four rakes of 4 m at 6/12.
    _, rows = summary(f)
    cells = {name: got[0] for name, _, got in rows}
    assert cells["Roof area (squares)"] == "9.63"
    assert cells["Eaves (ft)"] == "66" and cells["Rakes (ft)"] == "59"
    assert cells["Drip edge (ft)"] == "124" and cells["Ridges (ft)"] == "33"
    assert cells["Pitches"] == "6:12" and cells["Number of facets"] == "2"
    got = pages(roof_pdf(f))
    assert "963 sq ft" in got[0] and "9.63" in got[1]
    assert "10%" in got[2] and "1,059" in got[2]  # with 10% waste
    assert "32' 10\"" in got[3] and "481" in got[5]


def test_what_is_not_measured_is_not_called_zero():
    page = pages(roof_pdf(facts()))[1]
    assert "Not measured in this report" in page and "chimneys" in page


def test_estimated_lengths_carry_a_star_where_they_stand():
    f = facts(drawn={"edge_notes": {"c5|c6": {"type": None, "review": "estimated"}}})
    got = pages(roof_pdf(f))
    assert "66*" in got[1] and "32' 10\"*" in got[3] and "Eaves: 66 ft*" in got[3]
    assert "Estimated edges" in got[6]
    assert not any("*" in p for p in pages(roof_pdf(facts())))


def test_a_detached_roof_has_its_own_column():
    f = facts()
    data = f.outline.model_dump(mode="json")
    for key in list(data["corners"]):
        p = data["corners"][key]
        data["corners"]["g" + key] = {"x": p["x"] + 400, "y": p["y"]}
    for s in list(data["sections"]):
        low = ["g" + c for c in s["low_edge"]]
        data["sections"].append(
            s | {"id": "g" + s["id"], "corners": ["g" + c for c in s["corners"]], "low_edge": low}
        )
    shape = Outline.model_validate(data)
    f = replace(f, outline=shape, result=measure(shape))
    assert [len(b) for b in buildings(f.outline, f.result)] == [2, 2]
    titles, rows = summary(f)
    assert titles == ["TOTAL", "MAIN ROOF", "DETACHED ROOF 1"]
    assert rows[0][2] == ["19.25", "9.63", "9.63"]
    assert "DETACHED ROOF 1" in pages(roof_pdf(f))[1]


def test_pitches_are_grouped_and_areas_stay():
    f = facts()
    sections = [
        s.model_copy(update={"pitch12": p})
        for s, p in zip(f.result.sections, (8.91, 9.05), strict=True)
    ]
    result = f.result.model_copy(update={"sections": sections})
    [(pitch, area)] = by_pitch(result)
    assert pitch == 9 and area == pytest.approx(f.result.totals.area_m2, abs=0.01)


def test_waste_lengths_and_letters():
    assert waste_levels(10) == [0, 5, 10, 12, 15, 17, 20]
    assert waste_levels(13) == [0, 5, 10, 12, 13, 15, 17, 20]
    assert short_length(3.048, "ft") == "10'" and short_length(3.0, "ft") == "9' 10\""
    assert short_length(3.6575, "ft") == "12'"  # never 11' 12"
    assert short_length(3.0, "m") == "3.00"
    assert plain("Łódź – Peña’s") == "?ódz - Peña's"


@pytest.mark.parametrize("roof", [HIP, WING])
@pytest.mark.parametrize("units", ["ft", "m"])
def test_other_roofs_long_words_and_side_photos(roof, units):
    view = SideView("north", files.picture("JPEG"), date(2026, 5, 3))
    f = facts(roof, units=units, side_views=(view,), company="W" * 120, address="A" * 300)
    f = replace(f, customer="B" * 200, contact="C" * 200, colour="#ffffff")
    got = pages(roof_pdf(f))
    assert len(got) == 8 and "NORTH SIDE, May 3, 2026" in got[6]


# --- the routes -----------------------------------------------------------------------


@pytest.fixture
def app(engine, tmp_path):
    yield create_app(engine, LocalStorage(tmp_path / "data"))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))
        conn.execute(text("DELETE FROM users"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})
        conn.execute(text("UPDATE companies SET name = 'My company'"))


@pytest.fixture
def ann(app):
    client = TestClient(app, raise_server_exceptions=False)
    assert sign_up(client).status_code == 201
    return client


def seen(**more) -> dict:
    """The gable with every edge confirmed by the person: the test picture shows none."""
    drawn = outline(GABLE, **more)
    keys = edge_keys(Outline.model_validate(drawn))
    return drawn | {"edge_notes": {k: {"type": None, "review": "confirmed"} for k in keys}}


def drawn_project(client) -> str:
    project = upload(client, files.picture("PNG", (1600, 1400))).json()["id"]
    body = {"revision": 0, "outline": seen()}
    assert client.put(f"/api/projects/{project}/outline", json=body).status_code == 200
    return project


def test_no_report_without_a_confirmed_roof(ann):
    root = f"/api/projects/{drawn_project(ann)}"
    refused = ann.post(f"{root}/reports", json={})
    assert (refused.status_code, refused.json()["code"]) == (409, "not_confirmed")
    assert ann.get(f"{root}/reports").json() == {"customer": "", "reports": []}


def test_versions_download_and_a_changed_roof(ann, app):
    project = drawn_project(ann)
    root = f"/api/projects/{project}"
    assert ann.post(f"{root}/confirm", json={"revision": 1}).status_code == 201
    first = ann.post(f"{root}/reports", json={"customer": "Dana Reed"})
    assert first.status_code == 201 and first.json()["version"] == 1
    link = f"/api/reports/{first.json()['id']}/download"
    file = ann.get(link)
    assert file.headers["content-type"] == "application/pdf"
    assert "Roof Report 1.pdf" in file.headers["content-disposition"]
    assert len(file.content) == first.json()["size_bytes"]
    assert "Dana Reed" in pages(file.content)[0]

    changed = seen(pitch12=8)
    ann.put(f"{root}/outline", json={"revision": 1, "outline": changed})
    refused = ann.post(f"{root}/reports", json={})
    assert (refused.status_code, refused.json()["code"]) == (409, "changed_since_confirmed")
    ann.post(f"{root}/confirm", json={"revision": 2})
    second = ann.post(f"{root}/reports", json={}).json()
    assert (second["version"], second["measurement_version"]) == (2, 2)
    listed = ann.get(f"{root}/reports").json()
    assert listed["customer"] == "Dana Reed"  # kept when it is left out
    assert [r["version"] for r in listed["reports"]] == [2, 1]
    assert ann.get(link).content == file.content  # the old one stays as it was

    bob = TestClient(app, raise_server_exceptions=False)
    sign_up(bob, "bob@example.com", "Birch Roofs")
    assert bob.get(link).status_code == 404
    folder = app.state.storage.root / project
    assert len(list(folder.glob("reports/*.pdf"))) == 2
    assert ann.delete(root).status_code == 204
    assert not folder.exists() and ann.get(link).status_code == 404
