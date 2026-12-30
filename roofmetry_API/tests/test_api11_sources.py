"""API-11: the real photo sources, with made-up answers. No internet."""

import json
import socket
import uuid
from dataclasses import replace
from datetime import date

import cv2
import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from pyproj import Geod, Transformer
from rasterio.transform import from_origin
from sqlalchemy import text, update
from sqlalchemy.orm import Session, sessionmaker

from app.grid import Grid, draw_on_grid, grid_for
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, Location
from app.photos import collect
from app.projects import create_project
from app.sources import PHOTO_SOURCES, SourceDown
from app.sources.arcgis import ImageServerSource, Layer, whole_years
from app.sources.newjersey import NewJersey
from app.sources.states import FLORIDA, KENTUCKY, MISSOURI, PALM_BEACH, ROUGH_PHOTOS, VERMONT
from app.storage import LocalStorage
from app.worker import Worker
from tests import files
from tests.geophotos import dot_centre, geojson
from tests.test_api2 import upload

GEOD = Geod(ellps="WGS84")
PLACES = {
    "kyfromabove-ortho": (-84.4956, 38.0448),
    "missouri-msdis-ortho": (-93.2923, 37.2090),
    "vermont-vcgi-ortho": (-73.2121, 44.4759),
    "palm-beach-county-ortho": (-80.0534, 26.7153),
    "florida-fdot-ortho": (-81.3792, 28.5384),
}
SERVERS = [KENTUCKY, MISSOURI, VERMONT, PALM_BEACH, FLORIDA]


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    real = socket.getaddrinfo

    def only_here(host, *args, **kwargs):
        assert host in ("localhost", "127.0.0.1", "::1"), "a test called the internet"
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", only_here)


def corners(lon, lat, width=20.0, depth=12.0):
    """A building with true ground sizes, found with geodesic distances."""
    out = []
    for dx, dy in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
        east, north = dx * width / 2, dy * depth / 2
        azimuth = float(np.degrees(np.arctan2(east, north)))
        out.append(GEOD.fwd(lon, lat, azimuth, float(np.hypot(east, north)))[:2])
    return out


def dots(width, height, left, top, step, crs, places, sigma=1.5) -> np.ndarray:
    """A dark picture with a bright dot exactly at each place."""
    to_crs = Transformer.from_crs(4326, crs, always_xy=True)
    if not len(places):
        return np.full((height, width, 3), 90, np.uint8)
    cols, rows = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    value = np.zeros((height, width))
    for place in places:
        x, y = to_crs.transform(*place)
        c, r = (x - left) / step, (top - y) / step
        value += np.exp(-((cols - c) ** 2 + (rows - r) ** 2) / (2 * sigma**2))
    gray = np.clip(20 + 230 * value, 0, 255).astype(np.uint8)
    return np.dstack([gray] * 3)


class MapServer:
    """Answers like an ArcGIS ImageServer, in the projection that is asked for."""

    def __init__(self, places=(), catalogue=(), empty=(), down=(), roof=()):
        self.places, self.catalogue = places, catalogue
        self.empty, self.down = empty, down
        self.roof = roof  # corners of a bright roof to draw, so a photo is worth picking
        self.queries, self.exports = [], []

    def __call__(self, source, url, params, timeout):
        if any(part in url for part in self.down):
            raise SourceDown(source)
        if url.endswith("/query"):
            self.queries.append(params)
            rows = [
                {"attributes": {"OBJECTID": i, "Name": n, "Category": c}}
                for i, n, c in self.catalogue
            ]
            return json.dumps({"features": rows}).encode(), "application/json"
        self.exports.append((url, params))
        left, bottom, right, top = (float(v) for v in params["bbox"].split(","))
        width, height = (int(v) for v in params["size"].split(","))
        step = (right - left) / width
        assert (top - bottom) / height == pytest.approx(step, rel=1e-6)  # square pixels
        if any(part in url for part in self.empty):
            picture = np.zeros((height, width, 4), np.uint8)
        else:
            crs = f"EPSG:{params['imageSR']}"
            picture = dots(width, height, left, top, step, crs, self.places)
            if self.roof:
                to_map = Transformer.from_crs(4326, crs, always_xy=True)
                x, y = to_map.transform(*np.transpose(self.roof))
                ring = np.column_stack([(x - left) / step, (top - y) / step])
                bright = (200,) * picture.shape[2] if picture.ndim == 3 else 200
                cv2.fillPoly(picture, [np.round(ring).astype(np.int32)], bright)
        return cv2.imencode(".png", picture)[1].tobytes(), "image/png"


def with_server(source: ImageServerSource, server: MapServer) -> ImageServerSource:
    copy = ImageServerSource(**source.__dict__)
    copy.get = server
    return copy


def dots_land_on_the_corners(photo, grid, places) -> None:
    drawn = draw_on_grid(photo, grid)
    for place in places:
        x, y = (float(v) for v in grid.to_pixel(*place))
        got_x, got_y = dot_centre(drawn, x, y)
        assert abs(got_x - x) < 0.5 and abs(got_y - y) < 0.5


# --- every state ------------------------------------------------------------------------


def test_the_list_is_complete_and_says_what_it_must():
    assert [s.area.split(",")[0] for s in PHOTO_SOURCES] == [
        "Kentucky", "New Jersey", "Missouri", "Vermont", "Palm Beach County", "Florida",
    ]  # fmt: skip
    for source in PHOTO_SOURCES:
        assert source.name and source.licence and source.attribution
        assert source.offers == ("photos",) and 0 < source.pixel_m <= 0.31
        assert not source.covers(-100.0, 45.0)  # South Dakota: nobody
    assert len({s.name for s in PHOTO_SOURCES}) == 6


@pytest.mark.parametrize("source", SERVERS, ids=lambda s: s.name)
def test_every_layer_puts_a_building_on_the_right_pixels(source):
    lon, lat = PLACES[source.name]
    assert source.covers(lon, lat)
    places = corners(lon, lat)
    grid = grid_for(lon, lat, geojson(places))
    server = MapServer(places, [(1, "N091E301_2024_Season1_3IN_cog", 1)])
    source = with_server(source, server)
    listed = source.list_photos(lon, lat, grid)
    assert len(listed) == len(source.layers)
    for found in listed:
        photo = source.fetch(found, grid)
        dots_land_on_the_corners(photo, grid, places)
        # Asked for as fine as the original, not finer (that adds nothing real).
        assert photo.ground_m_per_px(grid) == pytest.approx(found.pixel_m, rel=0.02)


# --- the map server reader --------------------------------------------------------------


def lexington():
    lon, lat = PLACES["kyfromabove-ortho"]
    return lon, lat, grid_for(lon, lat, geojson(corners(lon, lat)))


def one_layer(server, **layer) -> ImageServerSource:
    facts = {"path": "L", "crs": "EPSG:32145", "pixel_m": 0.3, "label": "Test"} | layer
    return ImageServerSource(name="t", root="https://x.invalid", layers=(Layer(**facts),),
                             get=server)  # fmt: skip


def test_dates_come_from_the_catalogue():
    lon, lat, grid = lexington()
    server = MapServer(catalogue=[
        (3, "N091E301_2024_Season1_3IN_cog", 1),
        (90, "Ov_i0A_L01_R000011F3_C0000071D.tif", 2),
    ])  # fmt: skip
    [found] = one_layer(server).list_photos(lon, lat, grid)
    assert (found.captured_from, found.captured_to) == (date(2024, 1, 1), date(2024, 12, 31))
    assert found.label == "Test 2024"
    place = json.loads(server.queries[0]["geometry"])
    assert (place["x"], place["y"]) == (lon, lat)


def test_several_years_in_one_layer_are_separate_photos():
    """As in Vermont: one service, three flights over the same place."""
    lon, lat, grid = lexington()
    server = MapServer(catalogue=[
        (1, "STATEWIDE_2021-2022_30cm_LeafOFF_4Band", 1),
        (2, "2023_15cm_LeafOFF_4Band", 1),
        (3, "STATEWIDE_2024_30cm_LeafOFF_4Band", 1),
    ])  # fmt: skip
    source = one_layer(server)
    listed = source.list_photos(lon, lat, grid)
    assert [(f.label, f.pixel_m) for f in listed] == [
        ("Test 2021-2022", 0.30), ("Test 2023", 0.15), ("Test 2024", 0.30),
    ]  # fmt: skip
    source.fetch(listed[1], grid)
    rule = json.loads(server.exports[0][1]["mosaicRule"])
    assert rule == {"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": [2]}


def test_a_single_year_joins_neighbouring_tiles():
    lon, lat, grid = lexington()
    server = MapServer(catalogue=[(3, "N091E301_2024", 1)])
    source = one_layer(server)
    source.fetch(source.list_photos(lon, lat, grid)[0], grid)
    assert "mosaicRule" not in server.exports[0][1]


def test_nothing_in_the_catalogue_is_no_photo():
    lon, lat, grid = lexington()
    assert one_layer(MapServer()).list_photos(lon, lat, grid) == []


def test_a_black_picture_is_no_photo():
    """Vermont's 2016-2019 layer is black, not see-through, where 2018 replaced it."""
    lon, lat, grid = lexington()

    def black(source, url, params, timeout):
        width, height = (int(v) for v in params["size"].split(","))
        return cv2.imencode(".jpg", np.zeros((height, width, 3), np.uint8))[1].tobytes(), ""

    source = one_layer(black, taken=whole_years(2016, 2019))
    assert source.fetch(source.list_photos(lon, lat, grid)[0], grid) is None


def test_an_empty_picture_is_no_photo_and_the_next_one_is_used():
    lon, lat, grid = lexington()
    server = MapServer(empty=["B2024"])
    source = ImageServerSource(
        name="t", root="https://x.invalid", get=server,
        layers=tuple(Layer(f"B{y}", "EPSG:3857", 0.15, "T", whole_years(y)) for y in (2023, 2024)),
    )  # fmt: skip
    out = collect(lon, lat, grid, [source], waits=(0, 0))
    assert [p.found.label for p in out.photos] == ["T 2023"] and out.down == []


@pytest.mark.parametrize(
    "answer", [b"", b"<html>busy</html>", b'{"error":{"code":500}}', b'{"features":[{}]}']
)
def test_a_nonsense_answer_is_down_not_empty(answer):
    lon, lat, grid = lexington()
    source = one_layer(lambda *_: (answer, "text/html"))
    with pytest.raises(SourceDown):
        source.list_photos(lon, lat, grid)
    source = one_layer(lambda *_: (answer, "text/html"), taken=whole_years(2024))
    with pytest.raises(SourceDown):
        source.fetch(source.list_photos(lon, lat, grid)[0], grid)


def test_a_broken_server_is_given_up_after_two_photos():
    """Florida has many years; a dead server must not hold up the others for minutes."""
    lon, lat = PLACES["florida-fdot-ortho"]
    asked = []

    def dead(source, url, params, timeout):
        asked.append(url)
        raise SourceDown(source)

    source = with_server(FLORIDA, dead)
    out = collect(lon, lat, grid_for(lon, lat, None), [source], waits=(0, 0))
    assert out.photos == [] and "florida" in out.note()
    assert len(asked) == 2 * 3 and len(set(asked)) == 2  # two photos, three tries each


def test_original_detail_is_not_overstated():
    """Web Mercator pixels are smaller on the ground than the photo was taken."""
    lon, lat = PLACES["palm-beach-county-ortho"]
    grid = grid_for(lon, lat, None)
    out = collect(lon, lat, grid, [with_server(PALM_BEACH, MapServer())], waits=(0, 0))
    assert len(out.photos) == 6  # of nine years
    assert out.photos[0].found.captured_to == date(2026, 1, 27)
    assert all(p.source_m_per_px >= 0.1524 for p in out.photos)


def test_a_huge_building_stays_within_the_size_limit():
    lon, lat = PLACES["kyfromabove-ortho"]
    grid = grid_for(lon, lat, geojson(corners(lon, lat, 700, 500)))
    server = MapServer(catalogue=[(1, "A_2024", 1)])
    source = with_server(KENTUCKY, server)
    source.fetch(source.list_photos(lon, lat, grid)[0], grid)
    width, height = (int(v) for v in server.exports[0][1]["size"].split(","))
    assert 5000 < width <= 8010 and height <= 8010


# --- New Jersey -------------------------------------------------------------------------


class TileStore:
    """Real tile files in New Jersey's projection, served in parts."""

    def __init__(self, places, size_px=1000, step=0.5, dtype=np.uint16, cut_after=None):
        to_feet = Transformer.from_crs(4326, 3424, always_xy=True)
        x, y = to_feet.transform(*np.mean(places, axis=0))
        side = size_px * step
        self.files, self.asked, self.bytes = {}, 0, 0
        self.cut_after = cut_after
        # The building stands across the border of the two tiles.
        border = round(x)
        top = round(y + side / 2)
        for name, left in (("A1_W", border - side), ("A1_E", border)):
            gray = dots(size_px, size_px, left, top, step, "EPSG:3424", places, 1.5)
            data = gray.astype(dtype) * (257 if dtype == np.uint16 else 1)
            with rasterio.MemoryFile() as memory:
                with memory.open(
                    driver="GTiff", width=size_px, height=size_px, count=4, dtype=dtype,
                    crs="EPSG:3424", transform=from_origin(left, top, step, step),
                    tiled=True, blockxsize=256, blockysize=256,
                ) as tile:  # fmt: skip
                    tile.write(np.moveaxis(np.dstack([data, data[..., :1]]), 2, 0))
                self.files[name] = memory.read()

    def get(self, source, url, params, timeout):
        key = params["outFields"]
        rows = [{"attributes": {key: n}} for n in self.files] if "2025" in url else []
        return json.dumps({"features": rows}).encode(), "application/json"

    def get_part(self, source, url, start, length, timeout):
        self.asked += 1
        if self.cut_after is not None and self.asked > self.cut_after:
            raise SourceDown(source)
        assert "/2025/cog/" in url
        data = self.files[url.rsplit("/", 1)[1].removesuffix(".tif")]
        part = data[start : start + length]
        self.bytes += len(part)
        return part, len(data)


def trenton(**store):
    lon, lat = -74.7701, 40.2202
    places = corners(lon, lat)
    tiles = TileStore(places, **store)
    grid = grid_for(lon, lat, geojson(places))
    return tiles, NewJersey(get=tiles.get, get_part=tiles.get_part), lon, lat, grid, places


def test_new_jersey_building_across_two_tiles():
    _, source, lon, lat, grid, places = trenton()
    [found] = source.list_photos(lon, lat, grid)
    assert found.label == "New Jersey 2025" and found.captured_to == date(2025, 12, 31)
    photo = source.fetch(found, grid)
    assert photo.ground_m_per_px(grid) == pytest.approx(0.1524, rel=0.001)
    dots_land_on_the_corners(photo, grid, places)
    drawn = draw_on_grid(photo, grid)
    assert drawn.min() >= 18 and drawn.max() > 150  # 16 bit to 8, and no seam between tiles


def test_new_jersey_offers_every_year():
    _, source, lon, lat, grid, _ = trenton()
    names = {"NJ_Statewide_Ortho_Grid_2025_6in_AWS": "Tile_Name_", "grid2007d": "TILE_NO"}

    def both(name, url, params, timeout):
        assert params["outFields"] == next(f for g, f in names.items() if g in url)
        rows = [{"attributes": {params["outFields"]: "F11B14"}}]
        return json.dumps({"features": rows}).encode(), "application/json"

    source.get = both
    listed = source.list_photos(lon, lat, grid)
    assert [f.captured_to.year for f in listed] == [2025, 2020, 2015, 2012, 2007]


def test_new_jersey_reads_only_a_part_of_a_large_file():
    tiles, source, lon, lat, grid, _ = trenton(size_px=3000, dtype=np.uint8)
    source.fetch(source.list_photos(lon, lat, grid)[0], grid)
    assert tiles.bytes < 0.35 * sum(len(f) for f in tiles.files.values())


@pytest.mark.parametrize("cut_after", [0, 1, 2, 3])
def test_new_jersey_connection_lost_is_down_never_half_a_picture(cut_after):
    tiles, source, lon, lat, grid, _ = trenton(size_px=2000)
    source.fetch(source.list_photos(lon, lat, grid)[0], grid)
    assert tiles.asked > cut_after  # so it really is cut off below
    tiles.asked, tiles.cut_after = 0, cut_after
    with pytest.raises(SourceDown):
        source.fetch(source.list_photos(lon, lat, grid)[0], grid)


def test_outside_new_jersey_has_no_tiles():
    _, source, lon, lat, grid, _ = trenton()
    source.get = lambda *_: (b'{"features": []}', "application/json")
    assert source.list_photos(lon, lat, grid) == []


# --- the whole way: worker and "try again" ----------------------------------------------


@pytest.fixture
def app_and_data(engine, tmp_path, sign_in):
    storage = LocalStorage(tmp_path / "data")
    yield sign_in(TestClient(create_app(engine, storage), raise_server_exceptions=False)), storage
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM projects"))


def address_project(engine) -> uuid.UUID:
    lon, lat = PLACES["kyfromabove-ortho"]
    with Session(engine) as s:
        project = create_project(s, DEFAULT_COMPANY_ID, "Lot 7")
        s.add(
            Location(
                project_id=project.id,
                label="x",
                lon=lon,
                lat=lat,
                match="exact",
                geocoder="overture",
                building=geojson(corners(lon, lat)),
            )
        )
        s.commit()
        return project.id


def run_worker(engine, storage, server) -> None:
    sessions = sessionmaker(engine, expire_on_commit=False)
    Worker(sessions, storage, [with_server(KENTUCKY, server)], waits=(0, 0)).work_one()


def test_photos_failed_then_collected_again(app_and_data, engine):
    client, storage = app_and_data
    url = f"/api/projects/{address_project(engine)}"
    assert client.post(f"{url}/prepare").json()["code"] == "already_preparing"

    run_worker(engine, storage, MapServer(down=["ImageServer"]))
    assert client.get(url).json()["location"]["prep"]["status"] == "failed"

    response = client.post(f"{url}/prepare")
    assert response.status_code == 202
    assert response.json()["location"]["prep"] == {"status": "queued", "step": "", "error": None}

    roof = corners(*PLACES["kyfromabove-ortho"])
    run_worker(engine, storage, MapServer(catalogue=[(1, "A_2024", 1)], roof=roof))
    body = client.get(url).json()
    assert body["location"]["prep"]["status"] == "ready"
    assert len(body["images"]) == 5
    newest = body["images"][0]
    assert newest["selected"] and newest["provider"] == "kyfromabove-ortho"
    assert newest["captured_from"] == "2024-01-01"
    assert newest["attribution"] == "Commonwealth of Kentucky, KyFromAbove"
    assert newest["source_m_per_px"] == pytest.approx(0.0762, rel=0.01)
    assert client.get(f"{url}/image").status_code == 200

    response = client.post(f"{url}/prepare")  # collecting twice would double the photos
    assert (response.status_code, response.json()["code"]) == (409, "already_prepared")


def test_better_photos_replace_a_rough_one_until_it_is_used(app_and_data, engine):
    client, storage = app_and_data
    url = f"/api/projects/{address_project(engine)}"
    roof = corners(*PLACES["kyfromabove-ortho"])
    good = MapServer(catalogue=[(1, "A_2024", 1)], roof=roof)
    sessions = sessionmaker(engine, expire_on_commit=False)

    def run(server):
        sources = [with_server(KENTUCKY, server)]
        rough = with_server(replace(KENTUCKY, name="national"), good)
        Worker(sessions, storage, sources, waits=(0, 0), rough=rough).work_one()
        return client.get(url).json()

    body = run(MapServer(down=["ImageServer"]))
    assert body["image"] and {i["provider"] for i in body["images"]} == {"national"}
    assert body["location"]["can_look_again"] is True
    assert client.post(f"{url}/prepare").status_code == 202
    body = run(good)
    assert {i["provider"] for i in body["images"]} == {"kyfromabove-ortho"} and body["image"]
    assert body["location"]["can_look_again"] is False


def test_a_rough_photo_that_was_drawn_on_is_kept(app_and_data, engine):
    client, storage = app_and_data
    url = f"/api/projects/{address_project(engine)}"
    roof = corners(*PLACES["kyfromabove-ortho"])
    rough = with_server(KENTUCKY, MapServer(catalogue=[(1, "A_2024", 1)], roof=roof))
    sources = [with_server(KENTUCKY, MapServer(down=["ImageServer"]))]
    sessions = sessionmaker(engine, expire_on_commit=False)
    Worker(sessions, storage, sources, waits=(0, 0), rough=rough).work_one()
    body = client.get(url).json()
    assert body["image"] and body["location"]["can_look_again"] is True
    edited = (body["outline"] or {"corners": {}}) | {"waste_pct": 12}
    answer = client.put(f"{url}/outline", json={"revision": body["revision"], "outline": edited})
    assert answer.status_code == 200
    assert client.get(url).json()["location"]["can_look_again"] is False
    assert client.post(f"{url}/prepare").json()["code"] == "already_prepared"
    assert client.get(url).json()["image"]


def test_prepare_again_when_no_photo_was_found(app_and_data, engine):
    client, storage = app_and_data
    project_id = address_project(engine)
    run_worker(engine, storage, MapServer(empty=["ImageServer"]))
    body = client.get(f"/api/projects/{project_id}").json()
    assert body["location"]["prep"]["status"] == "ready" and body["images"] == []
    assert client.post(f"/api/projects/{project_id}/prepare").status_code == 202


def test_prepare_keeps_photos_when_a_later_step_failed(app_and_data, engine):
    client, storage = app_and_data
    project_id = address_project(engine)
    run_worker(engine, storage, MapServer(catalogue=[(1, "A_2024", 1)]))
    with engine.begin() as conn:
        conn.execute(update(Location).values(prep_status="failed", prep_step="heights"))
    body = client.post(f"/api/projects/{project_id}/prepare").json()
    assert body["location"]["prep"]["step"] == "heights" and len(body["images"]) == 5


def test_prepare_is_only_for_address_projects(app_and_data):
    client, _ = app_and_data
    project_id = upload(client, files.picture("PNG")).json()["id"]
    response = client.post(f"/api/projects/{project_id}/prepare")
    assert (response.status_code, response.json()["code"]) == (409, "not_an_address_project")
    assert client.post(f"/api/projects/{uuid.uuid4()}/prepare").status_code == 404


# --- the national photo: its detail differs by place ------------------------------------


@pytest.mark.parametrize("times", [1, 2, 3])
def test_the_real_detail_of_the_national_photo_is_found(times):
    """Asked for at 30 cm; where it is coarser its pixels come repeated."""
    asked = []

    def answer(source, url, params, timeout):
        asked.append(params)
        width, height = (int(v) for v in params["size"].split(","))
        cells = np.random.default_rng(5).integers(30, 220, (height, width, 3), np.uint8)
        full = cells.repeat(times, axis=0).repeat(times, axis=1)[:height, :width]
        return cv2.imencode(".png", full)[1].tobytes(), "image/png"

    grid = Grid(-82.42, 29.72, 0.05, 1200, 1200)
    source = replace(ROUGH_PHOTOS, get=answer)
    [found] = source.list_photos(grid.lon0, grid.lat0, grid)
    photo = source.fetch(found, grid)
    assert photo.ground_m_per_px(grid) == pytest.approx(0.30 * times, rel=0.01)
    assert asked[0]["interpolation"] == "RSP_NearestNeighbor"
    # Still in its place, and nothing of the roof is cut off.
    left, top = photo.transform[2], photo.transform[5]
    box = [float(v) for v in asked[0]["bbox"].split(",")]
    assert (left, top) == pytest.approx((box[0], box[3]))
    assert photo.covered.all() and draw_on_grid(photo, grid).any(axis=2).all()
