"""Brightening shadows and rating image quality.

Plain functions on PNG bytes. The brightened copy is for looking at only: every check
and measurement uses the working image itself.
"""

import cv2
import numpy as np
from skimage.measure import blur_effect

# Brightening. Change BRIGHTEN_VERSION when the recipe changes, so stored copies are
# made again instead of an old copy being served.
BRIGHTEN_VERSION = 1
GAMMA = 0.6
CLAHE_CLIP_LIMIT = 2.5
CLAHE_TILES = (8, 8)

# Quality. Starting limits taken over from the old app; not yet tested on real roofs.
QUALITY_SIZE = 1600  # longer side of the copy that blur is measured on
DARK_LEVEL = 28  # a pixel darker than this (of 255) counts as dark
BLUR_LIMIT = 0.60
DARK_SHARE_LIMIT = 0.40


def _decode(png: bytes) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("not an image")
    return image


def _encode(image: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("could not encode PNG")
    return data.tobytes()


def brighten(png: bytes) -> bytes:
    """Lift shadows: LAB, gamma on the lightness, then CLAHE. Same width and height."""
    bgr = _decode(png)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lightness, a, b = cv2.split(lab)
    # A gamma below 1 raises dark values a lot and bright values hardly at all.
    curve = np.array([round(255 * (i / 255) ** GAMMA) for i in range(256)], dtype=np.uint8)
    lightness = cv2.LUT(lightness, curve)
    clahe = cv2.createCLAHE(clipLimit=CLAHE_CLIP_LIMIT, tileGridSize=CLAHE_TILES)
    lightness = clahe.apply(lightness)
    result = cv2.cvtColor(cv2.merge((lightness, a, b)), cv2.COLOR_LAB2BGR)
    assert result.shape == bgr.shape
    return _encode(result)


def rate_quality(png: bytes, source_kind: str = "photo") -> dict:
    """{"blur": 0-1, "dark_share": 0-1, "notes": [...]} for the working image.

    Notes advise. They never refuse an upload.
    """
    gray = cv2.cvtColor(_decode(png), cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    longest = max(width, height)
    if longest > QUALITY_SIZE:
        factor = QUALITY_SIZE / longest
        size = (max(1, round(width * factor)), max(1, round(height * factor)))
        small = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    else:
        small = gray  # never enlarge: enlarging adds blur of its own
    blur = float(np.clip(blur_effect(small), 0.0, 1.0))
    dark_share = float(np.count_nonzero(gray < DARK_LEVEL) / gray.size)

    what = "photo" if source_kind == "photo" else "drawing"
    notes = []
    if blur > BLUR_LIMIT:
        notes.append(f"This {what} is blurred. Borders will be harder to place.")
    if source_kind == "photo" and dark_share > DARK_SHARE_LIMIT:
        notes.append(
            'Much of this photo is in deep shadow. Use "Brighten shadows" to see the borders there.'
        )
    return {"blur": round(blur, 3), "dark_share": round(dark_share, 3), "notes": notes}
