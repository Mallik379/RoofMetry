"""The heights step of the preparation: survey, unit check, roof faces (API-13).

Tries the newest flight first and an older one only when the newer cannot show the roof.
Finding nothing is a normal answer with a reason. It is never a made-up pitch.
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date

import numpy as np

from app.grid import Grid, building_rings
from app.heights import Points, Roof, outline_of, roof_from_heights
from app.heights.above import above_roof
from app.heights.engine import NO_FACES, NO_GROUND, NO_ROOF, TOO_THIN, ground_fall, ground_height
from app.heights.second import compare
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
    # How another flight sees the same faces: its name and days, and one entry per face.
    second: dict | None = None
    ground: tuple[float, float] | None = None  # its height, and how much it falls
    above: dict | None = None  # parapets and objects on the roof
    seen_twice: list[dict | None] = field(default_factory=list)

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
        faces = [face.as_json() for face in self.roof.faces]
        for face, other in zip(faces, self.seen_twice, strict=False):
            if other is not None:
                face["second"] = other
        return {
            "provider": self.survey.provider,
            # One day when the flight took one day; otherwise only the two ends are known.
            "captured": first.isoformat() if first and first == last else None,
            "captured_from": first.isoformat() if first else None,
            "captured_to": last.isoformat() if last else None,
            "attribution": self.source.attribution,
            "outline": "heights" if self.roof.traced else "map",
            "beside_m": list(self.roof.off_m),
            "faces": faces,
            "ground_m": round(self.ground[0], 3) if self.ground else None,
            "ground_fall_m": round(self.ground[1], 2) if self.ground else None,
            "above": self.above,
        } | ({"second": self.second} if self.second else {})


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
                out.ground = (
                    ground_height(points, outline, place),
                    ground_fall(points, roof.faces),
                )
                try:
                    out.above = above_roof(points, roof.faces, roof.off_m)
                except Exception:  # only proposals
                    log.exception("what stands on the roof could not be read")
                rest = surveys[surveys.index((source, survey)) + 1 :]
                try:
                    _look_twice(
                        out,
                        points,
                        rest,
                        grid,
                        outline,
                        place,
                        today,
                        lambda known=official: (
                            known or pool.submit(with_tries, lambda: elevation(lon, lat), (0,))
                        ),
                    )
                except Exception:  # only an extra: the roof is there already
                    log.exception("the second survey could not be compared")
                on_progress()
                return out
            out.reason = out.reason or roof.reason
            if roof.reason == NO_ROOF:
                break  # an older flight may show a roof that is gone
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out


def _look_twice(out: Found, points: Points, rest, grid, outline, place, today, official) -> None:
    """Compare the faces with the next flight, when there is one of another year. One try
    and no waiting: this must not hold up a project that is ready."""
    other = next(((s, v) for s, v in rest if v.order != out.survey.order), None)
    if other is None:
        return
    source, survey = other
    try:
        heights = source.fetch(survey, grid, today)
        if heights is None:
            return
        # Its height unit is told apart with the official elevation, like the first one's.
        asked = official() if heights.z_unit_m is None else None
        seen = _in_metres(heights, outline, place, asked)
    except SourceDown:
        log.info("the second survey did not answer")
        return
    if seen is None:
        return
    grounds = ground_height(points, outline, place), ground_height(seen, outline, place)
    if None in grounds:
        return
    # Both flights see the house at one place, so the second is moved like the first.
    seen = replace(seen, xyz=seen.xyz - np.array([*out.roof.off_m, 0.0]))
    out.seen_twice = compare(out.roof.faces, grounds[0], seen, grounds[1])
    if any(out.seen_twice):
        first, last = heights.captured or (None, None)
        out.second = {
            "provider": survey.provider,
            "captured_from": first.isoformat() if first else None,
            "captured_to": last.isoformat() if last else None,
            "attribution": source.attribution,
        }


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
