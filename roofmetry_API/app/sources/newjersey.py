"""New Jersey: photos as large files on public storage, one per tile.

Written from https://www.nj.gov/njgin/edata/imagery/. The state's tile grids say which
files cover a place. A file can be read in parts, so only the area around the building is
downloaded.
"""

import io
import json
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import rasterio
from rasterio.abc import MultiByteRangeResourceContainer
from rasterio.enums import Resampling
from rasterio.errors import RasterioError
from rasterio.windows import Window

from app.grid import GeoImage, Grid
from app.sources import http
from app.sources.arcgis import (
    box_around,
    is_empty,
    solid_black,
    units_per_metre,
    whole_years,
)
from app.sources.base import PhotoFound, PhotoSource, SourceDown

CRS_FEET = "EPSG:3424"  # New Jersey State Plane, US survey feet
GRIDS = "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services"
FILES = "https://njogis-imagery.s3.us-west-2.amazonaws.com"
FOOT = 1200 / 3937  # US survey foot in metres
TIMEOUT_S = 30.0
CHUNK = 1 << 18
AT_ONCE = 8  # pieces of a file fetched side by side


@dataclass(frozen=True)
class Tiles:
    grid: str  # the state's map of tile names
    field: str  # where that map keeps the name
    pixel_m: float
    years: tuple[int, ...]


TILES = (
    Tiles("NJ_Statewide_Ortho_Grid_2025_6in_AWS", "Tile_Name_", 0.5 * FOOT, (2025,)),
    Tiles("grid2007d", "TILE_NO", FOOT, (2020, 2015, 2012, 2007)),
)


class _RemoteFile(io.RawIOBase):
    """A file on the web that is read in parts, through our own checked connection."""

    def __init__(self, source: str, url: str, get_part: Callable[..., tuple[bytes, int]]) -> None:
        self._ask = lambda start, length: get_part(source, url, start, length, TIMEOUT_S)
        self._at = 0
        first, self.size = self._ask(0, CHUNK)
        self._parts = [(0, first)]
        self.failed: SourceDown | None = None

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = 0) -> int:
        self._at = offset + (0, self._at, self.size)[whence]
        return self._at

    def read(self, length: int = -1) -> bytes:
        rest = max(0, self.size - self._at)
        length = rest if length < 0 else min(length, rest)
        if length == 0:
            return b""
        data = b""
        for start, part in self._parts:
            if start <= self._at and self._at + length <= start + len(part):
                data = part[self._at - start : self._at - start + length]
                break
        else:
            try:
                part, _ = self._ask(self._at, max(length, CHUNK))
            except SourceDown as error:
                self.failed = error  # the picture library hides errors: keep it
                return b""
            self._parts.append((self._at, part))
            data = part[:length]
        self._at += len(data)
        return data

    def get_byte_ranges(self, offsets: list[int], sizes: list[int]) -> list[bytes]:
        """Several pieces at once. After a lost connection the pieces are blank, and
        `failed` says that the picture must not be used."""

        def piece(offset: int, size: int) -> bytes:
            try:
                data, _ = self._ask(offset, size)
            except SourceDown as error:
                self.failed = error
                return bytes(size)
            if len(data) != size:
                self.failed = SourceDown("the file ended early")
                return bytes(size)
            return data

        with ThreadPoolExecutor(AT_ONCE) as pool:
            return list(pool.map(piece, offsets, sizes))


class _OneFile(MultiByteRangeResourceContainer):
    """Shows one remote file to rasterio, under the name `name`."""

    name = "tile.tif"

    def __init__(self, file: _RemoteFile) -> None:
        self.file = file

    def open(self, path, mode="rb", **_):
        self.file.seek(0)
        return self.file

    def isfile(self, path) -> bool:
        return str(path).endswith(self.name)

    def isdir(self, path) -> bool:
        return False

    def ls(self, path) -> list[str]:
        return []

    def mtime(self, path) -> int:
        return 0

    def size(self, path) -> int:
        return self.file.size

    def rm(self, path) -> None:
        raise OSError("read only")


@dataclass
class NewJersey(PhotoSource):
    name: str = "njogis-ortho"
    area: str = "New Jersey"
    pixel_m: float = 0.5 * FOOT
    licence: str = "Free, also for paid products"
    attribution: str = "New Jersey Office of Information Technology, Office of GIS (NJOGIS)"
    bounds: tuple[float, float, float, float] = (-75.6, 38.85, -73.85, 41.4)
    get: Callable[..., tuple[bytes, str]] = field(default=http.get, repr=False)
    get_part: Callable[..., tuple[bytes, int]] = field(default=http.get_part, repr=False)

    def list_photos(self, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        found = []
        for tiles in TILES:
            names = self._tile_names(tiles, grid)
            if not names:
                continue
            found += [
                PhotoFound(
                    self.name,
                    f"{year}:{','.join(names)}",
                    *whole_years(year),
                    label=f"New Jersey {year}",
                    pixel_m=tiles.pixel_m,
                )
                for year in tiles.years
            ]
        return found

    def _tile_names(self, tiles: Tiles, grid: Grid) -> list[str]:
        """Every tile the grid touches: a building may stand on the border of two."""
        params = {
            "where": "1=1",
            "geometry": ",".join(repr(v) for v in box_around(grid, CRS_FEET)),
            "geometryType": "esriGeometryEnvelope",
            "inSR": CRS_FEET.removeprefix("EPSG:"),
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": tiles.field,
            "returnGeometry": "false",
            "f": "json",
        }
        url = f"{GRIDS}/{tiles.grid}/FeatureServer/0/query"
        data, _ = self.get(self.name, url, params, TIMEOUT_S)
        try:
            names = {f["attributes"][tiles.field] for f in json.loads(data)["features"]}
        except (ValueError, KeyError, TypeError):
            raise SourceDown(self.name) from None
        return sorted(n for n in names if isinstance(n, str) and n.replace("_", "").isalnum())

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage | None:
        year, _, names = found.ref.partition(":")
        unit = units_per_metre(grid, CRS_FEET)
        native = round(found.pixel_m / FOOT, 6)  # feet
        # Whole multiples of the original pixel, so tiles fit together exactly.
        step = native * max(1, math.floor(grid.m_per_px * unit / native))
        left, bottom, right, top = box_around(grid, CRS_FEET, 4 * step)
        left, top = math.floor(left / step) * step, math.ceil(top / step) * step
        width, height = math.ceil((right - left) / step), math.ceil((top - bottom) / step)
        canvas = np.zeros((height, width, 3), np.uint8)
        infrared = np.zeros((height, width), np.uint8)
        covered = np.zeros((height, width), bool)
        for name in names.split(","):
            url = f"{FILES}/{year}/cog/{name}.tif"
            self._draw_tile(url, canvas, infrared, covered, left, top, step)
        covered &= ~solid_black(canvas)
        if is_empty(covered):
            return None
        return GeoImage(canvas, CRS_FEET, (step, 0.0, left, 0.0, -step, top), covered, infrared)

    def _draw_tile(self, url, canvas, infrared, covered, left, top, step) -> None:
        file = _RemoteFile(self.name, url, self.get_part)
        try:
            with (
                rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"),
                rasterio.open(_OneFile.name, opener=_OneFile(file)) as tile,
            ):
                # The part of the canvas this tile covers, in canvas pixels.
                b = tile.bounds
                c0 = max(0, math.ceil((b.left - left) / step - 1e-6))
                c1 = min(canvas.shape[1], math.floor((b.right - left) / step + 1e-6))
                r0 = max(0, math.ceil((top - b.top) / step - 1e-6))
                r1 = min(canvas.shape[0], math.floor((top - b.bottom) / step + 1e-6))
                if c0 >= c1 or r0 >= r1:
                    return
                size = tile.res[0]
                window = Window(
                    (left + c0 * step - b.left) / size,
                    (b.top - (top - r0 * step)) / size,
                    (c1 - c0) * step / size,
                    (r1 - r0) * step / size,
                )
                pixels = tile.read(
                    [1, 2, 3, 4],  # red, green, blue, near-infrared
                    window=window,
                    out_shape=(4, r1 - r0, c1 - c0),
                    resampling=Resampling.average,
                )
        except RasterioError:
            raise SourceDown(self.name) from None
        if file.failed is not None:  # half a picture is not a picture
            raise file.failed
        if pixels.dtype == np.uint16:  # these files use the whole 16-bit range
            pixels = (pixels // 257).astype(np.uint8)
        elif pixels.dtype != np.uint8:
            raise SourceDown(self.name)
        pixels = np.moveaxis(pixels, 0, 2)
        canvas[r0:r1, c0:c1] = pixels[:, :, :3]
        infrared[r0:r1, c0:c1] = pixels[:, :, 3]
        covered[r0:r1, c0:c1] = True
