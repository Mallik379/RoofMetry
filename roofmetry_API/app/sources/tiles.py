"""Photos that a map server offers only as ready-made square pictures (tiles).

Written from https://developers.arcgis.com/rest/services-reference/enterprise/map-tile/
Only the few tiles around one building are asked for, never an area in advance.
"""

import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date

import cv2
import numpy as np

from app.grid import GeoImage, Grid
from app.sources import http
from app.sources.arcgis import MARGIN_PX, box_around, is_empty, solid_black, units_per_metre
from app.sources.base import PhotoFound, PhotoSource, SourceDown

CRS = "EPSG:3857"
EDGE = 20037508.342787  # the map goes from -EDGE to EDGE, both ways
SIDE = 256  # pixels of a tile
TIMEOUT_S = 20.0
AT_ONCE = 8
MOST_TILES = 100


@dataclass
class TileSource(PhotoSource):
    url: str = ""  # of the map service; "/tile/level/row/column" follows
    label: str = ""
    taken: tuple[date, date] = (date.min, date.min)
    finest: int = 20  # the last level that has pictures
    get: Callable[..., bytes | None] = field(default=http.get_if_there, repr=False)

    def list_photos(self, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        # Whether it covers this very place shows when it is fetched.
        return [PhotoFound(self.name, "", *self.taken, label=self.label, pixel_m=self.pixel_m)]

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage | None:
        # As fine as the original, or as the grid when that is coarser.
        wanted = grid.m_per_px * units_per_metre(grid, CRS)
        level = min(self.finest, math.ceil(math.log2(2 * EDGE / SIDE / wanted) - 1e-6))
        while True:
            step = 2 * EDGE / SIDE / 2**level
            left, bottom, right, top = box_around(grid, CRS, MARGIN_PX * step)
            size = SIDE * step
            columns = range(int((left + EDGE) // size), int((right + EDGE) // size) + 1)
            rows = range(int((EDGE - top) // size), int((EDGE - bottom) // size) + 1)
            if len(columns) * len(rows) <= MOST_TILES:
                break
            level -= 1
        places = [(row, column) for row in rows for column in columns]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            tiles = list(pool.map(lambda p: self._tile(level, *p), places))
        rgb = np.zeros((len(rows) * SIDE, len(columns) * SIDE, 3), np.uint8)
        covered = np.zeros(rgb.shape[:2], bool)
        for (row, column), tile in zip(places, tiles, strict=True):
            if tile is None:
                continue
            y, x = (row - rows[0]) * SIDE, (column - columns[0]) * SIDE
            rgb[y : y + SIDE, x : x + SIDE] = cv2.cvtColor(tile[:, :, :3], cv2.COLOR_BGR2RGB)
            covered[y : y + SIDE, x : x + SIDE] = tile.shape[2] == 3 or tile[:, :, 3] > 0
        covered &= ~solid_black(rgb)
        if is_empty(covered):
            return None
        corner = columns[0] * size - EDGE, EDGE - rows[0] * size
        return GeoImage(rgb, CRS, (step, 0.0, corner[0], 0.0, -step, corner[1]), covered)

    def _tile(self, level: int, row: int, column: int) -> np.ndarray | None:
        """One tile as OpenCV reads it. None where the map has none. A tile that could not be
        had is SourceDown, so a photo never has a hole that is not there."""
        data = self.get(self.name, f"{self.url}/tile/{level}/{row}/{column}", TIMEOUT_S)
        if data is None:
            return None
        picture = None
        if data:
            picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        if picture is None or picture.ndim != 3 or picture.shape[:2] != (SIDE, SIDE):
            raise SourceDown(self.name)
        return picture
