"""Photos from ArcGIS image servers. Most states publish theirs this way.

A new state or county of this kind is one `ArcGISPhotos(...)` entry with its layers.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date

import cv2
import numpy as np
from pyproj import Transformer
from shapely.geometry import Point, Polygon

from app.grid import GeoImage, Grid
from app.sources import web
from app.sources.base import NoPhotoHere, PhotoFound, PhotoSource, SourceDown

AT_ONCE = 4  # layers of one source asked at the same time
YEAR = re.compile(r"(?<!\d)(20\d\d)(?:-(20\d\d))?(?!\d)")


@dataclass(frozen=True)
class Layer:
    """One image service."""

    url: str  # ends in /ImageServer
    captured_from: date  # used when the catalog does not say the year
    captured_to: date
    crs: str = ""  # "" = ask the service
    pixel: float = 0.0  # in units of the projection, which may be feet; 0 = ask
    catalog: bool | None = True  # can list its single photos; None = ask
    dated_names: bool = False  # the catalog's names hold the year


def window(grid: Grid, crs: str, pixel: float) -> tuple[float, float, int, int, float]:
    """The part of a map projection the grid needs: left, top, columns, rows and pixel
    size. For a very large building the pixel is no finer than the grid itself."""
    to_crs = Transformer.from_crs(grid.crs, crs, always_xy=True)
    across = np.linspace(0, grid.width_px, 9)
    down = np.linspace(0, grid.height_px, 9)
    east, north = grid.pixel_to_metres(*np.meshgrid(across, down))
    x, y = to_crs.transform(east, north)
    units_per_px = (x[4, 8] - x[4, 0]) / grid.width_px
    pixel = max(pixel, float(abs(units_per_px)))
    margin = 2  # pixels, so that the grid's rim can be interpolated
    left = (np.floor(x.min() / pixel) - margin) * pixel
    top = (np.ceil(y.max() / pixel) + margin) * pixel
    cols = int(np.ceil((x.max() - left) / pixel)) + margin
    rows = int(np.ceil((top - y.min()) / pixel)) + margin
    return float(left), float(top), cols, rows, pixel


def check_centre(seen: np.ndarray, geo: GeoImage, grid: Grid) -> None:
    """Raise NoPhotoHere when the photo has no pixels at the middle of the building."""
    to_photo = Transformer.from_crs(grid.crs, geo.crs, always_xy=True)
    x, y = to_photo.transform(0.0, 0.0)
    pixel_x, _, left, _, pixel_y, top = geo.transform
    col, row = int((x - left) / pixel_x), int((y - top) / pixel_y)
    if not seen[max(row - 1, 0) : row + 2, max(col - 1, 0) : col + 2].any():
        raise NoPhotoHere


@dataclass
class ArcGISPhotos(PhotoSource):
    layers: tuple[Layer, ...] = ()
    _asked: dict[str, Layer] = field(default_factory=dict, repr=False)

    def list_photos(self, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        found: list[PhotoFound] = []
        down = 0

        def ask(layer: Layer) -> list[PhotoFound] | None:
            try:
                return self._list_layer(layer, lon, lat, grid)
            except SourceDown:
                return None

        with ThreadPoolExecutor(AT_ONCE) as pool:
            for start in range(0, len(self.layers), AT_ONCE):
                answers = list(pool.map(ask, self.layers[start : start + AT_ONCE]))
                down += sum(a is None for a in answers)
                found += [photo for a in answers if a for photo in a]
                if start == 0 and all(a is None for a in answers):
                    break  # the whole server is down; do not wait for every year
        if down:
            raise SourceDown(self.name, found)
        return found

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage:
        ref = json.loads(found.ref)
        layer = self._facts(next(la for la in self.layers if la.url == ref["url"]))
        left, top, cols, rows, pixel = window(grid, layer.crs, ref["pixel"] or layer.pixel)
        wkid = layer.crs.split(":")[1]
        params = {
            "bbox": f"{left!r},{top - rows * pixel!r},{left + cols * pixel!r},{top!r}",
            "bboxSR": wkid,
            "imageSR": wkid,
            "size": f"{cols},{rows}",
            "format": "png32",  # places without a photo come back transparent
            "bandIds": "0,1,2",
            "interpolation": "RSP_BilinearInterpolation",
            "f": "image",
        }
        if ref["ids"]:
            # Only the photos of this year, never a mix with what lies on top of them.
            params["mosaicRule"] = json.dumps(
                {"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": ref["ids"]}
            )
        try:
            data = web.get(f"{layer.url}/exportImage", params)
        except web.NotThere:
            raise SourceDown(self.name) from None
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        if image is None or image.shape != (rows, cols, 4) or image.dtype != np.uint8:
            raise SourceDown(self.name)  # an error message instead of a picture
        geo = GeoImage(
            cv2.cvtColor(image, cv2.COLOR_BGRA2RGB), layer.crs, (pixel, 0.0, left, 0.0, -pixel, top)
        )
        check_centre(image[..., 3] > 0, geo, grid)
        return geo

    def _facts(self, layer: Layer) -> Layer:
        """The layer with its projection and pixel size, asked from the service once."""
        if layer.crs and layer.pixel and layer.catalog is not None:
            return layer
        if layer.url not in self._asked:
            info = web.get_json(layer.url, {})
            try:
                sr = info["spatialReference"]
                self._asked[layer.url] = replace(
                    layer,
                    crs=f"EPSG:{sr.get('latestWkid') or sr['wkid']}",
                    pixel=float(info["pixelSizeX"]),
                    catalog="Catalog" in info.get("capabilities", ""),
                )
            except (KeyError, TypeError, ValueError):
                raise SourceDown(self.name) from None
        return self._asked[layer.url]

    def _list_layer(self, layer: Layer, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        layer = self._facts(layer)
        if not layer.catalog:
            # It cannot say whether it covers the place; `fetch` finds out.
            return [self._photo(layer, layer.captured_from, layer.captured_to, [], layer.pixel)]
        lons, lats = grid.to_lonlat(
            np.array([0, grid.width_px, grid.width_px, 0]),
            np.array([0, 0, grid.height_px, grid.height_px]),
        )
        box = {
            "xmin": min(lons),
            "ymin": min(lats),
            "xmax": max(lons),
            "ymax": max(lats),
            "spatialReference": {"wkid": 4326},
        }
        answer = web.get_json(
            f"{layer.url}/query",
            {
                "geometry": json.dumps(box),
                "geometryType": "esriGeometryEnvelope",
                "inSR": 4326,
                "outSR": 4326,
                "spatialRel": "esriSpatialRelIntersects",
                "where": "Category=1",  # real photos, not the small overview pictures
                "outFields": "OBJECTID,Name,LowPS",
                "returnGeometry": "true",
            },
        )
        if "features" not in answer:
            raise SourceDown(self.name)
        # One photo per flight: all its tiles that touch the grid, if one of them holds
        # the middle of the building.
        flights: dict[tuple[date, date], list[dict]] = {}
        for feature in answer["features"]:
            when = (layer.captured_from, layer.captured_to)
            if layer.dated_names and (m := YEAR.search(feature["attributes"]["Name"])):
                when = (date(int(m[1]), 1, 1), date(int(m[2] or m[1]), 12, 31))
            flights.setdefault(when, []).append(feature)
        out = []
        middle = Point(grid.lon0, grid.lat0)
        for (start, end), tiles in flights.items():
            if not any(covers(tile, middle) for tile in tiles):
                continue
            sizes = [tile["attributes"].get("LowPS") or 0 for tile in tiles]
            ids = sorted(tile["attributes"]["OBJECTID"] for tile in tiles)
            out.append(self._photo(layer, start, end, ids, max(sizes) or layer.pixel))
        return out

    def _photo(self, layer: Layer, start: date, end: date, ids: list, pixel: float) -> PhotoFound:
        # Flights of one season (autumn to summer) carry the year they end in.
        one_season = (end - start).days < 500
        years = str(end.year) if one_season else f"{start.year}-{end.year}"
        return PhotoFound(
            source=self.name,
            ref=json.dumps({"url": layer.url, "ids": ids, "pixel": pixel}),
            captured_from=start,
            captured_to=min(end, date.today()),
            label=f"{self.name} {years}",
        )


def covers(feature: dict, middle: Point) -> bool:
    rings = (feature.get("geometry") or {}).get("rings") or []
    return any(Polygon(ring).covers(middle) for ring in rings if len(ring) >= 4)
