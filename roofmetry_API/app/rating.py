"""Rating the aerial photos of one roof, and picking the best (API-12).

First the map outline of the building is lined up with the photo: photos are corrected at
ground level, so a roof can appear a metre or two away from its place on the map. Then the
photo is rated on this roof only, above all on how clearly its borders can be seen.

Plain functions on pixels: no files, no database, no web.
"""

import math
from dataclasses import asdict, dataclass
from datetime import date
from itertools import pairwise

import cv2
import numpy as np

from app.engine.edge_check import read_edges, strip_half_width
from app.grid import Grid, building_rings
from app.imaging import quality_from_gray

# --- points and limits. STARTING VALUES THAT NOBODY HAS TESTED ON REAL ROOFS. -----------
# Compare them with your own eyes: scripts/rate_photos.py.
POINTS_BORDERS = 60
POINTS_LIGHT = 20
POINTS_DETAIL = 10
POINTS_AGE = 10
DARK_NONE_LEFT = 0.40  # no points for light at this share of dark roof
DETAIL_FULL_M = 0.075  # original pixel with full marks
DETAIL_NONE_M = 0.35  # and with none; coarser is not usable
AGE_NONE_YEARS = 8.0  # no points for age; older is not usable
MAX_MISSING = 0.01  # share of the roof that may be missing from the photo
MAX_BLUR = 0.75
CLOSE_SCORE = 3  # scores this close count as equal: the newer photo wins

MAX_SHIFT_M = 3.0  # how far the roof may be from its map position
MIN_MATCH = 1.3  # below this there is no clear fit, and no shift is used
# The best place must fit this much better than any place further away than RIVAL_M: shadows
# and trees often offer several. Seen on three real roofs in eight photos: right ones 1.09 to
# 1.56, wrong ones up to 1.06.
CLEAR_FIT = 1.07
RIVAL_M = 0.8
PIECE_M = 3.0  # shadow along the border is read in pieces of about this length
# Map outlines are rough, so a border may be this far beside it. Keep it small: with 0.5 m
# there are so many places to look that leaves pass as a clear border by chance.
OUTLINE_SLACK_M = 0.15

# Reasons shown to the person. They explain; they do not change the score.
REASON_BORDER_SHARE = 0.25  # share of the border in shadow, or without a clear line
REASON_TREES = 0.10
REASON_COARSE_M = 0.20
REASON_OLD_YEARS = 5.0
# Leaves are bright in infrared. Seen on six real photos: evergreens and grass 0.4 to 0.8;
# dark shingles and shadow up to 0.35, but dark in infrared.
LEAF_NDVI = 0.35  # (infrared - red) / (infrared + red)
LEAF_INFRARED = 90  # of 255; leaves in deep shadow are not counted

NO_OUTLINE_HALF_M = 6.0  # without a map outline: the square around the place that is rated


@dataclass(frozen=True)
class Rating:
    """The `rating` of a photo in the shared contract."""

    score: int
    usable: bool
    border_visible: float | None  # None when the building's outline is not known
    dark_share: float
    trees: float | None  # None when the photo has no infrared band
    blur: float | None
    shift_px: list[int]  # add this to a map position to find it on the photo
    match: float | None
    reasons: list[str]

    def as_json(self) -> dict:
        return asdict(self)


# --- lining up --------------------------------------------------------------------------


def find_shift(
    gray: np.ndarray, rings: list[np.ndarray], m_per_px: float, source_m_per_px: float
) -> tuple[tuple[int, int], float]:
    """The shift (right, down) in pixels that best puts the outline on lines in the photo,
    and how much better it fits there than on average. 1.0: no better, or another place fits
    nearly as well, so nobody can tell which is right."""
    points, normals = _along(rings, step=max(1.0, 0.1 / m_per_px))
    reach = max(1, round(MAX_SHIFT_M / m_per_px))
    x0, y0 = np.floor(points.min(axis=0)).astype(int) - reach - 2
    x1, y1 = np.ceil(points.max(axis=0)).astype(int) + reach + 3
    # Only the part around the building, with its edge repeated where the photo ends.
    height, width = gray.shape
    cols = np.clip(np.arange(x0, x1), 0, width - 1)
    rows = np.clip(np.arange(y0, y1), 0, height - 1)
    part = gray[np.ix_(rows, cols)].astype(np.float32)
    # Look for lines as wide as one pixel of the original photo; finer is only noise.
    part = cv2.GaussianBlur(part, (0, 0), max(1.0, 0.6 * source_m_per_px / m_per_px))
    gx = cv2.Sobel(part, cv2.CV_32F, 1, 0) / 8
    gy = cv2.Sobel(part, cv2.CV_32F, 0, 1) / 8
    # Cut off the strongest steps, so one white van does not outweigh a whole roof.
    cap = float(np.percentile(np.hypot(gx, gy), 90))
    if cap <= 0:
        return (0, 0), 1.0
    at = np.round(points - (x0, y0) - 0.5).astype(int)

    def fit(shifts: np.ndarray) -> np.ndarray:
        """Mean strength of lines running along the outline, for each shift."""
        out = np.empty(len(shifts))
        for i in range(0, len(shifts), 256):
            block = shifts[i : i + 256]
            px = at[None, :, 0] + block[:, None, 0]
            py = at[None, :, 1] + block[:, None, 1]
            across = np.abs(gx[py, px] * normals[:, 0] + gy[py, px] * normals[:, 1])
            out[i : i + 256] = np.minimum(across, cap).mean(axis=1) / cap
        return out

    coarse = max(1, reach // 30)
    line = np.arange(-reach, reach + 1, coarse)
    shifts = np.stack(np.meshgrid(line, line), axis=-1).reshape(-1, 2)
    fits = fit(shifts)
    # Between equals the smaller shift is likelier (at most 3% for the longest one).
    best = shifts[np.argmax(fits * (1 - 0.03 * np.hypot(*shifts.T) / reach))]
    around = np.arange(-coarse, coarse + 1)
    near = best + np.stack(np.meshgrid(around, around), axis=-1).reshape(-1, 2)
    near = near[np.abs(near).max(axis=1) <= reach]
    near_fits = fit(near)
    top = shifts[np.argmax(fits)]
    rivals = fits[np.hypot(*(shifts - top).T) * m_per_px > RIVAL_M]
    # Several neighbours often fit equally well; the middle of them is the best guess.
    equal = near[near_fits >= near_fits.max() * 0.99]
    found = np.round(equal.mean(axis=0)).astype(int)
    usual = float(fits.mean())
    match = float(near_fits.max()) / usual if usual > 0 else 1.0
    if len(rivals) and fits.max() < CLEAR_FIT * rivals.max():
        match = min(match, 1.0)
    return (int(found[0]), int(found[1])), match


def _along(rings: list[np.ndarray], step: float) -> tuple[np.ndarray, np.ndarray]:
    """Points along the outline, one every `step` pixels, and the direction across it."""
    points, normals = [], []
    for ring in rings:
        for a, b in pairwise([*ring, ring[0]]):
            length = math.hypot(*(b - a))
            if length < 1e-9:
                continue
            count = max(1, round(length / step))
            t = (np.arange(count) + 0.5) / count
            points.append(a + t[:, None] * (b - a))
            normals.append(np.tile([-(b - a)[1] / length, (b - a)[0] / length], (count, 1)))
    return np.concatenate(points), np.concatenate(normals)


def realign(
    rating: dict,
    gray: np.ndarray,
    rings: list[np.ndarray],
    m_per_px: float,
    source_m_per_px: float,
    outline_was_right: bool = False,
) -> dict:
    """The rating of a photo with its shift found again, on the borders of the roof faces (in
    pixels). Ridges and hips are often clear where trees hide the outer border. Without a clear
    fit, the one found with the map outline stays, if that outline was right."""
    shift, match = find_shift(gray, rings, m_per_px, source_m_per_px)
    fits = match >= MIN_MATCH
    if not fits and outline_was_right:
        return rating
    reasons = [r for r in rating.get("reasons", []) if r != "not_aligned"]
    return rating | {
        "shift_px": list(shift) if fits else [0, 0],
        "match": round(match, 2),
        "reasons": reasons if fits else [*reasons, "not_aligned"],
    }


# --- rating -----------------------------------------------------------------------------


def rate(
    rgb: np.ndarray,
    grid: Grid,
    building: dict | None,
    source_m_per_px: float,
    taken: date,
    today: date,
    covered: np.ndarray | None = None,
    infrared: np.ndarray | None = None,
) -> Rating:
    """Rate a photo drawn on the grid. `covered` marks where the photo has pixels."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    m = grid.m_per_px
    rings = building_rings(building, grid)
    match: float | None = None
    shift = (0, 0)
    borders: tuple[float, float] | None = None
    if rings:
        found, match = find_shift(gray, rings, m, source_m_per_px)
        if match >= MIN_MATCH:
            shift = found
        roof = [ring + np.array(shift, dtype=float) for ring in rings]
        borders = _read_borders(gray, roof, m, source_m_per_px)
    else:
        half = NO_OUTLINE_HALF_M / m
        cx, cy = grid.width_px / 2, grid.height_px / 2
        square = [(cx - half, cy - half), (cx + half, cy - half)]
        square += [(cx + half, cy + half), (cx - half, cy + half)]
        roof = [np.array(square)]

    mask = np.zeros(gray.shape, np.uint8)
    # Pixel i covers i to i + 1, so its centre is at i + 0.5.
    cv2.fillPoly(mask, [np.round(ring - 0.5).astype(np.int32) for ring in roof], 1)
    mask = mask.astype(bool)
    pixels = max(1, np.count_nonzero(mask))
    missing = 0.0 if covered is None else np.count_nonzero(mask & ~covered) / pixels

    dark_share, blur = light_and_blur(gray, mask, m, source_m_per_px)
    trees = _trees(rgb, infrared, mask, pixels)
    years = max(0.0, (today - taken).days / 365.25)

    border, in_shadow = borders if borders else (None, 0.0)
    hidden = 0.0 if border is None else 1 - border - in_shadow

    too_blurred = blur is not None and blur > MAX_BLUR
    usable = (
        missing <= MAX_MISSING
        and source_m_per_px <= DETAIL_NONE_M
        and not too_blurred
        and years <= AGE_NONE_YEARS
    )
    reasons = {
        "incomplete": missing > MAX_MISSING,
        "borders_in_shadow": in_shadow >= REASON_BORDER_SHARE,
        "borders_hidden": hidden >= REASON_BORDER_SHARE,
        "trees_over_roof": trees is not None and trees > REASON_TREES,
        "coarse": source_m_per_px > REASON_COARSE_M,
        "blurred": too_blurred,
        "old": years > REASON_OLD_YEARS,
        "no_outline": not rings,
        "not_aligned": match is not None and match < MIN_MATCH,
    }
    return Rating(
        score=points(border, dark_share, source_m_per_px, years),
        usable=usable,
        border_visible=None if border is None else round(border, 3),
        dark_share=round(dark_share, 3),
        trees=None if trees is None else round(trees, 3),
        blur=None if blur is None else round(blur, 3),
        shift_px=list(shift),
        match=None if match is None else round(match, 2),
        reasons=[code for code, applies in reasons.items() if applies],
    )


def points(border: float | None, dark_share: float, source_m_per_px: float, years: float) -> int:
    """The score, 0 to 100."""
    others = (
        POINTS_LIGHT * _falling(dark_share, 0.0, DARK_NONE_LEFT)
        + POINTS_DETAIL * _falling(source_m_per_px, DETAIL_FULL_M, DETAIL_NONE_M)
        + POINTS_AGE * _falling(years, 0.0, AGE_NONE_YEARS)
    )
    if border is None:  # borders cannot be judged: the other parts count for everything
        return round(others * 100 / (POINTS_LIGHT + POINTS_DETAIL + POINTS_AGE))
    return round(POINTS_BORDERS * border + others)


def _falling(value: float, full: float, none: float) -> float:
    """1 at `full`, 0 at `none`, a straight line in between."""
    return min(1.0, max(0.0, (none - value) / (none - full)))


def _read_borders(
    gray: np.ndarray, roof: list[np.ndarray], m: float, source_m: float
) -> tuple[float, float] | None:
    """Share of the border that is clear, and share that lies in shadow. None when every
    side is too short to check.

    Clear: the API-7 check on every whole side. Never on short pieces, where leaves look
    like a border by chance. The outline comes from a map and is rough, so each side is
    also tried a little further in and out: the question is whether a border can be SEEN
    there, not whether the map is right. Shadow is only brightness, so it can be read in
    short pieces, and half a side in shadow counts as half."""
    half = strip_half_width(m, source_m)
    reach = OUTLINE_SLACK_M / m
    offsets = np.linspace(-reach, reach, 2 * math.ceil(reach / 3) + 1)
    sides, pieces = [], []
    lengths = []
    for ring in roof:
        for a, b in pairwise([*ring, ring[0]]):
            length = max(math.hypot(*(b - a)), 1e-9)
            across = np.array([-(b - a)[1], (b - a)[0]]) / length
            lengths.append(length)
            sides += [(tuple(a + across * o), tuple(b + across * o)) for o in offsets]
            count = max(1, round(length * m / PIECE_M))
            ends = a + np.linspace(0, 1, count + 1)[:, None] * (b - a)
            pieces += [(tuple(p), tuple(q)) for p, q in pairwise(ends)]
    read = read_edges(gray, sides, half)
    total = clear = 0.0
    for i, length in enumerate(lengths):
        tried = read[i * len(offsets) : (i + 1) * len(offsets)]
        if tried[0] is None:
            continue  # too short to check
        total += length
        clear += length * any(r.unclear is None for r in tried)
    parts = [
        (math.dist(*s), r) for s, r in zip(pieces, read_edges(gray, pieces, half), strict=True) if r
    ]
    if not total or not parts:
        return None
    dark = sum(n for n, r in parts if r.unclear == "shadow") / sum(n for n, _ in parts)
    return clear / total, dark


def light_and_blur(
    gray: np.ndarray, mask: np.ndarray, m: float, source_m: float
) -> tuple[float, float | None]:
    """The API-3 check on the roof, at the size of the ORIGINAL pixels: a photo that was
    enlarged onto the grid would always look blurred."""
    x, y, w, h = cv2.boundingRect(mask.astype(np.uint8))
    if w == 0 or h == 0:
        return 0.0, None
    crop, roof = gray[y : y + h, x : x + w], mask[y : y + h, x : x + w]
    factor = min(1.0, m / source_m)
    if factor < 1:
        size = (max(1, round(w * factor)), max(1, round(h * factor)))
        crop = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
        roof = cv2.resize(roof.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST) > 0
    quality = quality_from_gray(crop, "photo", roof)
    return quality["dark_share"] or 0.0, quality["blur"]


def _trees(
    rgb: np.ndarray, infrared: np.ndarray | None, mask: np.ndarray, pixels: int
) -> float | None:
    if infrared is None:
        return None
    red = rgb[:, :, 0][mask].astype(np.float32)
    near = infrared[mask].astype(np.float32)
    leaves = (near >= LEAF_INFRARED) & (near - red > LEAF_NDVI * (near + red))
    return float(np.count_nonzero(leaves) / pixels)


# --- picking ----------------------------------------------------------------------------


def pick_best(photos: list[tuple[Rating, date]]) -> int | None:
    """Position of the photo to use: the usable one with the highest score, and the newest
    of those within 3 points of it. None when none is usable: a person decides."""
    usable = [i for i, (rating, _) in enumerate(photos) if rating.usable]
    if not usable:
        return None
    top = max(photos[i][0].score for i in usable)
    close = [i for i in usable if photos[i][0].score >= top - CLOSE_SCORE]
    return max(close, key=lambda i: (photos[i][1], photos[i][0].score))


def pick_anyway(photos: list[tuple[Rating, date]]) -> int | None:
    """The best photo when `pick_best` finds none good enough, so that a roof can always be
    seen and measured. One that shows the whole roof comes before one with a part missing;
    then the highest score, then the newest. None only when there is no photo at all."""
    if not photos:
        return None

    def worth(i: int) -> tuple[bool, int, date]:
        rating, taken = photos[i]
        return "incomplete" not in rating.reasons, rating.score, taken

    return max(range(len(photos)), key=worth)
