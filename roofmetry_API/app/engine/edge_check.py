"""Shadow and hidden-edge check (API-7).

For each edge, read a strip of the grey working image across the line and decide
whether a border can be seen there. The check FLAGS edges; it never moves a corner.

Be honest about its limits: the edge of a shadow is also a clear line, so a border
placed on a shadow by mistake is not flagged. A clear result is not proof.

Plain functions on a grey pixel array: no files, no database.
"""

import math
from dataclasses import dataclass

import cv2
import numpy as np

# --- limits. Starting values that nobody has tested on real photos. -----------------
# Tune them with scripts/edge_check.py.
MIN_EDGE_PX = 8  # shorter edges are not checked
STRIP_HALF_PX = 7  # pixels read on each side of the line
MIN_SOURCE_PX = 3  # address photos: at least this many original-photo pixels per side
END_SKIP = 0.08  # share skipped at both ends, where other edges meet
ALONG_HALF_PX = 4  # smoothing along the edge (a 9-pixel running mean): a border is
#                   continuous, leaves and grain are not
STEP_SEARCH_PX = 2  # the step may be this far from the drawn line
STEP_WINDOW_PX = 3  # pixels averaged on each side of a step
SHADOW_MEDIAN = 55  # "shadow" when the strip's median is below this (of 255)
STEP_MIN = 14  # a brightness step of at least this counts as a line
CLEAR_SHARE = 0.60  # "no_clear_line" when less than this share of the edge has a step


@dataclass(frozen=True)
class EdgeImage:
    """The grey working image, and whether it is a photo (drawings are never checked)."""

    gray: np.ndarray  # uint8, height × width
    source_kind: str  # "photo" or "drawing"


@dataclass(frozen=True)
class EdgeReading:
    median: float  # median brightness of the strip
    clear_share: float  # share of the edge with a brightness step across it
    unclear: str | None  # None, "shadow" or "no_clear_line"


def strip_half_width(m_per_px: float | None, source_m_per_px: float | None) -> int:
    """7 pixels, or in an address project at least 3 pixels of the original photo."""
    if m_per_px and source_m_per_px and source_m_per_px > m_per_px:
        return max(STRIP_HALF_PX, math.ceil(MIN_SOURCE_PX * source_m_per_px / m_per_px))
    return STRIP_HALF_PX


def read_edge(
    gray: np.ndarray, a: tuple[float, float], b: tuple[float, float], half: int = STRIP_HALF_PX
) -> EdgeReading | None:
    """Both measures for one edge, or None when it is too short to check."""
    return read_edges(gray, [(a, b)], half)[0]


Segment = tuple[tuple[float, float], tuple[float, float]]


def read_edges(
    gray: np.ndarray, segments: list[Segment], half: int = STRIP_HALF_PX
) -> list[EdgeReading | None]:
    """Both measures for every edge, in one pass over the image (fast for many edges).
    None for an edge too short to check."""
    readings: list[EdgeReading | None] = [None] * len(segments)
    rows_x, rows_y, ux_all, uy_all, which = [], [], [], [], []
    for i, (a, b) in enumerate(segments):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length <= MIN_EDGE_PX:
            continue
        count = max(2, round(length * (1 - 2 * END_SKIP)))
        along = np.linspace(END_SKIP * length, (1 - END_SKIP) * length, count)
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        rows_x.append(a[0] + along * ux)
        rows_y.append(a[1] + along * uy)
        ux_all.append(np.full(count, ux))
        uy_all.append(np.full(count, uy))
        which.append(np.full(count, i))
    if not which:
        return readings

    # One row of the strip per point along an edge, 2 * half + 1 pixels across it.
    seg = np.concatenate(which)
    cx, cy = np.concatenate(rows_x), np.concatenate(rows_y)
    nx, ny = -np.concatenate(uy_all), np.concatenate(ux_all)  # across the line
    across = np.arange(-half, half + 1, dtype=float)
    xs = cx[:, None] + across[None, :] * nx[:, None]
    ys = cy[:, None] + across[None, :] * ny[:, None]
    height, width = gray.shape
    inside = (xs >= 0) & (xs <= width - 1) & (ys >= 0) & (ys <= height - 1)
    strip = _sample(gray, xs, ys)

    ids, starts, counts = np.unique(seg, return_index=True, return_counts=True)
    position = {int(e): k for k, e in enumerate(ids)}

    # Median brightness per edge from a 256-level count of the pixels inside the image.
    levels = np.zeros((len(ids), 256), dtype=np.int64)
    k_of_row = np.repeat(np.arange(len(ids)), counts)
    np.add.at(
        levels,
        (np.broadcast_to(k_of_row[:, None], strip.shape)[inside], strip[inside].astype(np.int64)),
        1,
    )
    totals = levels.sum(axis=1)
    medians = (np.cumsum(levels, axis=1) >= ((totals + 1) // 2)[:, None]).argmax(axis=1)

    # Smooth along each edge: running mean over the rows of the same edge only.
    smooth = _running_mean(strip.astype(float), starts, counts, ALONG_HALF_PX)

    # A border is one line: the same brightness step (same side brighter) at the same
    # place all along the edge. Leaves make steps too, but they change place and side,
    # so the step is read at one position and in one direction for the whole edge,
    # whichever gives the most rows.
    row_inside = inside.all(axis=1)  # a row that leaves the image shows no line
    sums = np.concatenate([np.zeros((len(seg), 1)), np.cumsum(smooth, axis=1)], axis=1)
    win = STEP_WINDOW_PX
    best = np.zeros(len(ids))
    for shift in range(-STEP_SEARCH_PX, STEP_SEARCH_PX + 1):
        centre = half + shift
        start = max(0, centre - win)
        left = (sums[:, centre] - sums[:, start]) / (centre - start)
        right = (sums[:, centre + 1 + win] - sums[:, centre + 1]) / win
        step = right - left
        for found in (step >= STEP_MIN, -step >= STEP_MIN):
            hits = np.bincount(k_of_row, weights=found & row_inside, minlength=len(ids))
            best = np.maximum(best, hits / counts)

    for i, k in position.items():
        if totals[k] == 0:
            readings[i] = EdgeReading(median=0.0, clear_share=0.0, unclear="no_clear_line")
            continue
        median, share = float(medians[k]), float(best[k])
        if median < SHADOW_MEDIAN:
            unclear = "shadow"
        elif share < CLEAR_SHARE:
            unclear = "no_clear_line"
        else:
            unclear = None
        readings[i] = EdgeReading(median=median, clear_share=round(share, 3), unclear=unclear)
    return readings


def _sample(gray: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Bilinear reading at (xs, ys), edge pixels repeated past the border. OpenCV maps
    must stay below 32767 in each direction, so long lists are read in blocks."""
    flat_x, flat_y = xs.astype(np.float32).ravel(), ys.astype(np.float32).ravel()
    out = np.empty(flat_x.size, dtype=gray.dtype)
    block = 4096 * 4096
    for begin in range(0, flat_x.size, block):
        part = slice(begin, begin + block)
        n = flat_x[part].size
        cols = min(n, 4096)
        rows = -(-n // cols)
        mx = np.zeros(rows * cols, np.float32)
        my = np.zeros(rows * cols, np.float32)
        mx[:n], my[:n] = flat_x[part], flat_y[part]
        read = cv2.remap(
            gray,
            mx.reshape(rows, cols),
            my.reshape(rows, cols),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        out[part] = read.ravel()[:n]
    return out.reshape(xs.shape)


def _running_mean(
    values: np.ndarray, starts: np.ndarray, counts: np.ndarray, reach: int
) -> np.ndarray:
    """Mean over rows r - reach .. r + reach, never crossing into another edge (the window
    is cut short at an edge's ends)."""
    total = np.concatenate([np.zeros((1, values.shape[1])), np.cumsum(values, axis=0)])
    rows = np.arange(len(values))
    first = np.repeat(starts, counts)
    last = first + np.repeat(counts, counts)  # one past the edge's last row
    lo = np.maximum(rows - reach, first)
    hi = np.minimum(rows + reach + 1, last)
    return (total[hi] - total[lo]) / (hi - lo)[:, None]
