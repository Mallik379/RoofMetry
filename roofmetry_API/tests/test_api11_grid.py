"""API-11: every photo on the same grid."""

import math

import numpy as np
import pytest

from app.grid import FINEST_M_PER_PX, MARGIN_M, MAX_SIDE_PX, draw_on_grid, grid_for
from tests.geophotos import CENTRE, building, dot_centre, geojson, photo_with_dots

UTM_16N = "EPSG:32616"  # Kentucky's UTM zone: true metres, but not centred on the house
WEB_MERCATOR = "EPSG:3857"  # stretched by about 27% here


def expected_pixels(grid, corners):
    """Where the corners must be: from the grid's centre and true metres."""
    return [tuple(float(v) for v in grid.to_pixel(lon, lat)) for lon, lat in corners]


# --- Done when: a building at known positions lands on the right pixels on two photos ----


@pytest.mark.parametrize("turn_deg", [0.0, 23.0])
def test_known_corners_land_on_the_right_pixels_on_two_photos_in_different_projections(
    turn_deg,
):
    corners = building(20, 12, turn_deg)
    grid = grid_for(*CENTRE, geojson(corners))
    photos = {
        "UTM, 7.6 cm": photo_with_dots(UTM_16N, 0.076, corners),
        "Web Mercator, 15 cm": photo_with_dots(WEB_MERCATOR, 0.15, corners, sigma_px=1.0),
    }
    where = expected_pixels(grid, corners)
    for name, photo in photos.items():
        on_grid = draw_on_grid(photo, grid)
        for (ex, ey), corner in zip(where, corners, strict=True):
            fx, fy = dot_centre(on_grid, ex, ey)
            assert math.hypot(fx - ex, fy - ey) < 0.5, (name, corner, (fx, fy), (ex, ey))


def test_the_grid_is_in_true_metres_not_web_mercator():
    corners = building(20, 12)
    grid = grid_for(*CENTRE, geojson(corners))
    (x1, y1), (x2, y2), (x3, y3), _ = expected_pixels(grid, corners)
    assert grid.m_per_px == FINEST_M_PER_PX
    assert math.hypot(x2 - x1, y2 - y1) == pytest.approx(20 / 0.05, abs=0.05)  # 400 px
    assert math.hypot(x3 - x2, y3 - y2) == pytest.approx(12 / 0.05, abs=0.05)  # 240 px
    # A 20 m wall measured in Web Mercator would be about 27% too long here.
    assert 1 / math.cos(math.radians(CENTRE[1])) == pytest.approx(1.27, abs=0.01)


def test_north_is_up_and_the_building_is_centred_with_12_m_around_it():
    corners = building(20, 12)
    grid = grid_for(*CENTRE, geojson(corners))
    assert (grid.width_px, grid.height_px) == (
        (20 + 2 * MARGIN_M) / 0.05,
        (12 + 2 * MARGIN_M) / 0.05,
    )
    (nw, ne, se, sw) = expected_pixels(grid, corners)
    assert nw[1] == pytest.approx(ne[1], abs=0.01) and nw[1] < sw[1]  # north on top
    assert nw[0] == pytest.approx(MARGIN_M / 0.05, abs=0.05)
    assert nw[1] == pytest.approx(MARGIN_M / 0.05, abs=0.05)
    assert se[0] == pytest.approx(grid.width_px - MARGIN_M / 0.05, abs=0.05)


def test_a_turned_building_gets_a_bigger_box():
    straight = grid_for(*CENTRE, geojson(building(20, 12)))
    turned = grid_for(*CENTRE, geojson(building(20, 12, 45)))
    assert turned.width_px > straight.width_px and turned.height_px > straight.height_px
    # The box reaches 12 m past the outermost corner on each side.
    xs, ys = zip(*expected_pixels(turned, building(20, 12, 45)), strict=True)
    assert min(xs) == pytest.approx(MARGIN_M / 0.05, abs=0.5)
    assert min(ys) == pytest.approx(MARGIN_M / 0.05, abs=0.5)


def test_a_huge_building_keeps_the_longer_side_within_6000_px():
    corners = building(400, 120)  # 424 m with the margins: 0.05 m/px would be 8,480 px
    grid = grid_for(*CENTRE, geojson(corners))
    assert max(grid.width_px, grid.height_px) == MAX_SIDE_PX
    assert grid.m_per_px == pytest.approx(424 / 6000)
    (x1, y1), (x2, y2), _, _ = expected_pixels(grid, corners)
    assert math.hypot(x2 - x1, y2 - y1) * grid.m_per_px == pytest.approx(400, abs=0.01)


def test_without_an_outline_the_grid_is_around_the_point():
    grid = grid_for(*CENTRE, None)
    assert (grid.lon0, grid.lat0) == CENTRE
    assert grid.width_px == grid.height_px == (30 + 2 * MARGIN_M) / 0.05
    x, y = grid.to_pixel(*CENTRE)
    assert (float(x), float(y)) == pytest.approx((grid.width_px / 2, grid.height_px / 2))


def test_pixel_and_place_round_trip():
    grid = grid_for(*CENTRE, geojson(building()))
    lon, lat = grid.to_lonlat(123.25, 456.75)
    x, y = grid.to_pixel(lon, lat)
    assert (float(x), float(y)) == pytest.approx((123.25, 456.75), abs=1e-6)


def test_places_a_photo_does_not_cover_stay_black():
    corners = building()
    grid = grid_for(*CENTRE, geojson(corners))
    small = photo_with_dots(UTM_16N, 0.076, corners, size_m=30)  # smaller than the grid
    on_grid = draw_on_grid(small, grid)
    assert on_grid.shape == (grid.height_px, grid.width_px, 3)
    assert (on_grid[:5, :5] == 0).all()  # the far corner of the grid has no photo
    assert on_grid[grid.height_px // 2, grid.width_px // 2, 0] >= 20


def test_true_pixel_size_of_a_photo():
    grid = grid_for(*CENTRE, geojson(building()))
    assert photo_with_dots(UTM_16N, 0.076, building()).ground_m_per_px(grid) == pytest.approx(
        0.076, rel=0.002
    )
    web = photo_with_dots(WEB_MERCATOR, 0.15, building())
    assert web.ground_m_per_px(grid) == pytest.approx(
        0.15 * math.cos(math.radians(38.05)), rel=0.002
    )


def test_drawing_on_a_6000_px_grid_is_quick_enough_for_a_worker():
    import time

    grid = grid_for(*CENTRE, geojson(building(276, 276)))
    assert grid.width_px == 6000
    photo = photo_with_dots(UTM_16N, 0.3, building(), size_m=320)
    start = time.perf_counter()
    on_grid = draw_on_grid(photo, grid)
    assert on_grid.shape[:2] == (6000, 6000)
    assert time.perf_counter() - start < 10
    assert np.count_nonzero(on_grid) > 0
