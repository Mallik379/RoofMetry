"""New Jersey's 2025 photos: public files in cloud storage, one per map tile.

The files are plain (uncompressed) tiled TIFFs, so only the few blocks around the
building are downloaded instead of 200 MB.
"""

import io
import json
from dataclasses import dataclass
from datetime import date

import numpy as np
import tifffile
from shapely.geometry import Point

from app.grid import GeoImage, Grid
from app.sources import web
from app.sources.arcgis import check_centre, covers, window
from app.sources.base import PhotoFound, PhotoSource, SourceDown

TILE_MAP = (
    "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services/"
    "NJ_Statewide_Ortho_Grid_2025_6in/FeatureServer/0/query"
)
FILES = "https://njogis-imagery.s3.amazonaws.com/2025/cog"
CRS = "EPSG:6527"  # New Jersey state plane, US feet
PIXEL_FT = 0.5
HEADER_BYTES = 65536


@dataclass
class NewJerseyPhotos(PhotoSource):
    def list_photos(self, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        lons, lats = grid.to_lonlat(
            np.array([0, grid.width_px, grid.width_px, 0]),
            np.array([0, 0, grid.height_px, grid.height_px]),
        )
        answer = web.get_json(
            TILE_MAP,
            {
                "geometry": f"{min(lons)},{min(lats)},{max(lons)},{max(lats)}",
                "geometryType": "esriGeometryEnvelope",
                "inSR": 4326,
                "outSR": 4326,
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": "Tile_Name_",
                "returnGeometry": "true",
            },
        )
        if "features" not in answer:
            raise SourceDown(self.name)
        middle = Point(grid.lon0, grid.lat0)
        tiles = answer["features"]
        central = [t["attributes"]["Tile_Name_"] for t in tiles if covers(t, middle)]
        if not central:
            return []
        try:
            _header(central[0])
        except web.NotThere:
            return []
        names = sorted({t["attributes"]["Tile_Name_"] for t in tiles})
        return [
            PhotoFound(
                source=self.name,
                ref=json.dumps(names),
                captured_from=date(2025, 1, 1),
                captured_to=date(2025, 12, 31),
                label=f"{self.name} 2025",
            )
        ]

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage:
        # The tiles share one lattice of half feet, so they fit together without redrawing.
        left, top, cols, rows, pixel = window(grid, CRS, PIXEL_FT)
        left, top = round(left / PIXEL_FT) * PIXEL_FT, round(top / PIXEL_FT) * PIXEL_FT
        cols, rows = round(cols * pixel / PIXEL_FT), round(rows * pixel / PIXEL_FT)
        out = np.zeros((rows, cols, 3), dtype=np.uint8)
        for name in json.loads(found.ref):
            try:
                _read_into(out, left, top, name)
            except web.NotThere:
                continue  # beyond the state's border; stays black
        geo = GeoImage(out, CRS, (PIXEL_FT, 0.0, left, 0.0, -PIXEL_FT, top))
        check_centre(out.any(axis=2), geo, grid)
        return geo


def _header(name: str) -> tifffile.TiffPage:
    data = web.get(f"{FILES}/{name}.tif", None, 0, HEADER_BYTES - 1)
    try:
        page = tifffile.TiffFile(io.BytesIO(data)).pages[0]
        usable = (
            page.is_tiled
            and page.compression == 1
            and page.planarconfig == 1
            and page.dtype == np.uint16
            and page.samplesperpixel >= 3
            and abs(page.tags["ModelPixelScaleTag"].value[0] - PIXEL_FT) < 1e-6
        )
    except (tifffile.TiffFileError, KeyError, IndexError, ValueError):
        usable = False
    if not usable:
        raise SourceDown("the file is not in the expected form")
    return page


def _read_into(out: np.ndarray, left: float, top: float, name: str) -> None:
    """Copy the part of one file that falls inside `out`."""
    page = _header(name)
    tie = page.tags["ModelTiepointTag"].value
    # Position of the file's first pixel inside `out`.
    col0 = round((tie[3] - left) / PIXEL_FT)
    row0 = round((top - tie[4]) / PIXEL_FT)
    height, width = page.imagelength, page.imagewidth
    c1, c2 = max(0, -col0), min(width, out.shape[1] - col0)
    r1, r2 = max(0, -row0), min(height, out.shape[0] - row0)
    if c1 >= c2 or r1 >= r2:
        return
    tw, th, bands = page.tilewidth, page.tilelength, page.samplesperpixel
    per_row = -(-width // tw)
    size = tw * th * bands * 2
    for tr in range(r1 // th, (r2 - 1) // th + 1):
        first, last = c1 // tw, (c2 - 1) // tw
        starts = [page.dataoffsets[tr * per_row + tc] for tc in range(first, last + 1)]
        # Neighbouring blocks normally lie behind each other: one request per row.
        if starts == [starts[0] + i * size for i in range(len(starts))]:
            data = web.get(f"{FILES}/{name}.tif", None, starts[0], starts[-1] + size - 1)
        else:
            data = b"".join(web.get(f"{FILES}/{name}.tif", None, s, s + size - 1) for s in starts)
        if len(data) != size * len(starts):
            raise SourceDown("the file was cut off")
        blocks = np.frombuffer(data, page.parent.byteorder + "u2").reshape(-1, th, tw, bands)
        strip = np.concatenate(list(blocks[..., :3]), axis=1)
        ra, rb = max(r1, tr * th), min(r2, (tr + 1) * th)
        part = strip[ra - tr * th : rb - tr * th, c1 - first * tw : c2 - first * tw]
        # 16 bits per colour, stretched from 8: 65535 is 255.
        out[row0 + ra : row0 + rb, col0 + c1 : col0 + c2] = np.round(part / 257).astype(np.uint8)
