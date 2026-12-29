"""Overture Maps: house positions and building outlines, read straight from its files.

Written from https://docs.overturemaps.org. A release is several hundred large Parquet
files on public storage, each made of blocks that hold neighbouring places. A small index
(app/overture_index.py) knows the area of every block, so a lookup reads one or two
blocks and nothing else. Overture keeps only about two releases: build the index monthly.
"""

import json
import logging
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from pyarrow import fs

from app.grid import Grid
from app.sources.base import SourceDown
from app.sources.streets import number_key, street_key

log = logging.getLogger(__name__)

ROOT = "overturemaps-us-west-2/release"
KINDS = {
    "addresses": "theme=addresses/type=address",
    "buildings": "theme=buildings/type=building",
}
COLUMNS = {
    "addresses": ["number", "street", "unit", "bbox"],
    "buildings": ["id", "geometry", "bbox"],
}
NEAR_ADDRESS_M = 500.0  # how far a house may be from its position along the street
SAME_PLACE_M = 15.0  # flats of one house: closer than this is one place


def public_storage() -> fs.FileSystem:
    return fs.S3FileSystem(
        anonymous=True, region="us-west-2", connect_timeout=8, request_timeout=20
    )


@dataclass(frozen=True)
class House:
    lon: float
    lat: float
    unit: str | None


@dataclass(frozen=True)
class Building:
    id: str
    geometry: dict[str, Any]  # GeoJSON in lon/lat
    corners: list[tuple[float, float]]  # pixels of the grid it was looked up with
    contains_point: bool
    distance_m: float = 0.0  # from the place to the nearest side; 0 inside


@dataclass(frozen=True)
class Index:
    release: str
    files: list[str]
    blocks: dict[str, np.ndarray]  # kind -> rows of (file, block)
    areas: dict[str, np.ndarray]  # kind -> rows of (west, south, east, north)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        facts = json.dumps({"release": self.release, "files": self.files})
        arrays = {f"blocks_{k}": v for k, v in self.blocks.items()}
        arrays |= {f"areas_{k}": v for k, v in self.areas.items()}
        temp = path.with_name(path.name + ".part")
        with temp.open("wb") as out:
            np.savez_compressed(out, facts=np.array(facts), **arrays)
        temp.replace(path)  # a running server never reads half an index

    @staticmethod
    def load(path: Path) -> "Index":
        with np.load(path, allow_pickle=False) as z:
            facts = json.loads(str(z["facts"]))
            return Index(
                facts["release"],
                facts["files"],
                {k: z[f"blocks_{k}"] for k in KINDS},
                {k: z[f"areas_{k}"] for k in KINDS},
            )


class Overture:
    name = "overture"
    offers = ("addresses", "buildings")
    area = "World"
    licence = "Buildings: ODbL. Addresses: open licences, by source"
    attribution = "© OpenStreetMap contributors, Overture Maps Foundation"

    def __init__(self, index_path: Path, storage: fs.FileSystem | None = None) -> None:
        self.index_path = index_path
        self._storage = storage
        self._index: tuple[int, Index] | None = None
        self._lock = threading.Lock()
        # The last blocks and file headers stay in memory: clicking around one
        # neighbourhood reads each block once. Failures are not kept.
        self._block = lru_cache(maxsize=12)(self._read_block)
        self._header = lru_cache(maxsize=64)(self._read_header)

    # --- questions -----------------------------------------------------------------

    def houses(self, number: str, street: str, lon: float, lat: float) -> list[House]:
        """Positions of this house number on this street, near a rough position."""
        grid = Grid(lon, lat, 1.0, 0, 0)
        table = self._near("addresses", lon, lat, NEAR_ADDRESS_M)
        wanted = (number_key(number), street_key(street))
        kept: list[tuple[float, float]] = []
        houses: list[House] = []
        for row in table.to_pylist():
            if (number_key(row["number"]), street_key(row["street"])) != wanted:
                continue
            box = row["bbox"]
            x, y = (box["xmin"] + box["xmax"]) / 2, (box["ymin"] + box["ymax"]) / 2
            px, py = (float(v) for v in grid.to_pixel(x, y))
            if any(np.hypot(px - a, py - b) < SAME_PLACE_M for a, b in kept):
                continue
            kept.append((px, py))
            houses.append(House(x, y, row["unit"]))
        return houses

    def buildings(self, grid: Grid, lon: float, lat: float, within_m: float) -> list[Building]:
        """Outlines within `within_m` of the place, nearest first, in pixels of `grid`."""
        table = self._near("buildings", lon, lat, within_m)
        here = shapely.Point(*(float(v) for v in grid.to_pixel(lon, lat)))

        def to_pixels(points: np.ndarray) -> np.ndarray:
            return np.column_stack(grid.to_pixel(points[:, 0], points[:, 1]))

        found = []
        for row in table.to_pylist():
            shape = shapely.from_wkb(row["geometry"])
            drawn = shapely.transform(shape, to_pixels)
            distance = drawn.distance(here) * grid.m_per_px
            if distance > within_m or shape.geom_type not in ("Polygon", "MultiPolygon"):
                continue
            largest = max(shapely.get_parts(drawn), key=lambda part: part.area)
            corners = [(float(x), float(y)) for x, y in largest.exterior.coords[:-1]]
            geometry = json.loads(shapely.to_geojson(shape))
            found.append(
                Building(row["id"], geometry, corners, bool(drawn.covers(here)), float(distance))
            )
        return sorted(found, key=lambda building: (building.distance_m, building.id))

    @property
    def release(self) -> str:
        return self.index().release

    # --- reading -------------------------------------------------------------------

    def index(self) -> Index:
        """The index, read again when a newer one was built."""
        with self._lock:
            try:
                changed = self.index_path.stat().st_mtime_ns
                if self._index is None or self._index[0] != changed:
                    self._index = (changed, Index.load(self.index_path))
            except (OSError, ValueError, KeyError):
                log.error("no usable Overture index; run: python -m app.overture_index")
                raise SourceDown(self.name) from None
            return self._index[1]

    def _near(self, kind: str, lon: float, lat: float, metres: float) -> pa.Table:
        """All rows of a kind whose box touches the square around a place."""
        grid = Grid(lon, lat, 1.0, 0, 0)
        west, _ = grid.to_lonlat(-metres, 0.0)
        east, _ = grid.to_lonlat(metres, 0.0)
        _, north = grid.to_lonlat(0.0, -metres)
        _, south = grid.to_lonlat(0.0, metres)
        index = self.index()
        a = index.areas[kind]
        touching = (a[:, 0] <= east) & (a[:, 2] >= west) & (a[:, 1] <= north) & (a[:, 3] >= south)
        parts = []
        for file, block in index.blocks[kind][touching]:
            table = self._block(kind, index.files[file], int(block))
            box = table["bbox"].combine_chunks()
            keep = pc.and_(
                pc.and_(
                    pc.less_equal(box.field("xmin"), float(east)),
                    pc.greater_equal(box.field("xmax"), float(west)),
                ),
                pc.and_(
                    pc.less_equal(box.field("ymin"), float(north)),
                    pc.greater_equal(box.field("ymax"), float(south)),
                ),
            )
            parts.append(table.filter(keep))
        return pa.concat_tables(parts) if parts else pa.table({})

    def _files(self) -> fs.FileSystem:
        with self._lock:
            if self._storage is None:
                self._storage = public_storage()
            return self._storage

    def _read_header(self, path: str) -> pq.FileMetaData:
        return pq.read_metadata(path, filesystem=self._files())

    def _read_block(self, kind: str, path: str, block: int) -> pa.Table:
        try:
            file = pq.ParquetFile(
                path, metadata=self._header(path), filesystem=self._files(), pre_buffer=True
            )
            return file.read_row_group(block, columns=COLUMNS[kind])
        except FileNotFoundError:
            log.error("this Overture release is gone; run: python -m app.overture_index")
            raise SourceDown(self.name) from None
        except (OSError, pa.ArrowException):
            log.warning("Overture did not answer")
            raise SourceDown(self.name) from None
