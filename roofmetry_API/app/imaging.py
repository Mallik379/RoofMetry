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
    return quality_from_gray(gray, source_kind)


def quality_from_gray(
    gray: np.ndarray, source_kind: str = "photo", mask: np.ndarray | None = None
) -> dict:
    """The same check on grey pixels. With a mask, dark_share counts only the masked
    pixels (the roof) and blur is measured on the masked area's bounding box."""
    if mask is not None:
        x0, y0, w, h = cv2.boundingRect(mask.astype(np.uint8))
        roof = int(np.count_nonzero(mask[y0 : y0 + h, x0 : x0 + w]))
        if roof == 0:
            return {"blur": None, "dark_share": None, "notes": []}
        crop = gray[y0 : y0 + h, x0 : x0 + w]
        dark = np.count_nonzero((crop < DARK_LEVEL) & mask[y0 : y0 + h, x0 : x0 + w])
        dark_share = float(dark / roof)
    else:
        crop = gray
        dark_share = float(np.count_nonzero(gray < DARK_LEVEL) / gray.size)
    height, width = crop.shape
    longest = max(width, height)
    if longest > QUALITY_SIZE:
        factor = QUALITY_SIZE / longest
        size = (max(1, round(width * factor)), max(1, round(height * factor)))
        small = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
    else:
        small = crop  # never enlarge: enlarging adds blur of its own
    blur = float(np.clip(blur_effect(small), 0.0, 1.0)) if min(small.shape) >= 2 else None

    what = "photo" if source_kind == "photo" else "drawing"
    where = "The roof" if mask is not None else f"This {what}"
    notes = []
    if blur is not None and blur > BLUR_LIMIT:
        notes.append(f"{where} is blurred. Borders will be harder to place.")
    if source_kind == "photo" and dark_share > DARK_SHARE_LIMIT:
        place = "the roof" if mask is not None else "this photo"
        notes.append(
            f'Much of {place} is in deep shadow. Use "Brighten shadows" to see the borders there.'
        )
    return {
        "blur": None if blur is None else round(blur, 3),
        "dark_share": round(dark_share, 3),
        "notes": notes,
    }
