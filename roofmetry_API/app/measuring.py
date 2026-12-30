"""Measuring a project: its outline on its selected photo, with what is known about the
place. Used by the endpoints and by the preparation worker."""

import logging
import uuid
from datetime import date
from functools import lru_cache
from typing import Any

import cv2
import numpy as np
from shapely.geometry import Polygon
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.drawing import draw
from app.engine import EdgeImage, Facts, PhotoScale, Result, measure
from app.engine import Outline as OutlineShape
from app.grid import grid_for
from app.models import Image, Location
from app.photo_quality import judge
from app.storage import LocalStorage

log = logging.getLogger(__name__)

# What a person sees of the heights. The faces stay in the database.
HEIGHT_FACTS = ("provider", "captured", "captured_from", "captured_to", "attribution")


def working_key(image: Image, page: int | None = None) -> str:
    return f"{image.storage_key}/working-{page or image.page}.png"


def selected_image(db: Session, project_id: uuid.UUID) -> Image | None:
    return db.execute(
        select(Image).where(Image.project_id == project_id, Image.selected)
    ).scalar_one_or_none()


@lru_cache(maxsize=8)
def _gray(storage: LocalStorage, key: str) -> np.ndarray:
    """The grey working image for the edge check. A working image never changes under
    its key (another page gets another key), so the last few are kept in memory."""
    gray = cv2.imdecode(np.frombuffer(storage.get(key), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    gray.setflags(write=False)  # shared between requests: nobody may change it
    return gray


def measure_on(
    outline: OutlineShape,
    image: Image | None,
    location: Location | None,
    storage: LocalStorage,
    checked: dict[str, float] | None = None,
) -> Result:
    """Measure on an image. An aerial photo brings its own scale; known lengths then only
    check it. `checked` are lengths from the site, per edge key."""
    if image is None:
        return measure(outline)
    scale = PhotoScale(image.m_per_px, image.source_m_per_px) if image.m_per_px else None
    gray = _gray(storage, working_key(image))
    pixels = EdgeImage(gray, image.source_kind)
    result = measure(
        outline, photo_scale=scale, image=pixels, facts=_facts(outline, image, location, checked)
    )
    if location is None or image.origin != "address" or not image.m_per_px:
        return result
    years = None
    if image.captured_to:
        years = max(0.0, (date.today() - image.captured_to).days / 365.25)
    source = image.source_m_per_px or image.m_per_px
    quality = judge(outline, result, image.rating or {}, gray, image.m_per_px, source, years)
    return result.model_copy(update={"photo_quality": quality})


def _facts(
    outline: OutlineShape,
    image: Image,
    location: Location | None,
    checked: dict[str, float] | None,
) -> Facts:
    if location is None or image.origin != "address":
        return Facts(checked=checked or {})
    heights = location.heights or {}
    return Facts(
        photo=_days(image.captured_from, image.captured_to),
        heights=_days(heights.get("captured_from"), heights.get("captured_to")),
        aligned="not_aligned" not in (image.rating or {}).get("reasons", []),
        checked=checked or {},
        second=_second_survey(outline, image, location),
    )


def _second_survey(
    outline: OutlineShape, image: Image, location: Location
) -> dict[str, tuple[float, float]]:
    """What another flight says about each section: that of the face it mostly lies on."""
    faces = [f for f in (location.heights or {}).get("faces", []) if f.get("second")]
    if not faces:
        return {}
    grid = grid_for(location.lon, location.lat, location.building)
    dx, dy = (image.rating or {}).get("shift_px") or (0, 0)
    shapes = [Polygon(f["corners"]) for f in faces]
    out = {}
    for section in outline.sections:
        spots = [outline.corners[c] for c in section.corners]
        if len(spots) < 3:
            continue
        east, north = grid.pixel_to_metres([p.x - dx for p in spots], [p.y - dy for p in spots])
        mine = Polygon(zip(east, north, strict=True))
        if not mine.is_valid or mine.area == 0:
            continue
        shared = [s.intersection(mine).area if s.is_valid else 0.0 for s in shapes]
        best = max(range(len(shared)), key=shared.__getitem__)
        if shared[best] > 0.6 * mine.area:
            second = faces[best]["second"]
            out[section.id] = (second["pitch12"], second["higher_m"])
    return out


def _days(first, last) -> tuple[str, str] | None:
    return (str(first), str(last)) if first and last else None  # 2025-03-10: sorts as text


def automatic_drawing(location: Location, image: Image) -> dict[str, Any] | None:
    """The drawing for this photo, or None when nothing is known to draw from."""
    grid = grid_for(location.lon, location.lat, location.building)
    x, y = (image.rating or {}).get("shift_px") or (0, 0)
    try:
        return draw((location.heights or {}).get("faces") or [], location.building, grid, (x, y))
    except Exception:  # odd geometry: a person can still draw on the photo
        log.exception("no automatic drawing for project %s", location.project_id)
        return None


def based_on(outline: OutlineShape, image: Image | None, location: Location | None) -> dict:
    """The photo and height facts behind a confirmed result; {} for an upload."""
    if location is None or image is None or image.origin != "address":
        return {}
    used = any(s.pitch_source == "heights" for s in outline.sections)
    return {
        "photo": {
            "provider": image.provider,
            "captured_from": image.captured_from.isoformat() if image.captured_from else None,
            "captured_to": image.captured_to.isoformat() if image.captured_to else None,
            "m_per_px": image.m_per_px,
            "source_m_per_px": image.source_m_per_px,
            "attribution": image.attribution,
        },
        # Only when a pitch in the result still comes from them.
        "heights": {k: location.heights.get(k) for k in HEIGHT_FACTS}
        if used and location.heights
        else None,
    }
