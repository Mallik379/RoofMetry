"""API-11: the real photo sources, tested with saved answers. Nothing here uses the
internet: every request goes to a made-up server that knows the services' real answers and
draws its pictures itself, with bright dots on known places.
"""

import io
import json
import logging
import ssl
from datetime import date
from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile
from pyproj import CRS, Transformer

from app.grid import draw_on_grid, grid_for
from app.photos import collect
from app.sources import PHOTO_SOURCES, SourceDown, web
from app.sources.states import FLORIDA, KENTUCKY, MISSOURI, NEW_JERSEY, PALM_BEACH, VERMONT
from tests.geophotos import GEOD, dot_centre, geojson

SAVED = Path(__file__).parent / "saved"
PLACES = {  # where the saved answers were asked
    "KyFromAbove": (-84.5040, 38.0497),
    "NJ Office of GIS": (-74.7699, 40.2204),
    "Missouri MSDIS": (-92.3290, 38.9517),
    "Vermont VCGI": (-72.5806, 44.2624),
    "Palm Beach County": (-80.0534, 26.7153),
    "Florida DEP / FDOT": (-84.2807, 30.4383),
}
FLORIDA_INFO = {  # the form the service documents; pixel in metres
    "spatialReference": {"wkid": 3087, "latestWkid": 3087},
    "pixelSizeX": 0.1524,
    "capabilities": "Catalog,Image,Metadata",
}


def saved(name: str) -> dict:
    return json.loads((SAVED / f"{name}.json").read_text(encoding="utf-8"))


def corners_at(place) -> list:
    """A 20 x 12 m building, from geodesic distances (independent of the grid)."""
    out = []
    for east, north in ((-10, 6), (10, 6), (10, -6), (-10, -6)):
        azimuth = float(np.degrees(np.arctan2(east, north)))
        lon, lat, _ = GEOD.fwd(*place, azimuth, float(np.hypot(east, north)))
        out.append((lon, lat))
    return out


def dots(crs, left, top, pixel, cols, rows, corners) -> np.ndarray:
    """Grey values of a dark picture with a bright dot (0.25 m wide) on every corner."""
    if cols * rows > 4_000_000:
        return np.full((rows, cols), 20.0)  # too large to draw dots quickly; plain grey
    to_crs = Transformer.from_crs(CRS(crs).geodetic_crs, crs, always_xy=True)
    c, r = np.meshgrid(np.arange(cols) + 0.5, np.arange(rows) + 0.5)
    lon, lat = corners[0]
    lon2, lat2, _ = GEOD.fwd(lon, lat, 90, 0.25)
    sigma = np.hypot(*np.subtract(to_crs.transform(lon2, lat2), to_crs.transform(lon, lat)))
    value = np.zeros((rows, cols))
    for lon, lat in corners:
        x, y = to_crs.transform(lon, lat)
        value += np.exp(
            -((c * pixel + left - x) ** 2 + (top - r * pixel - y) ** 2) / (2 * sigma**2)
        )
    return np.clip(20 + 230 * value, 0, 255)


class Server:
    """Stands in for the internet."""

    def __init__(self, place):
        self.corners = corners_at(place)
        self.queries: dict[str, dict] = {}  # part of the address -> answer
        self.info: dict[str, dict] = {}
        self.down: set[str] = set()  # parts of addresses that do not answer
        self.empty: set[str] = set()  # services without pixels here
        self.files: dict[str, bytes] = {}
        self.asked: list[tuple[str, dict]] = []
        self.ranges: list[int] = []

    def get(self, url, params=None, first=0, last=None):
        self.asked.append((url, params or {}))
        if any(part in url for part in self.down):
            raise SourceDown("HTTP 500")
        if url.endswith("/exportImage"):
            return self.picture(url, params)
        if last is not None:
            name = url.rsplit("/", 1)[1]
            if name not in self.files:
                raise web.NotThere
            self.ranges.append(last - first + 1)
            return self.files[name][first : last + 1]
        table = self.queries if url.endswith("/query") else self.info
        for part, answer in table.items():
            if part in url:
                return json.dumps(answer).encode()
        if url.endswith("/query"):
            return b'{"features": []}'
        raise AssertionError(f"unexpected request: {url}")

    def picture(self, url, p):
        left, bottom, right, top = map(float, p["bbox"].split(","))
        cols, rows = map(int, p["size"].split(","))
        assert (right - left) / cols == pytest.approx((top - bottom) / rows)
        assert p["bboxSR"] == p["imageSR"]
        image = np.zeros((rows, cols, 4), np.uint8)
        if not any(part in url for part in self.empty):
            crs = f"EPSG:{p['imageSR']}"
            grey = dots(crs, left, top, (right - left) / cols, cols, rows, self.corners)
            image[..., :3] = grey[..., None].astype(np.uint8)
            image[..., 3] = 255
        return cv2.imencode(".png", image)[1].tobytes()

    def exports(self) -> list[dict]:
        return [p for url, p in self.asked if url.endswith("/exportImage")]


@pytest.fixture
def server(monkeypatch):
    def start(source) -> Server:
        s = Server(PLACES[source.name])
        s.queries = {
            "Phase3": saved("kentucky_phase3"),
            "Phase2": saved("kentucky_phase2"),
            "Missouri": saved("missouri"),
            "VCGI": saved("vermont"),
            "NJ_Statewide": saved("new_jersey"),
        }
        monkeypatch.setattr(web, "get", s.get)
        return s

    # Nothing may reach the internet, also by mistake.
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to use the internet")

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    FLORIDA._asked.clear()
    yield start
    FLORIDA._asked.clear()


def grid_at(source):
    place = PLACES[source.name]
    return place, grid_for(*place, geojson(corners_at(place)))


def gather(source):
    place, grid = grid_at(source)
    return collect(*place, grid, [source], waits=(0,))


def labels(got) -> list[str]:
    return [p.found.label for p in got.photos]


def assert_corners_in_place(got, source, limit=0.5):
    _, grid = grid_at(source)
    assert got.photos
    for photo in got.photos:
        image = cv2.imdecode(np.frombuffer(photo.png, np.uint8), cv2.IMREAD_COLOR)
        for corner in corners_at(PLACES[source.name]):
            x, y = (float(v) for v in grid.to_pixel(*corner))
            seen = dot_centre(image, x, y, reach=18)
            assert np.hypot(seen[0] - x, seen[1] - y) < limit, photo.found.label


# --- every source ------------------------------------------------------------------------


def test_all_six_sources_are_in_the_list_with_their_facts():
    assert [s.name for s in PHOTO_SOURCES] == list(PLACES)
    for source in PHOTO_SOURCES:
        assert source.licence and source.attribution and source.area and source.pixel_m
        assert source.covers(*PLACES[source.name])
        assert not source.covers(-100.0, 45.0)
    # Their terms are not known; that must stay visible.
    assert "Not stated" in PALM_BEACH.licence and "Not stated" in FLORIDA.licence


@pytest.mark.parametrize("crs", [3089, 6527, 26915, 32145, 3857, 3086, 3087])
def test_longitude_and_latitude_mean_the_same_place_in_every_projection(crs):
    """No datum shifts: a shift for only one source (0.7 m for Florida's 3087) would move
    its photos against the others."""
    _, grid = grid_at(FLORIDA)
    lon, lat = grid.to_lonlat(grid.width_px / 2, grid.height_px / 2)
    ours = Transformer.from_crs(grid.crs, crs, always_xy=True).transform(0.0, 0.0)
    plain = Transformer.from_crs(CRS(crs).geodetic_crs, crs, always_xy=True).transform(lon, lat)
    assert ours == pytest.approx(plain, abs=0.02)


def test_kentucky_has_both_flights_each_in_its_own_detail(server):
    s = server(KENTUCKY)
    got = gather(KENTUCKY)
    assert labels(got) == ["KyFromAbove 2024", "KyFromAbove 2019"]
    assert [p.source_m_per_px for p in got.photos] == pytest.approx([0.0762, 0.1524], rel=0.001)
    assert got.photos[0].found.captured_from == date(2024, 1, 1)
    # Every download is pinned to the tiles of that year.
    for request in s.exports():
        rule = json.loads(request["mosaicRule"])
        assert rule["mosaicMethod"] == "esriMosaicLockRaster" and rule["lockRasterIds"]
    assert_corners_in_place(got, KENTUCKY)


def test_kentucky_tiles_without_a_year_get_the_years_of_the_whole_flight(server, monkeypatch):
    monkeypatch.setitem(PLACES, "KyFromAbove", (-85.76, 38.25))
    s = server(KENTUCKY)
    s.queries = {"Phase2": saved("kentucky_louisville")}
    got = gather(KENTUCKY)
    assert labels(got) == ["KyFromAbove 2019-2022"]
    found = got.photos[0].found
    assert (found.captured_from, found.captured_to) == (date(2019, 1, 1), date(2022, 12, 31))


def test_a_year_that_only_touches_the_rim_is_not_a_photo_of_the_building(server):
    s = server(KENTUCKY)
    answer = saved("kentucky_phase3")
    lon, lat = PLACES["KyFromAbove"]
    beside = [[lon + 0.0001, lat - 1], [lon + 1, lat - 1], [lon + 1, lat + 1]]
    beside += [[lon + 0.0001, lat + 1], beside[0]]
    answer["features"].append(
        {
            "attributes": {"OBJECTID": 99, "Name": "N1E1_2025_Season1", "LowPS": 0.25},
            "geometry": {"rings": [beside]},
        }
    )
    s.queries["Phase3"] = answer
    assert labels(gather(KENTUCKY)) == ["KyFromAbove 2024", "KyFromAbove 2019"]


def test_missouri(server):
    server(MISSOURI)
    got = gather(MISSOURI)
    assert labels(got) == ["Missouri MSDIS 2023-2024"]
    found = got.photos[0].found
    assert (found.captured_from.year, found.captured_to.year) == (2023, 2024)
    assert got.photos[0].source_m_per_px == pytest.approx(0.15, rel=0.001)
    assert_corners_in_place(got, MISSOURI)


def test_vermont_lists_every_year(server):
    server(VERMONT)
    got = gather(VERMONT)
    assert labels(got) == ["Vermont VCGI 2024", "Vermont VCGI 2023", "Vermont VCGI 2021-2022"]
    assert [p.source_m_per_px for p in got.photos] == pytest.approx([0.3, 0.15, 0.3], rel=0.001)
    assert_corners_in_place(got, VERMONT)


def test_palm_beach_has_two_years_in_true_metres(server):
    server(PALM_BEACH)
    got = gather(PALM_BEACH)
    assert labels(got) == ["Palm Beach County 2026", "Palm Beach County 2025"]
    # Web Mercator's 15.2 cm are 13.6 cm on the ground at this latitude.
    assert got.photos[0].source_m_per_px == pytest.approx(0.1362, rel=0.005)
    assert all(p.found.captured_to <= date.today() for p in got.photos)
    assert_corners_in_place(got, PALM_BEACH)


def test_an_empty_photo_is_dropped_and_is_not_a_source_that_is_down(server):
    s = server(PALM_BEACH)
    s.empty = {"2026"}
    got = gather(PALM_BEACH)
    assert labels(got) == ["Palm Beach County 2025"] and got.down == []
    s.empty = {"2026", "2025"}
    got = gather(PALM_BEACH)
    assert got.photos == [] and got.down == [] and got.note() is None


def florida_tile(name="Leon", size=0.1524):
    lon, lat = PLACES["Florida DEP / FDOT"]
    ring = [[lon - 1, lat - 1], [lon - 1, lat + 1], [lon + 1, lat + 1], [lon + 1, lat - 1]]
    return {
        "features": [
            {
                "attributes": {"OBJECTID": 7, "Name": name, "LowPS": size},
                "geometry": {"rings": [[*ring, ring[0]]]},
            }
        ]
    }


def test_florida_asks_every_year_and_keeps_the_ones_with_this_county(server):
    s = server(FLORIDA)
    s.info = {"Aerial_Imagery_": FLORIDA_INFO}
    s.queries = {"_2020/": florida_tile(), "_2011/": florida_tile(size=0.3048)}
    got = gather(FLORIDA)
    assert labels(got) == ["Florida DEP / FDOT 2020", "Florida DEP / FDOT 2011"]
    assert [p.source_m_per_px for p in got.photos] == pytest.approx([0.1524, 0.3048], rel=0.005)
    assert got.photos[0].found.captured_from == date(2019, 10, 1)
    asked = {url for url, _ in s.asked if url.endswith("/query")}
    assert len(asked) == len(FLORIDA.layers) == 14
    assert_corners_in_place(got, FLORIDA)


# --- New Jersey: files in cloud storage --------------------------------------------------


def nj_file(left_ft: float, top_ft: float, corners, size=1024) -> bytes:
    """A small file of the same form as the real ones: 16 bit, 4 bands, 256 px blocks."""
    grey = dots("EPSG:6527", left_ft, top_ft, 0.5, size, size, corners)
    data = np.repeat((grey.astype(np.uint16) * 257)[..., None], 4, axis=2)
    buffer = io.BytesIO()
    tifffile.imwrite(
        buffer,
        data,
        tile=(256, 256),
        photometric="rgb",
        planarconfig="contig",
        extrasamples=["unspecified"],
        metadata=None,
        extratags=[
            (33550, "d", 3, (0.5, 0.5, 0.0), True),
            (33922, "d", 6, (0.0, 0.0, 0.0, left_ft, top_ft, 0.0), True),
        ],
    )
    return buffer.getvalue()


@pytest.fixture
def jersey(server):
    """The building sits on the border of two files, side by side."""
    s = server(NEW_JERSEY)
    place = PLACES["NJ Office of GIS"]
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:6527", always_xy=True).transform(*place)
    middle, top = round(x), round(y) + 256
    s.files = {
        "WEST.tif": nj_file(middle - 512, top, s.corners),
        "EAST.tif": nj_file(middle, top, s.corners),
    }
    answer = saved("new_jersey")
    [tile] = answer["features"][:1]
    answer["features"] = [
        {**tile, "attributes": {"Tile_Name_": "WEST"}},
        {**tile, "attributes": {"Tile_Name_": "EAST"}},
    ]
    s.queries = {"NJ_Statewide": answer}
    return s


def test_new_jersey_joins_neighbouring_files_without_a_seam(jersey):
    got = gather(NEW_JERSEY)
    assert labels(got) == ["NJ Office of GIS 2025"]
    assert got.photos[0].source_m_per_px == pytest.approx(0.1524, rel=0.001)
    image = cv2.imdecode(np.frombuffer(got.photos[0].png, np.uint8), cv2.IMREAD_COLOR)
    assert image.min() >= 19  # no black line where the files meet, none at the rim
    assert_corners_in_place(got, NEW_JERSEY)
    whole = sum(len(f) for f in jersey.files.values())
    assert sum(jersey.ranges) < whole  # only the blocks that are needed


def test_new_jersey_uses_the_real_tile_names(server):
    s = server(NEW_JERSEY)
    names = {f["attributes"]["Tile_Name_"] for f in saved("new_jersey")["features"]}
    assert names
    assert gather(NEW_JERSEY).photos == []  # the file does not exist: no photo, not "down"
    assert any(url.endswith(f"/{n}.tif") for n in names for url, _ in s.asked)


def test_new_jersey_file_in_another_form_is_down_not_garbage(jersey):
    jersey.files = {name: b"not a picture" * 9000 for name in jersey.files}
    got = gather(NEW_JERSEY)
    assert got.photos == [] and got.down == ["NJ Office of GIS"]


# --- sources that are down ---------------------------------------------------------------


@pytest.mark.parametrize("source", PHOTO_SOURCES, ids=lambda s: s.name)
def test_a_source_that_is_down_is_never_no_photo_here(server, source):
    s = server(source)
    s.down = {"http"}
    got = gather(source)
    assert got.photos == [] and set(got.down) == {source.name}
    assert source.name in got.note()


def test_when_only_a_part_is_down_the_rest_is_kept_with_a_note(server):
    s = server(KENTUCKY)
    s.down = {"Phase3"}
    got = gather(KENTUCKY)
    assert labels(got) == ["KyFromAbove 2019"]
    assert "KyFromAbove" in got.note()


def test_when_florida_is_down_not_every_year_is_waited_for(server):
    s = server(FLORIDA)
    s.down = {"http"}
    gather(FLORIDA)
    assert len(s.asked) == 3 * 4  # three tries of the first four years


@pytest.mark.parametrize("answer", [b"<html>Application Error</html>", b'{"error": {"code": 500}}'])
def test_an_error_page_in_a_normal_answer_is_down(monkeypatch, answer):
    monkeypatch.setattr(web, "get", lambda *a, **k: answer)
    place, grid = grid_at(MISSOURI)
    with pytest.raises(SourceDown):
        MISSOURI.list_photos(*place, grid)


def test_an_error_instead_of_a_picture_is_down(server, monkeypatch):
    server(MISSOURI)
    place, grid = grid_at(MISSOURI)
    [found] = MISSOURI.list_photos(*place, grid)
    monkeypatch.setattr(web, "get", lambda *a, **k: b'{"error": {"code": 400}}')
    with pytest.raises(SourceDown):
        MISSOURI.fetch(found, grid)


# --- the connection ----------------------------------------------------------------------


def test_connections_are_checked_and_ignore_the_key_log_file(monkeypatch, tmp_path):
    """A virus scanner sets SSLKEYLOGFILE for every program; following it stops Python."""
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "keys.log"))
    web.tls_context.cache_clear()
    context = web.tls_context()
    assert context.keylog_filename is None
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert not (tmp_path / "keys.log").exists()


def test_failed_requests_never_show_where_the_building_is(monkeypatch, caplog):
    def broken(request, **kwargs):
        raise OSError(f"cannot reach {request.full_url}")

    monkeypatch.setattr("urllib.request.urlopen", broken)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(SourceDown) as error:
            web.get("https://example.test/query", {"geometry": "-84.504,38.0497"})
        assert gather(KENTUCKY).down
    assert "84.5" not in str(error.value)
    assert error.value.__cause__ is None
    assert caplog.records and "84.5" not in caplog.text


def test_a_large_building_is_not_downloaded_finer_than_the_grid(server):
    s = server(KENTUCKY)
    lon, lat = PLACES["KyFromAbove"]
    ring = [(lon - 0.006, lat - 0.004), (lon + 0.006, lat - 0.004)]
    ring += [(lon + 0.006, lat + 0.004), (lon - 0.006, lat + 0.004)]
    grid = grid_for(lon, lat, geojson(ring))  # about 1 km
    found = KENTUCKY.list_photos(lon, lat, grid)
    draw = KENTUCKY.fetch(found[0], grid)
    cols, rows = map(int, s.exports()[0]["size"].split(","))
    assert max(cols, rows) < 6600
    assert draw_on_grid(draw, grid).min() >= 19  # and still covers the whole grid
