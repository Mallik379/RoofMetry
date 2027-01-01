"""API-11: the photo of Alachua County, made of tiles. Made-up answers, no internet."""

import io
import re
import threading
from dataclasses import replace
from datetime import date
from urllib.error import HTTPError, URLError

import cv2
import numpy as np
import pytest
from pyproj import Transformer

from app.grid import draw_on_grid, grid_for
from app.health_checks import PLACES
from app.photos import collect
from app.settings import get_settings
from app.sources import PHOTO_SOURCES, SourceDown, http, photo_sources
from app.sources.states import ALACHUA
from app.sources.tiles import EDGE
from tests.geophotos import dot_centre

LON, LAT = PLACES["alachua-county-ortho"]  # a public building
GRID = grid_for(LON, LAT, None)
TO_MAP = Transformer.from_crs(4326, 3857, always_xy=True)
SPOTS = [(LON, LAT), (LON + 0.00008, LAT + 0.00005), (LON - 0.00009, LAT - 0.00006)]


class County:
    """Tiles with a bright dot exactly at each spot."""

    def __init__(self, missing=lambda row, column: False, broken=None):
        self.asked, self.missing, self.broken = [], missing, broken
        self.lock = threading.Lock()

    def __call__(self, name, url, timeout):
        level, row, column = map(int, re.fullmatch(r".*/tile/(\d+)/(\d+)/(\d+)", url).groups())
        with self.lock:
            self.asked.append((level, row, column))
            number = len(self.asked)
        if number == self.broken:
            raise SourceDown(name)
        if self.missing(row, column):
            return None
        step = 2 * EDGE / 256 / 2**level
        y, x = np.mgrid[0:256, 0:256] + 0.5
        light = np.full((256, 256), 90.0)
        for spot in SPOTS:
            mx, my = TO_MAP.transform(*spot)
            dx = x - ((mx + EDGE) / step - column * 256)
            dy = y - ((EDGE - my) / step - row * 256)
            light += 160 * np.exp(-(dx**2 + dy**2) / 4.5)
        picture = np.repeat(light.clip(0, 255).astype(np.uint8)[:, :, None], 3, axis=2)
        return cv2.imencode(".png", picture)[1].tobytes()


def photo(county):
    source = replace(ALACHUA, get=county)
    [found] = source.list_photos(LON, LAT, GRID)
    return source.fetch(found, GRID)


def test_it_is_off_until_someone_switches_it_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "ALACHUA_PHOTOS", False)
    assert photo_sources() == PHOTO_SOURCES and ALACHUA not in PHOTO_SOURCES
    monkeypatch.setattr(get_settings(), "ALACHUA_PHOTOS", True)
    assert photo_sources() == [*PHOTO_SOURCES, ALACHUA]


def test_it_says_what_it_must():
    assert ALACHUA.attribution == "Alachua County Property Appraiser"
    assert "Only for tests" in ALACHUA.licence
    assert ALACHUA.covers(LON, LAT) and not ALACHUA.covers(-81.3792, 28.5384)  # Orlando


def test_dots_land_on_the_right_pixels():
    county = County()
    drawn = draw_on_grid(photo(county), GRID)
    for spot in SPOTS:
        x, y = (float(v) for v in GRID.to_pixel(*spot))
        got_x, got_y = dot_centre(drawn, x, y)
        assert abs(got_x - x) < 0.5 and abs(got_y - y) < 0.5
    assert {level for level, _, _ in county.asked} == {20}
    assert len(county.asked) == len(set(county.asked)) <= 100


def test_a_coarse_grid_asks_for_coarser_tiles():
    county = County()
    source = replace(ALACHUA, get=county)
    wide = replace(GRID, m_per_px=GRID.m_per_px * 16)
    assert source.fetch(source.list_photos(LON, LAT, wide)[0], wide) is not None
    assert max(level for level, _, _ in county.asked) < 20 and len(county.asked) <= 100


def test_outside_the_photo_there_is_none_and_an_edge_is_marked():
    assert photo(County(missing=lambda row, column: True)) is None
    whole = County()
    photo(whole)
    first = min(column for _, _, column in whole.asked)
    part = photo(County(missing=lambda row, column: column == first))
    assert not part.covered[:, :256].any() and part.covered[:, 256:].all()


def test_a_tile_that_fails_is_never_a_hole():
    with pytest.raises(SourceDown):
        photo(County(broken=3))
    for answer in (b"", b"<html>busy</html>"):
        with pytest.raises(SourceDown):
            photo(lambda *args, answer=answer: answer)


def test_it_is_collected_with_its_year_and_true_detail():
    source = replace(ALACHUA, get=County())
    out = collect(LON, LAT, GRID, [source], waits=(0,), today=date(2027, 1, 1))
    [got] = out.photos
    assert out.down == [] and got.found.label == "Alachua County 2020"
    assert got.found.captured_to.year == 2020 and 0.129 < got.source_m_per_px < 0.131


def test_only_a_404_means_that_there_is_no_tile(monkeypatch):
    def fail(error):
        def ask(*args, **kwargs):
            raise error

        monkeypatch.setattr(http, "urlopen", ask)

    fail(HTTPError("https://x", 404, "no", {}, io.BytesIO()))
    assert http.get_if_there("x", "https://x", 1) is None
    with pytest.raises(SourceDown):
        http.get("x", "https://x", {}, 1)
    for error in (HTTPError("https://x", 500, "no", {}, io.BytesIO()), URLError("gone")):
        fail(error)
        with pytest.raises(SourceDown):
            http.get_if_there("x", "https://x", 1)
