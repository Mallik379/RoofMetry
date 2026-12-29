"""The one pixel grid every photo of an address project is drawn on (API-11).

North up, centred on the building, reaching 12 m past it on every side. Measured in
true metres: a transverse Mercator projection centred on the building, never Web
Mercator (which stretches lengths by about 27% at Kentucky's latitude). The same
pixel is the same place on every photo, so switching photos never moves the drawing.

Pixel convention: pixel (i, j) covers x in [i, i + 1) and y in [j, j + 1); its centre
is at (i + 0.5, j + 0.5). Corners in an outline use the same continuous positions.
"""

import math
from dataclasses import dataclass
from functools import cached_property

import cv2
import numpy as np
from pyproj import CRS, Transformer

MARGIN_M = 12.0  # reach past the building on every side
FINEST_M_PER_PX = 0.05
MAX_SIDE_PX = 6000
NO_OUTLINE_HALF_M = 15.0  # half the size assumed when no building outline is known
MESH_STEP_PX = 32  # the projection is worked out exactly every 32 px, linear between


@dataclass(frozen=True)
class Grid:
    lon0: float  # centre of the projection: the middle of the building
    lat0: float
    m_per_px: float
    width_px: int
    height_px: int

    @cached_property
    def crs(self) -> CRS:
        return CRS.from_proj4(
            f"+proj=tmerc +lat_0={self.lat0!r} +lon_0={self.lon0!r} +k=1 +x_0=0 +y_0=0 "
            "+ellps=WGS84 +units=m +no_defs"
        )

    @cached_property
    def _from_lonlat(self) -> Transformer:
        return Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)

    @cached_property
    def _to_lonlat(self) -> Transformer:
        return Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)

    def metres_to_pixel(self, east, north):
        """Projected metres (0, 0 = centre) to continuous pixel positions."""
        x = np.asarray(east) / self.m_per_px + self.width_px / 2
        y = self.height_px / 2 - np.asarray(north) / self.m_per_px
        return x, y

    def pixel_to_metres(self, x, y):
        east = (np.asarray(x) - self.width_px / 2) * self.m_per_px
        north = (self.height_px / 2 - np.asarray(y)) * self.m_per_px
        return east, north

    def to_pixel(self, lon, lat):
        return self.metres_to_pixel(*self._from_lonlat.transform(lon, lat))

    def to_lonlat(self, x, y):
        return self._to_lonlat.transform(*self.pixel_to_metres(x, y))


def _ring(building: dict | None) -> list[tuple[float, float]] | None:
    """The outer ring of a GeoJSON Polygon or MultiPolygon, in lon/lat."""
    if not building:
        return None
    coords = building.get("coordinates")
    if building.get("type") == "Polygon" and coords:
        return [tuple(p[:2]) for p in coords[0]]
    if building.get("type") == "MultiPolygon" and coords:
        return [tuple(p[:2]) for poly in coords for p in poly[0]]
    return None


def building_rings(building: dict | None, grid: Grid) -> list[np.ndarray]:
    """The outer rings of a building (GeoJSON in lon/lat) in pixels of the grid, without
    the repeated last corner. [] when no outline is known."""
    if not building or not building.get("coordinates"):
        return []
    coords = building["coordinates"]
    polygons = [coords] if building.get("type") == "Polygon" else coords
    rings = []
    for polygon in polygons:
        points = np.array([p[:2] for p in polygon[0]], dtype=float)
        if len(points) > 1 and np.allclose(points[0], points[-1], atol=1e-12):
            points = points[:-1]
        if len(points) >= 3:
            rings.append(np.column_stack(grid.to_pixel(points[:, 0], points[:, 1])))
    return rings


def grid_for(lon: float, lat: float, building: dict | None) -> Grid:
    """The grid for a building (GeoJSON in lon/lat), or for a point when none is known."""
    ring = _ring(building)
    if ring:
        lons, lats = zip(*ring, strict=True)
        # Centre on the middle of the outline's extent, measured in metres.
        rough = Grid(sum(lons) / len(lons), sum(lats) / len(lats), 1.0, 0, 0)
        east, north = rough._from_lonlat.transform(lons, lats)
        mid_lon, mid_lat = rough._to_lonlat.transform(
            (min(east) + max(east)) / 2, (min(north) + max(north)) / 2
        )
        centre = Grid(mid_lon, mid_lat, 1.0, 0, 0)
        east, north = centre._from_lonlat.transform(lons, lats)
        half_w = max(abs(min(east)), abs(max(east))) + MARGIN_M
        half_h = max(abs(min(north)), abs(max(north))) + MARGIN_M
    else:
        mid_lon, mid_lat = lon, lat
        half_w = half_h = NO_OUTLINE_HALF_M + MARGIN_M
    longer = 2 * max(half_w, half_h)
    m = max(FINEST_M_PER_PX, longer / MAX_SIDE_PX)
    # Rounded first, so 880.0000001 pixels is 880 and not 881.
    width = min(MAX_SIDE_PX, math.ceil(round(2 * half_w / m, 6)))
    height = min(MAX_SIDE_PX, math.ceil(round(2 * half_h / m, 6)))
    return Grid(mid_lon, mid_lat, m, width, height)


@dataclass(frozen=True)
class GeoImage:
    """A photo in its own map projection.

    `transform` is the affine from pixel positions to projected coordinates, as
    (a, b, c, d, e, f): X = a * col + b * row + c, Y = d * col + e * row + f, where
    (col, row) = (0, 0) is the top-left corner of the top-left pixel.
    """

    pixels: np.ndarray  # height × width × 3, RGB, uint8
    crs: str  # anything pyproj reads, such as "EPSG:3857"
    transform: tuple[float, float, float, float, float, float]
    covered: np.ndarray | None = None  # height × width, where the photo has pixels
    infrared: np.ndarray | None = None  # height × width, uint8, for photos that have it

    def _inverse(self) -> np.ndarray:
        a, b, c, d, e, f = self.transform
        return np.linalg.inv(np.array([[a, b, c], [d, e, f], [0.0, 0.0, 1.0]]))

    def ground_m_per_px(self, grid: Grid) -> float:
        """True size of one of this photo's pixels on the ground, near the building."""
        to_grid = Transformer.from_crs(self.crs, grid.crs, always_xy=True)
        from_grid = Transformer.from_crs(grid.crs, self.crs, always_xy=True)
        x0, y0 = from_grid.transform(0.0, 0.0)
        a, b, _, d, e, _ = self.transform
        e1, n1 = to_grid.transform(x0, y0)
        e2, n2 = to_grid.transform(x0 + a, y0 + d)  # one pixel along a row
        e3, n3 = to_grid.transform(x0 + b, y0 + e)  # one pixel down a column
        return (math.hypot(e2 - e1, n2 - n1) + math.hypot(e3 - e1, n3 - n1)) / 2


def draw_on_grid(photo: GeoImage, grid: Grid, band: np.ndarray | None = None) -> np.ndarray:
    """The photo redrawn on the grid (height × width × 3, RGB). Places the photo does not
    cover stay black. With `band` (such as photo.infrared) that one is redrawn instead."""
    source = photo.pixels if band is None else band
    to_photo = Transformer.from_crs(grid.crs, photo.crs, always_xy=True)
    inverse = photo._inverse()

    # Exact positions on a coarse mesh, then linear in between (the projection change is
    # smooth: the error over 32 px is far below a thousandth of a pixel).
    step = MESH_STEP_PX
    mx = np.arange(0, grid.width_px + step, step, dtype=float)
    my = np.arange(0, grid.height_px + step, step, dtype=float)
    gx, gy = np.meshgrid(mx, my)
    east, north = grid.pixel_to_metres(gx, gy)
    px, py = to_photo.transform(east, north)
    # As OpenCV pixel indexes of the photo (a pixel's centre is its index).
    col = inverse[0, 0] * px + inverse[0, 1] * py + inverse[0, 2] - 0.5
    row = inverse[1, 0] * px + inverse[1, 1] * py + inverse[1, 2] - 0.5

    # Every grid pixel centre (x + 0.5) as a position on the mesh, read linearly.
    at_x = ((np.arange(grid.width_px) + 0.5) / step).astype(np.float32)
    at_y = ((np.arange(grid.height_px) + 0.5) / step).astype(np.float32)
    map_x = np.broadcast_to(at_x[None, :], (grid.height_px, grid.width_px))
    map_y = np.broadcast_to(at_y[:, None], (grid.height_px, grid.width_px))
    out = np.zeros((grid.height_px, grid.width_px, *source.shape[2:]), dtype=np.uint8)
    band = 1024  # rows at a time, to keep memory small
    for top in range(0, grid.height_px, band):
        part = slice(top, top + band)
        bx = np.ascontiguousarray(map_x[part])
        by = np.ascontiguousarray(map_y[part])
        cols = cv2.remap(col.astype(np.float32), bx, by, cv2.INTER_LINEAR)
        rows = cv2.remap(row.astype(np.float32), bx, by, cv2.INTER_LINEAR)
        out[part] = cv2.remap(
            source,
            cols,
            rows,
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0),
        )
    return out
