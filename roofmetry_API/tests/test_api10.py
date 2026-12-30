"""API-10: address search and buildings. Saved answers and made-up files, no internet."""

import json
import logging
import socket
import ssl
import urllib.error

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient
from pyarrow import fs
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import overture_index
from app.address import AddressFinder, has_house_number, quick_grid
from app.main import create_app
from app.models import Location, Outline
from app.preparation import claim_next_location
from app.sources import PHOTO_SOURCES, ROUGH_PHOTOS, http
from app.sources.arcgis import ImageServerSource, Layer, whole_years
from app.sources.base import SourceDown
from app.sources.census import CensusGeocoder
from app.sources.overture import Index, Overture
from app.sources.streets import street_key
from app.storage import LocalStorage
from tests import files
from tests.geophotos import CENTRE, GEOD
from tests.test_api2 import count, upload

LON, LAT = CENTRE
RELEASE = "2026-12-16.0"
SECRET = "Sample"  # the street name: must appear in no log line


# --- made-up answers in the real shapes -------------------------------------------------


def census_match(number="12", city="LEXINGTON", zip_="40507", lon=LON + 0.0006, lat=LAT):
    """One match, shaped like a real answer of the Census service."""
    parts = {
        "zip": zip_, "streetName": "SAMPLE", "preType": "", "city": city, "preDirection": "E",
        "suffixDirection": "", "fromAddress": "2", "state": "KY", "suffixType": "ST",
        "toAddress": "98", "suffixQualifier": "", "preQualifier": "",
    }  # fmt: skip
    return {
        "tigerLine": {"side": "L", "tigerLineId": "1"},
        "coordinates": {"x": lon, "y": lat},
        "addressComponents": parts,
        "matchedAddress": f"{number} E SAMPLE ST, {city}, KY, {zip_}",
    }


class Service:
    """Stands in for the internet: answers with saved bytes, or is down."""

    def __init__(self, answer=b"", down=False):
        self.answer, self.down, self.calls = answer, down, []

    def __call__(self, source, url, params, timeout):
        self.calls.append(params)
        if self.down:
            raise SourceDown(source)
        return self.answer, "any"


class PhotoService(Service):
    """A map server: a plain picture of the size that was asked for."""

    def __init__(self, down=False, see_through=False):
        super().__init__(down=down)
        self.see_through = see_through

    def __call__(self, source, url, params, timeout):
        super().__call__(source, url, params, timeout)
        width, height = (int(v) for v in params["size"].split(","))
        pixels = np.full((height, width, 4), 0 if self.see_through else 140, np.uint8)
        pixels[..., 3] = 0 if self.see_through else 255
        return cv2.imencode(".png", pixels)[1].tobytes(), "image/png"


def census(*matches, down=False) -> Service:
    answer = {"result": {"input": {}, "addressMatches": list(matches)}}
    return Service(json.dumps(answer).encode(), down)


def photo_source(service: Service) -> ImageServerSource:
    return ImageServerSource(
        name="fake", area="Kentucky", attribution="Fake state imagery",
        bounds=(-89.6, 36.45, -81.9, 39.2), root="https://example.invalid",
        layers=(Layer("one", "EPSG:3857", 0.0762, "Fake", whole_years(2024)),), get=service,
    )  # fmt: skip


def moved(east: float, north: float) -> tuple[float, float]:
    azimuth = float(np.degrees(np.arctan2(east, north)))
    lon, lat, _ = GEOD.fwd(LON, LAT, azimuth, float(np.hypot(east, north)))
    return lon, lat


def rectangle(east, north, width, depth) -> shapely.Polygon:
    half = ((-1, 1), (1, 1), (1, -1), (-1, -1))
    return shapely.Polygon([moved(east + a * width / 2, north + b * depth / 2) for a, b in half])


BUILDINGS = {
    "home": rectangle(0.5, 0.5, 20, 12),
    "next-door": rectangle(30, 0, 14, 10),
    "edge-55m": rectangle(0, 60, 10, 10),  # nearest side is 55 m away
    "far-65m": rectangle(0, 70, 10, 10),  # nearest side is 65 m away
}
HOUSES = [
    ("12", "East Sample Street", None, moved(0, 0)),
    ("14", "East Sample Street", None, moved(30, 0)),
    ("12", "West Sample Street", None, moved(-50, 0)),
    ("12", "East Sample Avenue", None, moved(-60, 0)),
]


def _write(path, rows: list[dict], boxes) -> None:
    for row, (west, south, east, north) in zip(rows, boxes, strict=True):
        row["bbox"] = {"xmin": west, "xmax": east, "ymin": south, "ymax": north}
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path, row_group_size=4)


def make_release(root, name=RELEASE, houses=HOUSES, buildings=BUILDINGS):
    """A small release with real Parquet files, laid out like Overture's."""
    away = (10.0, 50.0, 10.1, 50.1)  # a second block somewhere else entirely
    rows = [{"number": n, "street": s, "unit": u} for n, s, u, _ in houses]
    boxes = [(*p, *p) for *_, p in houses]
    while len(rows) % 4:
        rows.append({"number": "1", "street": "Other", "unit": "x"})
        boxes.append(boxes[0])
    rows += [{"number": "12", "street": "E Sample St", "unit": "x"}]
    _write(root / name / "theme=addresses/type=address/part-0.parquet", rows, [*boxes, away])
    rows = [{"id": k, "geometry": shapely.to_wkb(g)} for k, g in buildings.items()]
    boxes = [g.bounds for g in buildings.values()]
    rows += [{"id": "abroad", "geometry": shapely.to_wkb(shapely.box(*away))}]
    _write(root / name / "theme=buildings/type=building/part-0.parquet", rows, [*boxes, away])


@pytest.fixture
def release_root(tmp_path):
    root = tmp_path / "release"
    make_release(root)
    return root


@pytest.fixture
def overture(tmp_path, release_root) -> Overture:
    path = tmp_path / "index.npz"
    overture_index.build(fs.LocalFileSystem(), release_root.as_posix()).save(path)
    return Overture(path, fs.LocalFileSystem())


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """Only this computer (PostgreSQL) may be reached during these tests."""
    real = socket.getaddrinfo

    def only_here(host, *args, **kwargs):
        assert host in ("localhost", "127.0.0.1", "::1"), "a test called the internet"
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", only_here)


@pytest.fixture
def client_for(engine, tmp_path, overture, sign_in):
    def make(geocoder=None, photo=None, maps=None, rough=None) -> TestClient:
        finder = AddressFinder(
            CensusGeocoder(geocoder or census(census_match())),
            maps or overture,
            [photo_source(photo or PhotoService())],
            rough=photo_source(rough) if rough else None,
        )
        app = create_app(engine, LocalStorage(tmp_path / "data"), finder)
        return sign_in(TestClient(app, raise_server_exceptions=False))

    yield make
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def broken_maps(tmp_path) -> Overture:
    return Overture(tmp_path / "missing.npz", fs.LocalFileSystem())


def search(client, q="12 E Sample St, Lexington, KY"):
    return client.get("/api/address/search", params={"q": q})


def near(client, lon=LON, lat=LAT):
    return client.get("/api/address/buildings", params={"lon": lon, "lat": lat})


def error(response) -> tuple[int, str]:
    assert set(response.json()) == {"code", "message"}
    return response.status_code, response.json()["code"]


# --- address search ---------------------------------------------------------------------


def test_exact_match_is_at_the_house_not_along_the_street(client_for):
    response = search(client_for())
    assert response.status_code == 200
    [match] = response.json()["matches"]
    assert match["label"] == "12 E Sample St, Lexington, KY 40507"
    assert match["match"] == "exact"
    # Overture's position of number 12, not the Census one 50 m further along.
    assert GEOD.inv(match["lon"], match["lat"], LON, LAT)[2] < 0.1
    assert response.json()["note"] is None


def test_house_overture_does_not_know_is_approximate(client_for):
    [match] = search(client_for(census(census_match("77")))).json()["matches"]
    assert match["match"] == "approximate" and match["lon"] == LON + 0.0006


def test_several_matches_are_all_returned(client_for):
    elsewhere = census_match(city="PARIS", zip_="40361", lon=LON + 0.3)
    matches = search(client_for(census(census_match(), elsewhere))).json()["matches"]
    assert [(m["label"], m["match"]) for m in matches] == [
        ("12 E Sample St, Lexington, KY 40507", "exact"),
        ("12 E Sample St, Paris, KY 40361", "approximate"),
    ]


def test_very_many_matches_are_all_returned_with_a_note(client_for):
    many = [census_match(city=f"TOWN{i}", lon=LON + i) for i in range(30)]
    body = search(client_for(census(*many))).json()
    assert len(body["matches"]) == 30 and "ZIP" in body["note"]


def test_flats_of_one_house_are_one_place_and_separate_houses_are_not(tmp_path):
    root = tmp_path / "flats"
    houses = [
        ("12", "E Sample St", "A", moved(0, 0)),
        ("12", "E Sample St", "B", moved(3, 0)),
        ("12", "E Sample St", "C", moved(80, 0)),
    ]
    make_release(root, houses=houses)
    overture_index.build(fs.LocalFileSystem(), root.as_posix()).save(tmp_path / "f.npz")
    maps = Overture(tmp_path / "f.npz", fs.LocalFileSystem())
    places, _ = AddressFinder(CensusGeocoder(census(census_match())), maps, []).search("12 x")
    assert [p.label[-8:] for p in places] == ["(unit A)", "(unit C)"]


def test_no_match(client_for):
    assert error(search(client_for(census()))) == (404, "address_not_found")


@pytest.mark.parametrize("q", ["Sample St, Lexington", "5th Avenue, New York", "Lexington KY"])
def test_no_house_number_is_said_before_asking_anyone(client_for, q):
    service = census(census_match())
    assert error(search(client_for(service), q)) == (422, "no_house_number")
    assert service.calls == []


@pytest.mark.parametrize("q", ["12 Main St", "12A Main St", "12-14 Main St", "N6W23001 Bluemound"])
def test_house_numbers(q):
    assert has_house_number(q)


def test_geocoder_down_is_not_reported_as_not_found(client_for):
    assert error(search(client_for(census(down=True)))) == (503, "source_down")


def test_geocoder_answering_nonsense_is_down(client_for):
    assert error(search(client_for(Service(b"<html>busy</html>")))) == (503, "source_down")


def test_overture_down_still_answers_and_says_so(client_for, tmp_path):
    body = search(client_for(maps=broken_maps(tmp_path))).json()
    assert [m["match"] for m in body["matches"]] == ["approximate"]
    assert "cannot be looked up right now" in body["note"]


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("East Short Street", "E SHORT ST"),
        ("South SOUTH Avenue", "S SOUTH AVE"),
        ("St. Mary's Rd", "SAINT MARYS ROAD"),
    ],
)
def test_street_names_written_differently(one, other):
    assert street_key(one) == street_key(other)


def test_different_streets_stay_different():
    names = ["E Short St", "W Short St", "Short St", "E Short Ave"]
    assert len({street_key(n) for n in names}) == 4


# --- buildings --------------------------------------------------------------------------


def test_buildings_within_60_m_nearest_first(client_for):
    body = near(client_for()).json()
    assert [b["id"] for b in body["buildings"]] == ["home", "next-door", "edge-55m"]
    assert [b["contains_point"] for b in body["buildings"]] == [True, False, False]
    assert [b["distance_m"] for b in body["buildings"]] == pytest.approx([0, 23, 55], abs=0.3)
    assert body["attribution"] == "© OpenStreetMap contributors, Overture Maps Foundation"


def test_corners_are_pixels_of_the_photo(client_for):
    body = near(client_for()).json()
    m = 160 / 1200
    left, right = 600 + (0.5 - 10) / m, 600 + (0.5 + 10) / m
    top, bottom = 600 - (0.5 + 6) / m, 600 - (0.5 - 6) / m
    got = [(c["x"], c["y"]) for c in body["buildings"][0]["corners"]]
    expected = [(left, top), (right, top), (right, bottom), (left, bottom)]
    assert np.allclose(got, expected, atol=0.1)
    assert body["photo"]["width_px"] == body["photo"]["height_px"] == 1200


def test_photo_url_gives_the_photo_without_asking_twice(client_for):
    service = PhotoService()
    client = client_for(photo=service)
    photo = near(client).json()["photo"]
    assert photo["attribution"] == "Fake state imagery"
    response = client.get(photo["url"])
    assert response.headers["content-type"] == "image/jpeg"
    pixels = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
    assert pixels.shape == (1200, 1200, 3)
    assert abs(int(pixels[600, 600, 0]) - 140) < 5 and pixels[2, 2, 0] > 100  # filled
    assert len(service.calls) == 1


def test_photo_lands_on_the_right_pixels():
    """A bright spot 40 m east and 20 m north of the centre, in the service's own
    projection, appears at that place on the quick photo."""
    grid = quick_grid(LON, LAT)

    class Spot(Service):
        def __call__(self, source, url, params, timeout):
            from pyproj import Transformer

            left, low, right, high = (float(v) for v in params["bbox"].split(","))
            x, y = Transformer.from_crs(4326, 3857, always_xy=True).transform(*moved(40, 20))
            width, height = (int(v) for v in params["size"].split(","))
            pixels = np.full((height, width, 3), 60, np.uint8)
            at = (x - left) / (right - left) * width, (high - y) / (high - low) * height
            cv2.circle(pixels, (int(at[0]), int(at[1])), 6, (255, 255, 255), -1)
            return cv2.imencode(".png", pixels)[1].tobytes(), "image/png"

    photo = AddressFinder(None, None, [photo_source(Spot())]).photo(LON, LAT)
    gray = cv2.imdecode(np.frombuffer(photo.jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
    ys, xs = np.nonzero(gray > 128)
    x, y = grid.metres_to_pixel(40, 20)
    assert abs(xs.mean() - x) < 1.5 and abs(ys.mean() - y) < 1.5


@pytest.mark.parametrize("why", ["empty picture", "outside every source"])
def test_place_without_a_photo(client_for, why):
    client = client_for(photo=PhotoService(see_through=True))
    lon, lat = (LON, LAT) if why == "empty picture" else (10.05, 50.05)
    body = near(client, lon, lat).json()
    assert body["photo"] is None and body["buildings"]  # said before a project exists
    response = client.get("/api/address/photo", params={"lon": lon, "lat": lat})
    assert error(response) == (404, "no_photo_here")


@pytest.mark.parametrize("answer", [Service(down=True), Service(b"<html>error</html>")])
def test_photo_source_down_is_never_no_photo(client_for, answer):
    client = client_for(photo=answer)
    assert error(near(client)) == (503, "source_down")
    response = client.get("/api/address/photo", params={"lon": LON, "lat": LAT})
    assert error(response) == (503, "source_down")


def test_a_source_that_recovers_is_asked_again(client_for):
    service = PhotoService(down=True)
    client = client_for(photo=service)
    assert near(client).status_code == 503
    service.down = False
    assert near(client).json()["photo"] is not None


def test_a_rough_photo_helps_while_the_source_is_down(client_for):
    state, national = PhotoService(down=True), PhotoService()
    client = client_for(photo=state, rough=national)
    photo = near(client).json()["photo"]
    assert (photo["rough"], photo["rough_because"]) == (True, "server_down")
    assert client.get(photo["url"]).status_code == 200
    # A building without an outline can be clicked on it.
    assert create(client, building_id=None, x=600, y=600).status_code == 202
    state.down = False  # the good photo is back at once
    assert near(client).json()["photo"]["rough"] is False


def test_a_good_photo_comes_first_and_the_rough_one_last(client_for):
    national = PhotoService()
    photo = near(client_for(rough=national)).json()["photo"]
    assert (photo["rough"], photo["rough_because"]) == (False, None)
    assert national.calls == []  # not even asked
    client = client_for(photo=PhotoService(see_through=True), rough=national)
    photo = near(client).json()["photo"]
    assert (photo["rough"], photo["rough_because"]) == (True, "no_better")
    assert client.get(photo["url"]).status_code == 200


def test_the_last_choice_down_is_never_no_photo(client_for):
    nothing, down = PhotoService(see_through=True), PhotoService(down=True)
    assert error(near(client_for(photo=nothing, rough=down))) == (503, "source_down")
    empty = client_for(photo=nothing, rough=PhotoService(see_through=True))
    assert near(empty).json()["photo"] is None


@pytest.mark.parametrize("rough", [None, PhotoService(down=True), PhotoService(see_through=True)])
def test_the_message_names_the_photo_server_that_is_down(client_for, rough):
    response = near(client_for(photo=PhotoService(down=True), rough=rough))
    assert error(response) == (503, "source_down")
    assert "The aerial photo server for " in response.json()["message"]


def test_the_rough_source_is_never_used_for_measuring():
    assert ROUGH_PHOTOS not in PHOTO_SOURCES
    assert ROUGH_PHOTOS.covers(-82.42, 29.72)


def test_overture_down_is_never_no_buildings(client_for, tmp_path):
    assert error(near(client_for(maps=broken_maps(tmp_path)))) == (503, "source_down")


def test_a_release_that_was_removed_is_down(client_for, overture, release_root):
    for file in release_root.rglob("*.parquet"):
        file.unlink()
    assert error(near(client_for())) == (503, "source_down")


def test_place_without_buildings(client_for):
    response = near(client_for(), LON + 0.5, LAT)
    assert response.status_code == 200 and response.json()["buildings"] == []


@pytest.mark.parametrize("lon", ["nan", "181", "x"])
def test_bad_positions_are_refused(client_for, lon):
    assert error(near(client_for(), lon)) == (422, "invalid_request")


# --- create a project -------------------------------------------------------------------


def create(client, **changes):
    body = {
        "name": "Lot 7", "display_units": "ft", "label": "12 E Sample St, Lexington, KY 40507",
        "match": "exact", "lon": LON, "lat": LAT, "building_id": "home",
    }  # fmt: skip
    return client.post("/api/projects/from-address", json=body | changes)


def test_create_from_a_building(client_for, engine):
    client = client_for()
    response = create(client)
    assert response.status_code == 202
    body = response.json()
    assert body["address"] == "12 E Sample St, Lexington, KY 40507"
    assert body["image"] is None and body["images"] == [] and body["revision"] == 0
    assert body["location"] == {
        "can_look_again": False,
        "label": "12 E Sample St, Lexington, KY 40507",
        "match": "exact",
        "lon": LON,
        "lat": LAT,
        "prep": {"status": "queued", "step": "", "error": None},
        "heights": None,
    }
    assert client.get(f"/api/projects/{body['id']}").json() == body
    [listed] = client.get("/api/projects").json()
    assert listed["prep_status"] == "queued"  # so the list can say "Preparing"
    with Session(engine) as s:
        row = s.execute(select(Location)).scalar_one()
        assert row.building_id == "home" and row.geocoder == "overture"
        assert row.building_source == f"overture {RELEASE}"
        stored = shapely.from_geojson(json.dumps(row.building))
        assert stored.equals_exact(BUILDINGS["home"], 1e-9)
        assert s.get(Outline, row.project_id).revision == 0
        assert claim_next_location(s) == row.project_id  # the worker finds it
        s.rollback()


def test_create_from_a_click_without_an_outline(client_for, engine):
    m = 160 / 1200
    response = create(
        client_for(), building_id=None, x=600 + 40 / m, y=600 - 20 / m, match="approximate"
    )
    assert response.status_code == 202
    with Session(engine) as s:
        row = s.execute(select(Location)).scalar_one()
        assert row.building is None and row.building_id is None
        assert row.geocoder == "us-census"
        assert GEOD.inv(row.lon, row.lat, *moved(40, 20))[2] < 0.05


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"building_id": "far-65m"}, (404, "building_not_found")),
        ({"building_id": None}, (422, "invalid_request")),
        ({"building_id": None, "x": 5000, "y": 1}, (422, "invalid_request")),
        ({"match": "sure"}, (422, "invalid_request")),
        ({"label": " \x00 "}, (422, "invalid_request")),
    ],
)
def test_refused_and_nothing_stored(client_for, engine, changes, expected):
    assert error(create(client_for(), **changes)) == expected
    assert count(engine, "projects") == 0


def test_click_without_a_photo_is_refused(client_for, engine):
    client = client_for(photo=PhotoService(see_through=True))
    assert error(create(client, building_id=None, x=5, y=5)) == (404, "no_photo_here")
    assert count(engine, "projects") == 0


def test_source_down_while_creating(client_for, engine, tmp_path):
    client = client_for(maps=broken_maps(tmp_path))
    assert error(create(client)) == (503, "source_down")
    assert count(engine, "projects") == 0


def test_upload_project_has_no_location_and_one_image(client_for):
    client = client_for()
    body = upload(client, files.picture("PNG")).json()
    assert body["location"] is None
    assert client.get("/api/projects").json()[0]["prep_status"] is None
    [image] = body["images"]
    assert image["selected"] is True and image["provider"] is None and image["rating"] == {}


# --- the index --------------------------------------------------------------------------


def test_index_uses_the_newest_release_and_a_running_server_notices(tmp_path, release_root):
    path = tmp_path / "index.npz"
    local, root = fs.LocalFileSystem(), release_root.as_posix()
    overture_index.build(local, root).save(path)
    maps = Overture(path, local)
    assert maps.release == RELEASE
    make_release(release_root, "2027-01-20.0")
    overture_index.build(local, root).save(path)
    assert maps.release == "2027-01-20.0"


def test_failed_index_build_keeps_the_old_one(tmp_path, monkeypatch):
    path = overture_index.index_path(tmp_path)
    empty = {k: np.zeros((0, 2), np.int32) for k in ("addresses", "buildings")}
    Index("old", [], empty, {k: np.zeros((0, 4)) for k in empty}).save(path)

    def fail(storage):
        raise OSError("no connection")

    monkeypatch.setattr(overture_index, "build", fail)
    monkeypatch.setattr(overture_index, "public_storage", lambda: None)
    monkeypatch.setattr(
        overture_index, "get_settings", lambda: type("S", (), {"STORAGE_DIR": tmp_path})
    )
    with pytest.raises(SystemExit, match="old one"):
        overture_index.main()
    assert Index.load(path).release == "old"


# --- privacy ----------------------------------------------------------------------------


def test_the_address_is_in_no_log_line(client_for, caplog, tmp_path, monkeypatch):
    caplog.set_level(logging.DEBUG)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)
    client = client_for()
    for c in (client, client_for(census(down=True)), client_for(maps=broken_maps(tmp_path))):
        search(c)
        near(c)
        create(c)
        create(c, match="sure")

    # The database refuses the row and quotes it, address included.
    def refuse(session):
        raise IntegrityError("INSERT", {"label": SECRET}, Exception(f"Failing row: {SECRET}"))

    monkeypatch.setattr(Session, "commit", refuse)
    assert create(client).status_code == 500

    # What the web server itself writes for a request.
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET",
        "/api/address/search?q=12%20E%20Sample%20St", "1.1", 200,
    )  # fmt: skip
    # The test client (httpx) logs its own requests; the server does not use it.
    lines = [r.getMessage() + (r.exc_text or "") for r in caplog.records
             if not r.name.startswith(("httpx", "httpcore"))]  # fmt: skip
    assert any("/api/address/search?..." in line for line in lines)
    assert not [line for line in lines if SECRET.lower() in line.lower()]


def test_failed_web_request_does_not_quote_the_address(monkeypatch):
    def fail(request, timeout, context):
        raise urllib.error.URLError(f"cannot open {request.full_url}")

    monkeypatch.setattr(http, "urlopen", fail)
    with pytest.raises(SourceDown) as caught:
        http.get("us-census", "https://example.invalid", {"address": SECRET}, 1)
    assert SECRET not in str(caught.value) and caught.value.__suppress_context__


def test_connections_are_checked_and_never_write_their_keys(monkeypatch, tmp_path):
    """An antivirus sets SSLKEYLOGFILE for every program, which crashed Python here."""
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "keys.txt"))
    http.secure.cache_clear()
    context = http.secure()
    assert context.keylog_filename is None
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
