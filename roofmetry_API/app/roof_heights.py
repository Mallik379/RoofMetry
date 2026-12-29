"""The heights step of the preparation: survey, unit check, roof faces (API-13).

Tries the newest flight first and an older one only when the newer cannot show the roof.
Finding nothing is a normal answer with a reason. It is never a made-up pitch.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from app.grid import Grid, building_rings
from app.heights import Points, Roof, outline_of, roof_from_heights
from app.heights.engine import NO_FACES, NO_GROUND, NO_ROOF, TOO_THIN, ground_height
from app.heights.units import metres_per_unit
from app.photos import WAITS_S, with_tries
from app.sources.base import SourceDown
from app.sources.lidar import Heights, HeightSource, Survey, official_elevation

log = logging.getLogger(__name__)

NO_SURVEY = "no_survey"
UNKNOWN_UNITS = "unknown_units"
MOST_SURVEYS = 4

ENTER_PITCH = "Enter the pitch of each section yourself."
SENTENCES = {
    NO_SURVEY: "There are no laser heights for this place.",
    TOO_THIN: "The laser heights here have too few points to show the roof.",
    NO_ROOF: "The laser heights show no roof here. The building may be newer than the survey.",
    NO_FACES: "The laser heights do not show clear roof faces, perhaps because of trees.",
    NO_GROUND: "The laser heights show no ground around the building to compare with.",
    UNKNOWN_UNITS: "It could not be told whether the laser heights are in feet or metres.",
}


@dataclass
class Found:
    roof: Roof | None = None
    survey: Survey | None = None
    source: HeightSource | None = None
    captured: tuple[date, date] | None = None
    reason: str | None = None  # why there are no faces
    down: list[str] = field(default_factory=list)  # names of sources that did not answer

    def note(self) -> str | None:
        if self.roof:
            return None
        return f"{SENTENCES[self.reason or NO_SURVEY]} {ENTER_PITCH}"

    def as_json(self) -> dict:
        """What `locations.heights` holds; {} when there are no faces. The positions are
        metres on the project's grid, which is worked out from the building again."""
        if not self.roof:
            return {}
        first, last = self.captured or (None, None)
        return {
            "provider": self.survey.provider,
            # One day when the flight took one day; otherwise only the two ends are known.
            "captured": first.isoformat() if first and first == last else None,
            "captured_from": first.isoformat() if first else None,
            "captured_to": last.isoformat() if last else None,
            "attribution": self.source.attribution,
            "outline": "heights" if self.roof.traced else "map",
            "beside_m": list(self.roof.off_m),
            "faces": [face.as_json() for face in self.roof.faces],
        }


def find_roof(
    lon: float,
    lat: float,
    grid: Grid,
    building: dict | None,
    sources: list[HeightSource],
    waits: tuple[float, ...] = WAITS_S,
    on_progress: Callable[[], None] = lambda: None,
    today: date | None = None,
    elevation: Callable[[float, float], float | None] = official_elevation,
) -> Found:
    today = today or date.today()
    out = Found()
    surveys: list[tuple[HeightSource, Survey]] = []
    for source in sources:
        if not source.covers(lon, lat):
            continue
        try:
            listed = with_tries(lambda s=source: s.list_surveys(lon, lat), waits)
        except SourceDown:
            log.warning("height source %s did not answer", source.name)
            out.down.append(source.name)
            continue
        surveys += [(source, s) for s in listed]
        on_progress()
    surveys.sort(key=lambda ss: -ss[1].order)  # between equals the first source stays first

    outline = _outline(building, grid)
    place = _metres(grid, lon, lat)
    pool = ThreadPoolExecutor(1)  # the elevation service is slow: ask while points come in
    official = None
    try:
        for source, survey in surveys[:MOST_SURVEYS]:
            if official is None and not survey.names_unit:
                official = pool.submit(with_tries, lambda: elevation(lon, lat), waits)
            try:
                heights = with_tries(lambda s=source, v=survey: s.fetch(v, grid, today), waits)
            except SourceDown:
                log.warning("height source %s did not answer for one survey", source.name)
                out.down.append(source.name)
                continue
            finally:
                on_progress()
            if heights is None:
                continue
            if heights.z_unit_m is None and official is None:
                official = pool.submit(with_tries, lambda: elevation(lon, lat), waits)
            try:
                points = _in_metres(heights, outline, place, official)
            except SourceDown as error:
                log.warning("the official elevation did not answer")
                out.down.append(str(error))
                continue
            finally:
                on_progress()
            if points is None:
                out.reason = out.reason or UNKNOWN_UNITS
                continue
            try:
                roof = roof_from_heights(points, outline, place)
            except Exception:  # odd geometry must not stop the project: a person can draw
                log.exception("no faces from survey %s", survey.provider)
                roof = Roof(reason=NO_FACES)
            on_progress()
            if roof.faces:
                out.roof, out.survey, out.source = roof, survey, source
                out.captured, out.reason = heights.captured, None
                return out
            out.reason = out.reason or roof.reason
            if roof.reason == NO_ROOF:
                break  # an older flight may show a roof that is gone
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out


def _outline(building: dict | None, grid: Grid):
    rings = building_rings(building, grid)
    return outline_of([np.column_stack(grid.pixel_to_metres(r[:, 0], r[:, 1])) for r in rings])


def _metres(grid: Grid, lon: float, lat: float) -> tuple[float, float]:
    east, north = grid.pixel_to_metres(*grid.to_pixel(lon, lat))
    return float(east), float(north)


def _in_metres(heights: Heights, outline, place, official) -> Points | None:
    """The points with heights in metres, or None when their unit cannot be told."""
    points = Points(heights.xyz, heights.kind, heights.last)
    if heights.z_unit_m is not None:
        return points
    ground = ground_height(points, outline, place)
    if ground is None:
        return points  # the engine gives that reason itself, and no faces
    true_height = official.result()
    unit = None if true_height is None else metres_per_unit(ground, true_height)
    if unit is None:
        return None
    return Points(heights.xyz * [1.0, 1.0, unit], heights.kind, heights.last)
