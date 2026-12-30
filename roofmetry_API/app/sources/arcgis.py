"""Photos from map servers of the ArcGIS ImageServer kind, which most states use.

Written from https://developers.arcgis.com/rest/services-reference/enterprise/image-service/
A state is one ImageServerSource with its layers; see app/sources/states.py.
"""

import json
import math
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date

import cv2
import numpy as np
from pyproj import CRS, Transformer

from app.grid import GeoImage, Grid
from app.sources import http
from app.sources.base import PhotoFound, PhotoSource, SourceDown

LIST_TIMEOUT_S = 25.0
PHOTO_TIMEOUT_S = 90.0
MAX_SIDE_PX = 8000
INFRARED_M = 0.30  # leaves need no fine detail
BLACK = 2  # JPEG makes pure black a little uneven
MARGIN_PX = 4  # around the grid, so its edge is not cut

_YEARS = re.compile(r"(?<!\d)(20\d\d)(?:-(20\d\d))?(?!\d)")
_CENTIMETRES = re.compile(r"(?<!\d)(\d{1,2})cm")


@dataclass(frozen=True)
class Layer:
    """One image service. Give `taken` when it says nothing about dates itself;
    otherwise its catalogue is read, whose entries carry the year in their name."""

    path: str
    crs: str
    pixel_m: float
    label: str
    taken: tuple[date, date] | None = None
    infrared: bool = False  # the fourth band is near-infrared


def whole_years(first: int, last: int | None = None) -> tuple[date, date]:
    return date(first, 1, 1), date(last or first, 12, 31)


def box_around(grid: Grid, crs: str, margin: float = 0.0) -> tuple[float, float, float, float]:
    """The box (left, bottom, right, top) in `crs` that covers the whole grid."""
    to_map = Transformer.from_crs(grid.crs, crs, always_xy=True)
    x = np.linspace(0, grid.width_px, 5)
    y = np.linspace(0, grid.height_px, 5)
    left, right, bottom, top = [], [], [], []
    for px, py in ((x, 0 * x), (x, 0 * x + grid.height_px), (0 * y, y), (0 * y + grid.width_px, y)):
        mx, my = to_map.transform(*grid.pixel_to_metres(px, py))
        left.append(min(mx))
        right.append(max(mx))
        bottom.append(min(my))
        top.append(max(my))
    # Plain numbers: numpy's own would be written into the question as "np.float64(...)".
    return (
        float(min(left)) - margin,
        float(min(bottom)) - margin,
        float(max(right)) + margin,
        float(max(top)) + margin,
    )


def units_per_metre(grid: Grid, crs: str) -> float:
    """How many units of `crs` one true metre is at this place (feet, or the stretched
    metres of Web Mercator)."""
    to_map = Transformer.from_crs(grid.crs, crs, always_xy=True)
    x, y = to_map.transform([0.0, 1.0], [0.0, 0.0])
    return math.hypot(x[1] - x[0], y[1] - y[0])


def solid_black(rgb: np.ndarray) -> np.ndarray:
    """Where a picture is plain black over a wide area: no photo there. Deep shadow has
    some grain, and thin dark lines are real."""
    black = (rgb.max(axis=2) <= BLACK).astype(np.uint8)
    return cv2.morphologyEx(black, cv2.MORPH_OPEN, np.ones((25, 25), np.uint8)) > 0


def is_empty(covered: np.ndarray) -> bool:
    """True when less than half of the middle of the picture is covered."""
    h, w = covered.shape
    return bool(covered[h // 4 : h - h // 4, w // 4 : w - w // 4].mean() < 0.5)


def repeated(rgb: np.ndarray) -> int:
    """How many pixels in a row show one pixel of the original photo (1: it is as fine as
    the picture). Counted from neighbours that are exactly equal."""
    a = rgb.astype(np.int16)
    along = [np.abs(np.diff(a, axis=axis)).sum(axis=2) > 0 for axis in (0, 1)]
    changes = min(float(x.mean()) for x in along)
    # Rounded down, unless it is very near: rather keep a little too much than lose detail.
    return max(1, int(1 / max(changes, 0.25) + 0.25))


@dataclass
class ImageServerSource(PhotoSource):
    root: str = ""  # the address in front of every layer's path
    layers: tuple[Layer, ...] = ()
    # The detail differs by place and the service does not say it: ask for the finest, as
    # original pixels, and see how fine they are.
    find_detail: bool = False
    get: Callable[..., tuple[bytes, str]] = field(default=http.get, repr=False)

    # --- which photos are there ---------------------------------------------------------

    def list_photos(self, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        with ThreadPoolExecutor(max(1, len(self.layers))) as pool:
            listed = pool.map(lambda i: self._in_layer(i, lon, lat), range(len(self.layers)))
            return [photo for photos in listed for photo in photos]

    def _in_layer(self, number: int, lon: float, lat: float) -> list[PhotoFound]:
        layer = self.layers[number]
        if layer.taken is not None:
            # Whether it covers this very place shows when it is fetched.
            return [self._found(number, "", layer.taken, layer.pixel_m)]
        place = {"x": lon, "y": lat, "spatialReference": {"wkid": 4326}}
        params = {
            "where": "1=1",
            "geometry": json.dumps(place),
            "geometryType": "esriGeometryPoint",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "OBJECTID,Name,Category",
            "returnGeometry": "false",
            "f": "json",
        }
        url = f"{self.root}/{layer.path}/ImageServer/query"
        data, _ = self.get(self.name, url, params, LIST_TIMEOUT_S)
        try:
            rows = [f["attributes"] for f in json.loads(data)["features"]]
            # Category 1 is a photo; others are shrunken copies for zooming out.
            photos = [(int(r["OBJECTID"]), str(r["Name"])) for r in rows if r["Category"] == 1]
        except (ValueError, KeyError, TypeError):
            raise SourceDown(self.name) from None
        by_time: dict[tuple[date, date], list[tuple[int, str]]] = {}
        for object_id, name in photos:
            years = _YEARS.search(name)
            if years is None:
                continue  # not a photo with a known age
            first, last = int(years[1]), int(years[2] or years[1])
            by_time.setdefault(whole_years(first, last), []).append((object_id, name))
        found = []
        for taken, entries in by_time.items():
            # Several years at one place: ask for exactly this one. A single year is asked
            # without a choice, so neighbouring tiles are joined.
            ids = ",".join(str(i) for i, _ in entries) if len(by_time) > 1 else ""
            size = _CENTIMETRES.search(entries[0][1])
            pixel = int(size[1]) / 100 if size else layer.pixel_m
            found.append(self._found(number, ids, taken, pixel))
        return found

    def _found(self, number: int, ids: str, taken: tuple[date, date], pixel_m: float) -> PhotoFound:
        years = str(taken[1].year)
        if taken[1].year - taken[0].year > 0 and taken[0].month == 1:
            years = f"{taken[0].year}-{taken[1].year}"
        label = f"{self.layers[number].label} {years}"
        return PhotoFound(self.name, f"{number}:{ids}", *taken, label=label, pixel_m=pixel_m)

    # --- one photo ----------------------------------------------------------------------

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage | None:
        number, _, ids = found.ref.partition(":")
        layer = self.layers[int(number)]
        # As fine as the original, or as the grid when that is coarser.
        step = max(found.pixel_m, grid.m_per_px) * units_per_metre(grid, layer.crs)
        left, bottom, right, top = box_around(grid, layer.crs, MARGIN_PX * step)
        step = max(step, (right - left) / MAX_SIDE_PX, (top - bottom) / MAX_SIDE_PX)
        width, height = math.ceil((right - left) / step), math.ceil((top - bottom) / step)
        box = (left, top - height * step, left + width * step, top)  # exactly square pixels
        picture = self._export(layer, ids, box, width, height, "0,1,2")
        if picture.ndim != 3:
            raise SourceDown(self.name)
        # No photo is see-through, or plain black (some of Vermont's years).
        covered = ~solid_black(picture[:, :, :3])
        if picture.shape[2] == 4:
            covered &= picture[:, :, 3] > 0
        if is_empty(covered):
            return None
        rgb = cv2.cvtColor(picture[:, :, :3], cv2.COLOR_BGR2RGB)
        times = repeated(rgb) if self.find_detail else 1
        if times > 1:  # the original is coarser: do not claim more than it has
            size = math.ceil(width / times), math.ceil(height / times)
            full = cv2.copyMakeBorder(
                rgb, 0, size[1] * times - height, 0, size[0] * times - width, cv2.BORDER_REPLICATE
            )
            rgb = cv2.resize(full, size, interpolation=cv2.INTER_AREA)
            covered = (
                cv2.resize(covered.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST) > 0
            )
            step *= times
        return GeoImage(rgb, layer.crs, (step, 0.0, left, 0.0, -step, top), covered)

    def infrared(self, found: PhotoFound, grid: Grid, photo: GeoImage) -> np.ndarray | None:
        number, _, ids = found.ref.partition(":")
        layer = self.layers[int(number)]
        if not layer.infrared:
            return None
        height, width = photo.pixels.shape[:2]
        step, _, left, _, _, top = photo.transform
        # Each pixel asked for covers a block of the photo's pixels, so they stay square.
        block = max(1, round(INFRARED_M / photo.ground_m_per_px(grid)))
        small = math.ceil(width / block), math.ceil(height / block)
        box = (
            left,
            top - small[1] * block * step,
            left + small[0] * block * step,
            top,
        )
        try:
            band = self._export(layer, ids, box, *small, "3")
        except SourceDown:
            return None
        if band.ndim == 3:
            band = band[:, :, 0]
        full = (small[0] * block, small[1] * block)
        return cv2.resize(band, full, interpolation=cv2.INTER_LINEAR)[:height, :width]

    def _export(
        self,
        layer: Layer,
        ids: str,
        box: tuple[float, float, float, float],
        width: int,
        height: int,
        bands: str,
    ) -> np.ndarray:
        """One picture of a box, as OpenCV reads it (blue, green, red, see-through)."""
        wkid = str(CRS.from_user_input(layer.crs).to_epsg())
        params = {
            "bbox": ",".join(repr(v) for v in box),
            "bboxSR": wkid,
            "imageSR": wkid,
            "size": f"{width},{height}",
            "bandIds": bands,
            "interpolation": "RSP_NearestNeighbor"
            if self.find_detail
            else "RSP_BilinearInterpolation",
            # A PNG with see-through pixels where there is no photo.
            "format": "png32" if self.find_detail else "jpgpng",
            "compressionQuality": "95",
            "f": "image",
        }
        if ids:
            rasters = [int(i) for i in ids.split(",")]
            rule = {"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": rasters}
            params["mosaicRule"] = json.dumps(rule)
        url = f"{self.root}/{layer.path}/ImageServer/exportImage"
        data, _ = self.get(self.name, url, params, PHOTO_TIMEOUT_S)
        picture = None
        if data:
            picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        if picture is None or picture.shape[:2] != (height, width):
            raise SourceDown(self.name)  # an error page, or not what was asked for
        return picture
