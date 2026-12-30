"""The `photos` step: ask every photo source for every photo of the place (API-11)."""

import hashlib
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date

import cv2
import numpy as np

from app.grid import Grid, draw_on_grid
from app.imaging import rate_quality
from app.rating import Rating, pick_anyway, pick_best, rate
from app.sources import PhotoFound, PhotoSource, SourceDown

log = logging.getLogger(__name__)

MAX_PHOTOS = 6
TRIES = 3  # a source that is down is asked this many times
GIVE_UP_AFTER = 2  # photos of one source that failed; the rest of it is not asked
ROUGH = "rough"  # the reason that marks a coarse national photo
NO_BETTER = "no_better_here"  # and that no better one exists: asking again is no use
WAITS_S = (2.0, 8.0)  # pauses between the tries


def with_tries[T](call: Callable[[], T], waits: tuple[float, ...] = WAITS_S) -> T:
    """Call, and call again (TRIES in all) while the source is down."""
    for attempt in range(TRIES):
        try:
            return call()
        except SourceDown:
            if attempt == TRIES - 1:
                raise
            time.sleep(waits[min(attempt, len(waits) - 1)])
    raise AssertionError("unreachable")


@dataclass
class CollectedPhoto:
    image_id: uuid.UUID
    source: PhotoSource
    found: PhotoFound
    png: bytes
    sha256: str
    source_m_per_px: float
    rating: Rating


@dataclass
class Collected:
    photos: list[CollectedPhoto] = field(default_factory=list)
    down: list[str] = field(default_factory=list)  # names of sources that did not answer

    def best(self) -> int | None:
        """Position of the photo to draw on: a good one, or else the best of the others. None
        only when there is no photo."""
        rated = [(p.rating, p.found.captured_to) for p in self.photos]
        good = pick_best(rated)
        return pick_anyway(rated) if good is None else good

    def note(self) -> str | None:
        """A sentence about sources that could not be reached, or None."""
        if not self.down:
            return None
        names = ", ".join(dict.fromkeys(self.down))
        return f"Some photos could not be collected because a source did not answer: {names}."


def collect(
    lon: float,
    lat: float,
    grid: Grid,
    sources: list[PhotoSource],
    waits: tuple[float, ...] = WAITS_S,
    on_progress: Callable[[], None] = lambda: None,
    building: dict | None = None,
    today: date | None = None,
) -> Collected:
    """Every photo of every source that covers the place, newest first, at most six,
    each drawn on the grid and rated on this roof. A source that fails is noted and the others continue."""
    out = Collected()
    found: list[tuple[PhotoSource, PhotoFound]] = []
    for source in sources:
        if not source.covers(lon, lat):
            continue
        try:
            listed = with_tries(lambda s=source: s.list_photos(lon, lat, grid), waits)
        except SourceDown:
            log.warning("photo source %s did not answer", source.name)
            out.down.append(source.name)
            continue
        found += [(source, f) for f in listed]
    found.sort(key=lambda sf: (sf[1].captured_to, sf[1].captured_from), reverse=True)

    failed: dict[str, int] = {}
    for source, item in found:
        if len(out.photos) == MAX_PHOTOS:
            break
        if failed.get(source.name, 0) >= GIVE_UP_AFTER:
            continue
        try:
            geo = with_tries(lambda s=source, f=item: s.fetch(f, grid), waits)
        except SourceDown:
            log.warning("photo source %s did not answer for one photo", source.name)
            out.down.append(source.name)
            failed[source.name] = failed.get(source.name, 0) + 1
            on_progress()
            continue
        if geo is None:  # listed, but empty at this place
            on_progress()
            continue
        pixels = draw_on_grid(geo, grid)
        # A service may offer its photo finer than it was taken.
        source_m_per_px = max(float(geo.ground_m_per_px(grid)), item.pixel_m)
        covered = np.full(geo.pixels.shape[:2], True) if geo.covered is None else geo.covered
        infrared = source.infrared(item, grid, geo)
        rating = rate(
            pixels,
            grid,
            building,
            source_m_per_px,
            taken=item.captured_to,
            today=today or date.today(),
            covered=draw_on_grid(geo, grid, covered.astype(np.uint8) * 255) > 127,
            infrared=None if infrared is None else draw_on_grid(geo, grid, infrared),
        )
        png = cv2.imencode(".png", cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR))[1].tobytes()
        out.photos.append(
            CollectedPhoto(
                image_id=uuid.uuid4(),
                source=source,
                found=item,
                png=png,
                sha256=hashlib.sha256(png).hexdigest(),
                source_m_per_px=source_m_per_px,
                rating=rating,
            )
        )
        on_progress()
    return out


def collect_rough(
    lon: float,
    lat: float,
    grid: Grid,
    source: PhotoSource,
    waits: tuple[float, ...] = WAITS_S,
    on_progress: Callable[[], None] = lambda: None,
    building: dict | None = None,
    today: date | None = None,
    no_better: bool = False,
) -> Collected:
    """The coarse photo for an estimate, when no other source has one. It is never usable
    for more than that, and its age is not known."""
    out = collect(lon, lat, grid, [source], waits, on_progress, building, today)
    marks = [ROUGH, NO_BETTER] if no_better else [ROUGH]
    for photo in out.photos:
        reasons = [r for r in photo.rating.reasons if r not in ("coarse", "old")]
        photo.rating = replace(photo.rating, usable=False, reasons=[*marks, *reasons])
    return out


def png_quality(png: bytes) -> dict:
    return rate_quality(png, "photo")
