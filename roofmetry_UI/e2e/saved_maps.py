"""Saved answers in place of the map services, for the browser tests. No internet.

What a search finds depends on the house number that is typed:
  12   the house and its neighbour, both known exactly
  20   a court with 20 buildings
  99   only a rough place along the street
  5    a place that no photo source covers
  6    a place that only has the rough national photo
  7    a place whose photo source is down
  8    the same, but there is a rough national photo
  13   the address service itself is down
  404  nothing
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import shapely
from pyarrow import fs
from sqlalchemy import func, update

from app import overture_index
from app.address import AddressFinder
from app.grid import GeoImage, building_rings
from app.models import Location
from app.sources import PhotoFound, PhotoSource, SourceDown
from app.sources.census import CensusGeocoder
from app.sources.overture import Overture
from app.worker import NotMine, StepFailed, Worker
from tests.geophotos import CENTRE, building
from tests.made_heights import BOTH_FEET_WKT, GROUND_Z
from tests.test_api10 import census_match, make_release, moved, rectangle
from tests.test_api12 import RoofPhotos, clear, half_black
from tests.test_api13 import FT, areas, ky, ky_index, ky_tile, usgs

LON, LAT = CENTRE
HOUSES = {
    "home": shapely.Polygon(building(10, 8)),
    "next-door": rectangle(28, 4, 14, 10),
    "shed": rectangle(-22, -18, 6, 5),
    # Four rows of five, a kilometre to the east.
    **{
        f"court-{5 * row + i + 1}": rectangle(1000 + 18 * (i - 2), 18 * (1.5 - row), 10, 8)
        for row in range(4)
        for i in range(5)
    },
}
TODAY = date(2026, 6, 30)


def census(source, url, params, timeout):
    number = re.match(r"\s*(\d+)", params["address"]).group(1)
    if number == "13":
        raise SourceDown(source)
    found = {
        "12": [census_match(), census_match(number="14")],
        "99": [census_match(number="99", lon=moved(20, -12)[0], lat=moved(20, -12)[1])],
        "20": [census_match(number="20", lon=moved(1000, 0)[0], lat=moved(1000, 0)[1])],
        "5": [census_match(number="5", city="LAKEVIEW", lon=-100.0, lat=45.0)],
        "6": [census_match(number="6", city="PLAINVILLE", lon=-105.0, lat=43.0)],
        "7": [census_match(number="7", city="STORMVILLE", lon=-110.0, lat=45.0)],
        "8": [census_match(number="8", city="CLOUDVILLE", lon=-105.0, lat=45.0)],
    }.get(number, [])
    return json.dumps({"result": {"input": {}, "addressMatches": found}}).encode(), "any"


@dataclass
class Overview(PhotoSource):
    """A picture of the made-up houses, for picking the building."""

    name: str = "Fake state"
    attribution: str = "Fake state imagery"
    bounds: tuple = (-89.6, 36.5, -81.9, 39.2)

    def list_photos(self, lon, lat, grid):
        return [PhotoFound(self.name, "1", date(2025, 3, 1), date(2025, 3, 1))]

    def fetch(self, found, grid):
        picture = np.full((grid.height_px, grid.width_px, 3), (110, 140, 80), np.uint8)
        for house in HOUSES.values():
            shape = json.loads(shapely.to_geojson(house))
            for ring in building_rings(shape, grid):
                cv2.fillPoly(picture, [np.round(ring).astype(np.int32)], (165, 155, 148))
        m = grid.m_per_px
        place = (m, 0.0, -grid.width_px / 2 * m, 0.0, -m, grid.height_px / 2 * m)
        return GeoImage(picture, grid.crs, place)


class Stormy(Overview):
    def list_photos(self, lon, lat, grid):
        raise SourceDown(self.name)


def finder(folder: Path) -> AddressFinder:
    release = folder / "release"
    houses = [
        ("12", "East Sample Street", None, moved(0, 0)),
        ("14", "East Sample Street", None, moved(28, 4)),
    ]
    make_release(release, houses=houses, buildings=HOUSES)
    index = folder / "overture.npz"
    overture_index.build(fs.LocalFileSystem(), release.as_posix()).save(index)
    return AddressFinder(
        CensusGeocoder(census),
        Overture(index, fs.LocalFileSystem()),
        [Overview(), Stormy(area="Montana, a part", bounds=(-111.0, 44.0, -104.0, 46.0))],
        rough=Overview(attribution="Fake national imagery", bounds=(-106.0, 42.0, -104.0, 46.0)),
    )


PICTURES = {"clear": clear, "half_black": half_black}


@lru_cache
def tile() -> bytes:
    return ky_tile(FT, BOTH_FEET_WKT)


class Stepwise(Worker):
    """The real worker, which a test can stop before a step, as if it were slow."""

    stop_before = ""

    def _photos(self, *args, **kw):
        return self._unless_stopped("photos", super()._photos, *args, **kw)

    def _heights(self, *args, **kw):
        return self._unless_stopped("heights", super()._heights, *args, **kw)

    def _drawing(self, *args, **kw):
        return self._unless_stopped("drawing", super()._drawing, *args, **kw)

    def _unless_stopped(self, step, work, *args, **kw):
        if step == self.stop_before:
            raise NotMine
        return work(*args, **kw)


def prepare(app, project_id: uuid.UUID, plan: dict) -> None:
    """Prepares one project. The plan may hold `photos` (kind by year; none for {}), `heights` (the
    year, null for none, or "down"), `photos_down`, `rough` (a coarse photo is there), and `stop_before` (a step)."""
    photos = {int(y): PICTURES[k]() for y, k in plan.get("photos", {"2025": "clear"}).items()}
    source = RoofPhotos(pictures=photos)
    if plan.get("photos_down"):
        source = Stormy(bounds=(-180.0, -90.0, 180.0, 90.0))
    year = plan.get("heights", 2025)
    if year is None:
        heights = usgs({"resources.geojson": areas()})
    elif year == "down":
        heights = ky({}, down=("/query",))
    else:
        heights = ky({"/query": ky_index(p3=year), "p3.copc.laz": tile()})
    worker = Stepwise(
        app.state.session_factory,
        app.state.storage,
        [source],
        waits=(0,),
        today=lambda: TODAY,
        height_sources=[heights],
        elevation=lambda lon, lat: GROUND_Z,
    )
    if plan.get("rough"):
        worker.rough = RoofPhotos(pictures={2025: clear()}, pixel=0.6)
    worker.stop_before = plan.get("stop_before", "")
    with worker.sessions() as s:
        attempt = s.execute(
            update(Location)
            .where(Location.project_id == project_id)
            .values(
                prep_status="running",
                prep_attempts=Location.prep_attempts + 1,
                prep_error=None,
                prep_changed_at=func.now(),
            )
            .returning(Location.prep_attempts)
        ).scalar_one()
        s.commit()
    try:
        worker.prepare(project_id, attempt)
    except NotMine:
        pass
    except StepFailed as error:
        worker._finish(project_id, attempt, "failed", str(error))

