"""Free laser heights (API-13): Kentucky's own surveys, and USGS 3DEP for the country.

Written from the published descriptions of the formats: COPC (https://copc.io) and Entwine
Point Tiles (https://entwine.io). Both keep the points in blocks, each a cube of space, so
only the blocks around one building are read.
"""

import io
import json
import math
import re
import struct
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import laspy
import lazrs
import numpy as np
from pyproj import CRS, Transformer
from shapely import from_geojson
from shapely import points as as_points

from app.grid import Grid
from app.heights.gps import flown
from app.sources import http
from app.sources.base import SourceDown

AT_ONCE = 8
TIMEOUT_S = 40.0
MOST_BYTES = 150_000_000


@dataclass(frozen=True)
class Survey:
    """One flight that covers a place."""

    provider: str  # stored with the result, such as "kyfromabove-lidar-p3"
    refs: tuple[str, ...]  # what the source needs to read it
    flown: tuple[date, date] | None = None  # when the file times do not say
    order: int = 0  # the year if known, to try the newest first
    names_unit: bool = False  # the file is expected to name its height unit


@dataclass(frozen=True)
class Heights:
    """Points in metres on the grid. `z_unit_m` is metres per unit of z, or None when the
    survey does not say: z is then still as it was in the file."""

    xyz: np.ndarray
    kind: np.ndarray
    last: np.ndarray
    captured: tuple[date, date] | None
    z_unit_m: float | None


@dataclass
class HeightSource:
    name: str = ""
    area: str = ""
    licence: str = ""
    attribution: str = ""
    bounds: tuple[float, float, float, float] = (-180.0, -90.0, 180.0, 90.0)
    offers: tuple[str, ...] = ("heights",)
    get: Callable = field(default=http.get, repr=False)
    get_part: Callable = field(default=http.get_part, repr=False)

    def covers(self, lon: float, lat: float) -> bool:
        west, south, east, north = self.bounds
        return west <= lon <= east and south <= lat <= north

    def list_surveys(self, lon: float, lat: float) -> list[Survey]:
        raise NotImplementedError

    def fetch(self, survey: Survey, grid: Grid, today: date) -> Heights | None:
        """The points around the building. None when the survey has none there."""
        raise NotImplementedError

    def _json(self, url: str, params: dict[str, str] | None = None) -> dict:
        data, _ = self.get(self.name, url, params or {}, TIMEOUT_S)
        try:
            answer = json.loads(data)
        except ValueError:
            raise SourceDown(self.name) from None
        if not isinstance(answer, dict) or "error" in answer:
            raise SourceDown(self.name)
        return answer


def reach(grid: Grid) -> tuple[float, float]:
    """Half the width and height, in metres, of the area that is read. The grid already
    goes 12 m past the building."""
    return grid.width_px * grid.m_per_px / 2, grid.height_px * grid.m_per_px / 2


def box_in(grid: Grid, crs) -> tuple[float, float, float, float]:
    half_w, half_h = reach(grid)
    to_file = Transformer.from_crs(grid.crs, crs, always_xy=True)
    t = np.linspace(-1, 1, 9)
    east = np.concatenate([t, t, np.full(9, -1), np.full(9, 1)]) * half_w
    north = np.concatenate([np.full(9, -1), np.full(9, 1), t, t]) * half_h
    x, y = to_file.transform(east, north)
    return float(min(x)), float(min(y)), float(max(x)), float(max(y))


def _on_grid(xyz, kind, last, gps, crs, grid: Grid):
    """Keep what lies on the grid's area, in the grid's metres."""
    to_grid = Transformer.from_crs(crs, grid.crs, always_xy=True)
    east, north = to_grid.transform(xyz[:, 0], xyz[:, 1])
    half_w, half_h = reach(grid)
    keep = (np.abs(east) <= half_w) & (np.abs(north) <= half_h)
    return np.column_stack([east, north, xyz[:, 2]])[keep], kind[keep], last[keep], gps[keep]


# --- Kentucky -----------------------------------------------------------------------------

KY_INDEX = (
    "https://kygisserver.ky.gov/arcgis/rest/services/WGS84WM_Services/"
    "KY_Data_Tiles_PointCloud_WGS84WM/MapServer/0/query"
)
KY_FEET = "EPSG:3089"
HEADER_BYTES = 65_536


@dataclass
class KyFromAbove(HeightSource):
    """The state's tiles, 5,000 by 5,000 feet. Phase 1 (about 2010) is left out: with
    about one point per square metre it cannot show a pitch."""

    name: str = "kyfromabove-lidar"
    area: str = "Kentucky"
    licence: str = "Kentucky open data"
    attribution: str = "Commonwealth of Kentucky, KyFromAbove"
    bounds: tuple[float, float, float, float] = (-89.6, 36.49, -81.95, 39.15)

    def list_surveys(self, lon: float, lat: float) -> list[Survey]:
        # A tile also counts when it only touches the building's surroundings.
        d_lat = 40 / 111_000
        d_lon = d_lat / math.cos(math.radians(lat))
        answer = self._json(
            KY_INDEX,
            {
                "f": "json",
                "geometry": f"{lon - d_lon},{lat - d_lat},{lon + d_lon},{lat + d_lat}",
                "geometryType": "esriGeometryEnvelope",
                "inSR": "4326",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": "tilename,phase2_year,phase2_aws_url,phase3_year,phase3_aws_url",
                "returnGeometry": "false",
            },
        )
        rows = [f.get("attributes", {}) for f in answer.get("features", [])]
        surveys = []
        for phase in (3, 2):
            urls = [r.get(f"phase{phase}_aws_url") for r in rows]
            urls = tuple(u for u in urls if u and u.endswith(".copc.laz"))
            years = [str(r.get(f"phase{phase}_year") or "") for r in rows]
            years = [int(y) for y in years if re.fullmatch(r"20\d\d", y)]
            if urls:
                when = (date(min(years), 1, 1), date(max(years), 12, 31)) if years else None
                order = max(years, default=0)
                surveys.append(Survey(f"{self.name}-p{phase}", urls, when, order, phase == 3))
        return surveys

    def fetch(self, survey: Survey, grid: Grid, today: date) -> Heights | None:
        parts, units = [], set()
        for url in survey.refs:
            part, unit = self._read(url, grid)
            if part is not None:
                parts.append(part)
                units.add(unit)
        if not parts:
            return None
        xyz, kind, last, gps = (np.concatenate(v) for v in zip(*parts, strict=True))
        if len(xyz) == 0:
            return None
        unit = units.pop() if len(units) == 1 else None
        if unit is not None:
            xyz[:, 2] *= unit
        return Heights(xyz, kind, last, flown(gps, today) or survey.flown, unit)

    def _part(self, url: str, start: int, length: int) -> bytes:
        data, _ = self.get_part(self.name, url, start, length, TIMEOUT_S)
        return data

    def _read(self, url: str, grid: Grid):
        """The points of one COPC file that lie on the grid, and its height unit."""
        head = self._part(url, 0, HEADER_BYTES)
        try:
            if head[:4] != b"LASF" or head[377:381] != b"copc":
                raise ValueError("not a COPC file")
            header = laspy.LasHeader.read_from(io.BytesIO(head))
            laszip = header.vlrs.get("LasZipVlr")[0].record_data
            info = struct.unpack("<5d2Q2d", head[429 : 429 + 72])
            width = header.point_format.size
            kind_of = header.point_format.id
            crs, unit = _projection(header)
        except (ValueError, IndexError, struct.error, laspy.LaspyException):
            raise SourceDown(self.name) from None
        if kind_of not in (6, 7, 8):
            raise SourceDown(self.name)
        box = box_in(grid, crs or KY_FEET)
        blocks = self._blocks(url, info, box)
        if not blocks:
            return None, unit
        if sum(size for _, size, _ in blocks) > MOST_BYTES:
            raise SourceDown(self.name)

        def decode(block):
            offset, size, count = block
            data = self._part(url, offset, size)
            if len(data) != size:
                raise SourceDown(self.name)
            out = np.zeros(count * width, np.uint8)
            try:
                lazrs.decompress_points_with_chunk_table(data, laszip, out, [(count, size)])
            except lazrs.LazrsError:
                raise SourceDown(self.name) from None
            return out.reshape(count, width)

        with ThreadPoolExecutor(AT_ONCE) as pool:
            raw = np.concatenate(list(pool.map(decode, blocks)))
        xyz = raw[:, :12].copy().view("<i4").astype(float) * header.scales + header.offsets
        echo, echoes = raw[:, 14] & 15, raw[:, 14] >> 4
        gps = raw[:, 22:30].copy().view("<f8").ravel()
        return _on_grid(xyz, raw[:, 16], echo >= echoes, gps, crs or KY_FEET, grid), unit

    def _blocks(self, url: str, info, box) -> list[tuple[int, int, int]]:
        """Position, size and number of points of every block that touches the box."""
        x, y, _, half, _, page_at, page_size, *_ = info
        west, south, east, north = box
        pages, blocks = [(page_at, page_size)], []
        while pages:
            at, size = pages.pop()
            page = self._part(url, at, size)
            for level, i, j, _, offset, length, count in struct.iter_unpack(
                "<4iQ2i", page[: len(page) // 32 * 32]
            ):
                side = 2 * half / 2**level
                left, low = x - half + i * side, y - half + j * side
                if left > east or left + side < west or low > north or low + side < south:
                    continue
                if count == -1:
                    pages.append((offset, length))
                elif count > 0:
                    blocks.append((offset, length, count))
        return blocks


def _projection(header) -> tuple[CRS | None, float | None]:
    """The file's map projection, and metres per unit of height when it says so."""
    text = next((v.string for v in header.vlrs if v.record_id == 2112 and hasattr(v, "string")), "")
    if not text:
        return None, None
    crs = CRS.from_wkt(text.strip("\0 "))
    level, unit = crs, None
    for part in crs.sub_crs_list:
        if part.is_vertical:
            unit = part.axis_info[0].unit_conversion_factor
        else:
            level = part
    return level, unit


# --- USGS 3DEP ------------------------------------------------------------------------------

AREAS_URL = "https://raw.githubusercontent.com/hobu/usgs-lidar/master/boundaries/resources.geojson"
AREAS_DAYS = 30
EPT_CRS = "EPSG:3857"
MOST_SURVEYS = 3


@dataclass
class Usgs3dep(HeightSource):
    """Hundreds of surveys, each one tree of small files. The list of areas (9 MB) is kept
    for a month."""

    name: str = "usgs-3dep"
    area: str = "Most of the United States"
    licence: str = "Public domain"
    attribution: str = "U.S. Geological Survey, 3D Elevation Program"
    bounds: tuple[float, float, float, float] = (-180.0, -15.0, -64.0, 72.0)
    folder: Path | None = None

    def covers(self, lon: float, lat: float) -> bool:
        # The Aleutian Islands and Guam lie on the other side of the date line.
        return super().covers(lon, lat) or (lon > 143 and 5 < lat < 60)

    def _areas(self) -> list[tuple[str, str, object]]:
        kept = self.folder / "areas.geojson" if self.folder else None
        if kept and kept.exists() and time.time() - kept.stat().st_mtime < AREAS_DAYS * 86400:
            return _parse_areas(kept.read_bytes())
        try:
            data, _ = self.get(self.name, AREAS_URL, {}, TIMEOUT_S)
            areas = _parse_areas(data)
        except (SourceDown, ValueError, KeyError):
            if kept and kept.exists():  # an old list is better than none
                return _parse_areas(kept.read_bytes())
            raise SourceDown(self.name) from None
        if kept:
            kept.parent.mkdir(parents=True, exist_ok=True)
            new = kept.with_suffix(".new")
            new.write_bytes(data)
            new.replace(kept)
        return areas

    def list_surveys(self, lon: float, lat: float) -> list[Survey]:
        place = as_points(lon, lat)
        found = []
        for name, url, area in self._areas():
            if area.intersects(place):
                years = re.findall(r"(?<!\d)20\d\d(?!\d)", name)  # "2015_LAS_2017": flown 2015
                award = re.search(r"_[A-Z](\d\d)$", name)  # "A23"
                year = int(years[0]) if years else 2000 + int(award[1]) if award else 0
                found.append(Survey(f"{self.name}:{name}", (url,), None, year))
        return sorted(found, key=lambda s: -s.order)[:MOST_SURVEYS]

    def fetch(self, survey: Survey, grid: Grid, today: date) -> Heights | None:
        base = survey.refs[0].rsplit("/", 1)[0]
        about = self._json(survey.refs[0])
        try:
            if about["dataType"] != "laszip" or str(about["srs"].get("horizontal")) != "3857":
                raise SourceDown(self.name)
            x0, y0, _, x1, _, _ = about["bounds"]
        except (KeyError, ValueError, AttributeError):
            raise SourceDown(self.name) from None
        box = box_in(grid, EPT_CRS)
        names = self._blocks(base, x0, y0, x1 - x0, box)
        if not names:
            return None

        def read(name):
            data, _ = self.get(self.name, f"{base}/ept-data/{name}.laz", {}, TIMEOUT_S)
            try:
                las = laspy.read(io.BytesIO(data))
                xyz = np.column_stack([las.x, las.y, las.z]).astype(float)
                gps = np.asarray(las.gps_time) if "gps_time" in las.point_format.dimension_names \
                    else np.full(len(xyz), np.nan)  # fmt: skip
                last = np.asarray(las.return_number) >= np.asarray(las.number_of_returns)
                return _on_grid(xyz, np.asarray(las.classification), last, gps, EPT_CRS, grid)
            except (laspy.LaspyException, lazrs.LazrsError, ValueError, OSError):
                raise SourceDown(self.name) from None

        with ThreadPoolExecutor(AT_ONCE) as pool:
            parts = list(pool.map(read, names))
        xyz, kind, last, gps = (np.concatenate(v) for v in zip(*parts, strict=True))
        if len(xyz) == 0:
            return None
        return Heights(xyz, kind, last, flown(gps, today), None)

    def _blocks(self, base: str, x0: float, y0: float, width: float, box) -> list[str]:
        west, south, east, north = box
        tree = self._json(f"{base}/ept-hierarchy/0-0-0-0.json")
        waiting, names = [(0, 0, 0, 0)], []
        while waiting:
            level, i, j, k = waiting.pop()
            name = f"{level}-{i}-{j}-{k}"
            side = width / 2**level
            left, low = x0 + i * side, y0 + j * side
            if left > east or left + side < west or low > north or low + side < south:
                continue
            if tree.get(name) == -1:  # its part of the tree is in another file
                tree |= self._json(f"{base}/ept-hierarchy/{name}.json")
            count = tree.get(name)
            if count is None or count < 0:
                continue
            if count > 0:
                names.append(name)
            waiting += [(level + 1, 2 * i + a, 2 * j + b, 2 * k + c)
                        for a in (0, 1) for b in (0, 1) for c in (0, 1)]  # fmt: skip
        return names


def _parse_areas(data: bytes) -> list[tuple[str, str, object]]:
    out = []
    for feature in json.loads(data)["features"]:
        facts = feature["properties"]
        area = from_geojson(json.dumps(feature["geometry"]))
        out.append((facts["name"], facts["url"], area))
    return out


# --- the official ground height -------------------------------------------------------------

ELEVATION_URL = (
    "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/getSamples"
)


def official_elevation(
    lon: float, lat: float, get: Callable = http.get, timeout: float = 60.0
) -> float | None:
    """The ground's height above sea level in metres (USGS). None where it has none."""
    place = {"points": [[lon, lat]], "spatialReference": {"wkid": 4326}}
    data, _ = get(
        "usgs-elevation",
        ELEVATION_URL,
        {
            "f": "json",
            "geometry": json.dumps(place),
            "geometryType": "esriGeometryMultipoint",
            "returnFirstValueOnly": "true",
        },
        timeout,
    )
    try:
        answer = json.loads(data)
        samples = answer["samples"]
        return float(samples[0]["value"]) if samples else None
    except (ValueError, KeyError, TypeError):
        raise SourceDown("usgs-elevation") from None


def height_sources(storage_dir: str | Path) -> list[HeightSource]:
    """Every source, the most detailed first."""
    return [KyFromAbove(), Usgs3dep(folder=Path(storage_dir) / "usgs3dep")]
