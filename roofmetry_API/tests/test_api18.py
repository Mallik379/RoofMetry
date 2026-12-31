"""API-18: the roof report as a PDF."""

import csv
import io
import json
from dataclasses import replace
from datetime import UTC, date, datetime

import ezdxf
import pypdfium2
import pytest
from fastapi.testclient import TestClient
from pyproj import Geod
from sqlalchemy import text

from app.engine import Outline, measure
from app.engine.edges import edge_keys
from app.exports import Exported, as_csv, as_dxf, as_geojson, as_json
from app.fonts import plain
from app.grid import grid_for
from app.main import create_app
from app.materials import MaterialSettings, materials
from app.models import DEFAULT_COMPANY_ID
from app.reports.roof import (
    OlderPhoto,
    ReportFacts,
    SideView,
    buildings,
    by_pitch,
    roof_pdf,
    short_length,
    summary,
    waste_levels,
)
from app.shape3d import corner_heights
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
    titles = ["ROOF REPORT", "REPORT SUMMARY", "3D DIAGRAM", "LENGTHS DIAGRAM"]
    titles += ["PITCHES DIAGRAM", "AREA DIAGRAM"]
    titles += ["3D VIEWS", "MATERIALS", "HOW MEASURED"]
    assert len(got) == 9
    for page, title in zip(got, titles, strict=True):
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
    assert "Estimated edges" in got[8]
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


def test_names_keep_their_letters():
    names = "Łódź – Peña’s, Dvořák, Ağaoğlu, Παπαδόπουλος, Київ"
    assert plain(names) == names
    assert plain("Z\u0301\tA\u200b") == "Ź A"  # an accent of its own, a tab, a hidden sign
    assert plain("屋根 Roof") == "?? Roof"  # not in the font: seen, not silently gone
    f = facts(company="Dvořák Střechy", address="ul. Żółta 5, Łódź", customer="Παπαδόπουλος")
    got = pages(roof_pdf(f))
    assert "Παπαδόπουλος" in got[0] and all("ul. Żółta 5, Łódź" in p for p in got)
    assert all("Dvořák Střechy" in p for p in got)


def test_the_drone_page_has_all_four_sides():
    views = [SideView(s, files.picture("JPEG")) for s in ("west", "north", "east", "south")]
    got = pages(roof_pdf(facts(side_views=tuple(views))))
    [page] = [p for p in got if "DRONE IMAGES" in p]
    assert all(f"{s} SIDE" in page for s in ("NORTH", "SOUTH", "EAST", "WEST"))
    assert "Drone images" in got[0]
    assert not any("DRONE IMAGES" in p for p in pages(roof_pdf(facts())))


def test_numbers_stand_in_the_middle_of_a_long_section():
    page = pypdfium2.PdfDocument(io.BytesIO(roof_pdf(facts())))[5]
    paths = [o.get_bounds() for o in page.get_objects() if o.type == 2]
    words = page.get_textpage()
    place = words.search("481").get_next()
    left, _, right, _ = words.get_charbox(place[0])
    # The roof is the only thing drawn between the head and the foot of the page.
    lines = [b for b in paths if 70 < b[1] and b[3] < 520 and b[2] - b[0] > 200]
    middle = (min(b[0] for b in lines) + max(b[2] for b in lines)) / 2
    assert abs((left + right) / 2 - middle) < 15


@pytest.mark.parametrize("roof", [HIP, WING])
@pytest.mark.parametrize("units", ["ft", "m"])
def test_other_roofs_long_words_and_side_photos(roof, units):
    view = SideView("north", files.picture("JPEG"), date(2026, 5, 3))
    f = facts(roof, units=units, side_views=(view,), company="W" * 120, address="A" * 300)
    f = replace(f, customer="B" * 200, contact="C" * 200, colour="#ffffff")
    got = pages(roof_pdf(f))
    assert len(got) == 10 and "NORTH SIDE, May 3, 2026" in got[7]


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


def seen(roof=GABLE, **more) -> dict:
    """The gable with every edge confirmed by the person: the test picture shows none."""
    drawn = outline(roof, **more)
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
    assert ann.get(f"{root}/reports").json() == {
        "customer": "",
        "reports": [],
        "products": [],
        "new_site_values": False,
    }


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


# --- Done when: the materials of the test roof -------------------------------------------


def amounts(roof=GABLE, waste=10, settings=None, **drawn) -> dict[str, int]:
    result = measure(Outline.model_validate(outline(roof, **drawn)))
    rows = materials(result, [waste], settings or MaterialSettings())
    return {r.key: r.amounts[0] for r in rows}


def test_the_materials_of_the_test_roof():
    assert amounts() == {
        "shingles": 32,
        "underlayment": 2,
        "cap": 2,
        "starter": 2,
        "ice_water": 1,
        "drip_edge": 13,
    }


def test_waste_changes_areas_and_not_lengths():
    none, much = amounts(waste=0), amounts(waste=50)
    assert (none["shingles"], much["shingles"]) == (29, 44)
    for key in ("cap", "starter", "ice_water", "drip_edge"):
        assert none[key] == much[key]


def test_a_low_roof_gets_a_second_quantity():
    low = amounts(pitch12=3)
    assert (low["underlayment"], low["underlayment_double"]) == (1, 2)
    assert "underlayment_double" not in amounts(pitch12=4)


def test_every_company_has_its_own_settings():
    own = MaterialSettings(bundles_per_square=4, drip_edge_ft_per_piece=12)
    got = amounts(settings=own)
    assert (got["shingles"], got["drip_edge"], got["cap"]) == (43, 11, 2)
    page = pages(roof_pdf(facts(materials=own)))[7]
    assert "4 bundles per square" in page and "estimates" in page


# --- heights and views -----------------------------------------------------------------------


@pytest.mark.parametrize("roof", [GABLE, HIP, WING])
@pytest.mark.parametrize("turn", [0, 33])
def test_corner_heights_of_known_roofs(roof, turn):
    shape = Outline.model_validate(outline(roof, turn_deg=turn))
    heights = corner_heights(shape, measure(shape))
    highest = {}
    for (_, corner), z in heights.items():
        highest.setdefault(corner, []).append(z)
    assert all(max(z) - min(z) < 1e-6 for z in highest.values())  # the faces meet
    # 4 m from the eave at 6/12 is 2 m up.
    top = {c: z[0] for c, z in highest.items()}
    ridge, low = {
        id(GABLE): (["c3", "c4"], ["c1", "c2", "c5", "c6"]),
        id(HIP): (["r1", "r2"], ["a", "b", "c", "d"]),
        id(WING): (["r_e", "r_w"], ["n1", "s_e", "w_sw"]),
    }[id(roof)]
    assert [top[c] for c in ridge] == pytest.approx([2.0] * len(ridge), abs=1e-6)
    assert [top[c] for c in low] == pytest.approx([0.0] * len(low), abs=1e-6)


def test_no_views_when_the_faces_do_not_fit():
    f = facts()
    sections = list(f.outline.sections)
    sections[0] = sections[0].model_copy(update={"low_edge": ["c3", "c4"]})  # runs to the ridge
    odd = f.outline.model_copy(update={"sections": sections})
    for shape in (odd, f.outline.model_copy(update={"corners": f.outline.corners})):
        got = pages(roof_pdf(replace(f, outline=shape, result=measure(shape))))
        assert any("3D VIEWS" in p for p in got) == (
            corner_heights(shape, measure(shape)) is not None
        )
    unknown = [s.model_copy(update={"pitch12": None}) for s in sections]
    shape = f.outline.model_copy(update={"sections": unknown})
    assert corner_heights(shape, measure(shape)) is None


def test_the_views_name_the_sides_only_as_far_as_they_are_known():
    page = pages(roof_pdf(facts()))[6]
    assert "TOP OF THE PICTURE" in page and "NORTH" not in page
    photo = {"provider": "x", "attribution": "Sample county", "captured_from": "2024-03-01"}
    got = pages(roof_pdf(facts(source={"photo": photo})))
    assert all(f"FROM THE {side}" in got[6] for side in ("NORTH", "EAST", "SOUTH", "WEST"))


def test_an_older_photo_has_its_own_page():
    days = {"captured_from": "2012-03-01", "captured_to": "2012-03-04"}
    older = OlderPhoto(files.picture("PNG", (1600, 1400)), days, "Old county photo")
    photo = {"attribution": "New county photo", "captured_from": "2024-03-01"}
    page = pages(roof_pdf(facts(source={"photo": photo}, older=older)))[8]
    for words in ("OLDER PHOTO", "March 1, 2012", "March 1, 2024", "Old county", "New county"):
        assert words in page


# --- files for other programs --------------------------------------------------------------------


def exported(roof=GABLE, units="ft", **drawn) -> Exported:
    shape = Outline.model_validate(outline(roof) | drawn)
    result = measure(shape)
    return Exported("Lot 7", "18 Alder Lane", units, 3, NOW, shape, result, {})


def test_json_holds_everything_in_metres():
    body = json.loads(as_json(exported()))
    assert body["measurement_version"] == 3
    assert body["result"]["totals"]["area_m2"] == 89.44
    assert Outline.model_validate(body["outline"]) == exported().outline


def test_csv_in_feet_and_in_metres():
    rows = list(csv.reader(io.StringIO(as_csv(exported()).decode("utf-8-sig"))))
    assert ["Total", "", "861.11", "962.72"] in rows
    assert ["ridge", "1", "32.81", "0.0"] in rows
    metres = as_csv(exported(units="m")).decode("utf-8-sig")
    assert "Total,,80.0,89.44" in metres


def test_a_label_is_never_a_formula():
    data = outline(GABLE)
    data["sections"][0]["label"] = '=HYPERLINK("http://bad.example")'
    e = exported(sections=data["sections"])
    assert "\n=" not in as_csv(e).decode() and "\"'=HYPERLINK" in as_csv(e).decode()


@pytest.mark.parametrize(("units", "foot", "code"), [("ft", 0.3048, 2), ("m", 1, 6)])
def test_dxf_opens_and_has_the_right_size(units, foot, code):
    data = as_dxf(exported(HIP, units))
    drawing = ezdxf.read(io.StringIO(data.decode()))
    assert not drawing.audit().has_errors
    assert drawing.header["$INSUNITS"] == code
    lines = drawing.modelspace().query("LINE")
    [ridge] = [x for x in lines if x.dxf.layer == "RIDGE"]
    assert (ridge.dxf.start - ridge.dxf.end).magnitude * foot == pytest.approx(4.0, abs=1e-6)
    assert ridge.dxf.start.z * foot == pytest.approx(2.0, abs=1e-6)
    hips = [x for x in lines if x.dxf.layer == "HIP"]
    assert len(hips) == 4  # 4 m, 4 m and 2 m up
    assert (hips[0].dxf.start - hips[0].dxf.end).magnitude * foot == pytest.approx(6.0, abs=1e-6)


def test_geojson_lies_at_the_right_place():
    lon, lat = -84.5, 38.0
    grid = grid_for(lon, lat, None)
    data = json.loads(as_geojson(exported(), grid))
    sections = [f for f in data["features"] if f["properties"]["kind"] == "section"]
    assert len(sections) == 2 and len(data["features"]) == 2 + 7
    globe = Geod(ellps="WGS84")
    for f in sections:
        [ring] = f["geometry"]["coordinates"]
        assert ring[0] == ring[-1]
        area, _ = globe.polygon_area_perimeter(*zip(*ring, strict=True))
        # Positive: against the clock. The size follows the grid's own pixel size.
        assert area == pytest.approx(200 * 80 * grid.m_per_px**2, rel=0.001)
    x, y = sections[0]["geometry"]["coordinates"][0][0]
    assert abs(x - lon) < 0.001 and abs(y - lat) < 0.001


def test_export_only_what_is_confirmed(ann):
    root = f"/api/projects/{drawn_project(ann)}"
    refused = ann.get(f"{root}/export/json")
    assert (refused.status_code, refused.json()["code"]) == (409, "not_confirmed")
    ann.post(f"{root}/confirm", json={"revision": 1})
    ann.put(f"{root}/outline", json={"revision": 1, "outline": seen(pitch12=12)})
    # The drawing goes on; the export stays the confirmed roof.
    assert ann.get(f"{root}/export/json").json()["result"]["totals"]["area_m2"] == 89.44
    ann.post(f"{root}/confirm", json={"revision": 2})
    assert ann.get(f"{root}/export/json").json()["measurement_version"] == 2
    old = ann.get(f"{root}/export/csv", params={"version": 1})
    assert "962.72" in old.text and 'Roof 1.csv"' in old.headers["content-disposition"]
    assert ann.get(f"{root}/export/dxf").status_code == 200
    assert ann.get(f"{root}/export/json", params={"version": 9}).status_code == 404
    refused = ann.get(f"{root}/export/geojson")
    assert (refused.status_code, refused.json()["code"]) == (409, "no_place")
    assert ann.get(f"{root}/export/exe").status_code == 422


def test_each_version_says_why_it_was_made_and_highlights_its_waste(ann):
    root = f"/api/projects/{drawn_project(ann)}"
    ann.post(f"{root}/confirm", json={"revision": 1})
    made = [ann.post(f"{root}/reports", json={"waste_pct": 13}).json()]
    made.append(ann.post(f"{root}/reports", json={}).json())
    check = {"key": "edge:c1|c2", "value": 11, "unit": "m", "note": "Tape, twice"}
    assert ann.get(f"{root}/reports").json()["new_site_values"] is False
    assert ann.post(f"{root}/checked-values", json=check).status_code == 201
    assert ann.get(f"{root}/reports").json()["new_site_values"] is True
    made.append(ann.post(f"{root}/reports", json={}).json())
    ann.put(f"{root}/outline", json={"revision": 1, "outline": seen(pitch12=8)})
    ann.post(f"{root}/confirm", json={"revision": 2})
    assert ann.put(f"{root}/takeoffs/gutter", json={}).status_code == 200
    made.append(ann.post(f"{root}/reports", json={}).json())
    made.append(ann.post(f"{root}/reports", json={"product": "gutter"}).json())
    assert [m["reason"] for m in made] == ["first", "again", "site", "roof", "first"]
    listed = ann.get(f"{root}/reports").json()
    assert listed["reports"] == made[::-1] and listed["new_site_values"] is False
    assert listed["products"] == ["roof", "gutter"]

    first = pages(ann.get(f"/api/reports/{made[0]['id']}/download").content)
    second = pages(ann.get(f"/api/reports/{made[1]['id']}/download").content)
    assert any("13%" in p for p in first) and not any("13%" in p for p in second)
    for wrong in (-1, 101):
        assert ann.post(f"{root}/reports", json={"waste_pct": wrong}).status_code == 422
