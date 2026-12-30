"""How good the photo in use is for the roof as it is drawn NOW.

A photo is rated once when it is collected, along the building outline of the map
(app/rating.py). When a person moves the borders that rating no longer fits, so every
measurement judges the photo again along the borders that are drawn. It only tells: it
never changes a corner, a number, or the order of the photos.
"""

import cv2
import numpy as np

from app.engine import Outline as OutlineShape
from app.engine import PhotoQuality, Result
from app.rating import (
    AGE_NONE_YEARS,
    DETAIL_NONE_M,
    MAX_BLUR,
    REASON_BORDER_SHARE,
    light_and_blur,
    points,
)

POOR_BORDER = 0.5  # with less of the border visible than this the photo is poor
# About the place and the photo itself: a new drawing does not change these.
KEPT = ("rough", "incomplete", "trees_over_roof", "coarse", "old")
MAKES_POOR = {"rough", "incomplete", "blurred"}


def judge(
    outline: OutlineShape,
    result: Result,
    rating: dict,
    gray: np.ndarray,
    m_per_px: float,
    source_m_per_px: float,
    years: float | None,
) -> PhotoQuality | None:
    """The photo for this drawing; for the map outline while nothing is drawn. None when
    the photo was never rated."""
    if not rating:
        return None
    reasons = [r for r in rating.get("reasons", []) if r in KEPT]
    border, blur = rating.get("border_visible"), rating.get("blur")
    dark, score = rating.get("dark_share") or 0.0, rating.get("score", 0)
    mask = _roof(outline, gray.shape)
    drawn = mask is not None
    if drawn:
        border, in_shadow = _borders(result)
        dark, blur = light_and_blur(gray, mask, m_per_px, source_m_per_px)
        score = points(border, dark, source_m_per_px, AGE_NONE_YEARS if years is None else years)
        if in_shadow >= REASON_BORDER_SHARE:
            reasons.append("borders_in_shadow")
        if border is not None and 1 - border - in_shadow >= REASON_BORDER_SHARE:
            reasons.append("borders_hidden")
        if blur is not None and blur > MAX_BLUR:
            reasons.append("blurred")
    else:
        reasons = list(rating.get("reasons", []))
    poor = (
        bool(MAKES_POOR.intersection(reasons))
        or source_m_per_px > DETAIL_NONE_M
        or (years is not None and years > AGE_NONE_YEARS)
        or (border is not None and border < POOR_BORDER)
    )
    return PhotoQuality(
        level="poor" if poor else "fair" if reasons else "good",
        score=score,
        border_visible=None if border is None else round(border, 3),
        dark_share=round(dark, 3),
        blur=None if blur is None else round(blur, 3),
        reasons=reasons,
        checked_on="drawing" if drawn else "map",
    )


def _roof(outline: OutlineShape, shape: tuple[int, ...]) -> np.ndarray | None:
    """The drawn sections as a mask; None when nothing of them lies on the photo."""
    mask = np.zeros(shape[:2], np.uint8)
    for section in outline.sections:
        corners = [outline.corners[c] for c in section.corners if c in outline.corners]
        if len(corners) >= 3:
            ring = np.array([(p.x, p.y) for p in corners], dtype=float)
            cv2.fillPoly(mask, [np.round(ring - 0.5).astype(np.int32)], 1)
    return mask.astype(bool) if mask.any() else None


def _borders(result: Result) -> tuple[float | None, float]:
    """Share of the roof's outer border that shows a clear line, and share in shadow, by
    length. What a person decided about an edge does not make the photo any clearer."""
    outer = [e for e in result.edges if len(e.sections) == 1 and e.plan_length_m]
    total = sum(e.plan_length_m for e in outer)
    if not total:
        return None, 0.0
    clear = sum(e.plan_length_m for e in outer if e.unclear is None)
    shadow = sum(e.plan_length_m for e in outer if e.unclear == "shadow")
    return clear / total, shadow / total
