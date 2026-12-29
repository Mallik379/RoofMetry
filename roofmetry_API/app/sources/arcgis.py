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


def is_empty(covered: np.ndarray) -> bool:
    """True when less than half of the middle of the picture is covered."""
    h, w = covered.shape
    return bool(covered[h // 4 : h - h // 4, w // 4 : w - w // 4].mean() < 0.5)


@dataclass
class ImageServerSource(PhotoSource):
    root: str = ""  # the address in front of every layer's path
    layers: tuple[Layer, ...] = ()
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
        right, bottom = left + width * step, top - height * step  # exactly square pixels
        wkid = str(CRS.from_user_input(layer.crs).to_epsg())
        params = {
            "bbox": f"{left!r},{bottom!r},{right!r},{top!r}",
            "bboxSR": wkid,
            "imageSR": wkid,
            "size": f"{width},{height}",
            "bandIds": "0,1,2",
            "interpolation": "RSP_BilinearInterpolation",
            "format": "jpgpng",  # a PNG with see-through pixels where there is no photo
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
        if picture is None or picture.ndim != 3 or picture.shape[:2] != (height, width):
            raise SourceDown(self.name)  # an error page, or not what was asked for
        # No photo is see-through, or plain black (some of Vermont's years). Even deep
        # shadow is not pure black over half a picture.
        covered = picture[:, :, :3].max(axis=2) > BLACK
        if picture.shape[2] == 4:
            covered &= picture[:, :, 3] > 0
        if is_empty(covered):
            return None
        rgb = cv2.cvtColor(picture[:, :, :3], cv2.COLOR_BGR2RGB)
        return GeoImage(rgb, layer.crs, (step, 0.0, left, 0.0, -step, top))
