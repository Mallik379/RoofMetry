"""Made-up photos in real map projections, for API-11 tests (no internet)."""

import numpy as np
from pyproj import Geod, Transformer

from app.grid import GeoImage

CENTRE = (-84.5, 38.05)  # Lexington, Kentucky
GEOD = Geod(ellps="WGS84")


def building(width_m: float = 20.0, depth_m: float = 12.0, turn_deg: float = 0.0) -> list:
    """Corners (lon, lat) of a rectangle with true ground sizes around CENTRE, found
    with geodesic distances (independent of the grid code)."""
    corners = []
    for dx, dy in ((-1, 1), (1, 1), (1, -1), (-1, -1)):  # NW, NE, SE, SW before turning
        east, north = dx * width_m / 2, dy * depth_m / 2
        distance = float(np.hypot(east, north))
        azimuth = float(np.degrees(np.arctan2(east, north))) + turn_deg
        lon, lat, _ = GEOD.fwd(CENTRE[0], CENTRE[1], azimuth, distance)
        corners.append((lon, lat))
    return corners


def geojson(corners: list) -> dict:
    return {"type": "Polygon", "coordinates": [[list(c) for c in [*corners, corners[0]]]]}


def photo_with_dots(
    crs: str, pixel: float, corners: list, size_m: float = 70.0, sigma_px: float = 1.5
) -> GeoImage:
    """A dark photo in `crs` with `pixel` projected units per pixel, with a bright round
    dot exactly at each corner (drawn analytically at sub-pixel positions)."""
    to_crs = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    cx, cy = to_crs.transform(*CENTRE)
    n = int(size_m / pixel) if crs != "EPSG:3857" else int(size_m / pixel / 0.787)
    left, top = cx - n * pixel / 2, cy + n * pixel / 2
    transform = (pixel, 0.0, left, 0.0, -pixel, top)
    cols, rows = np.meshgrid(np.arange(n) + 0.5, np.arange(n) + 0.5)
    value = np.zeros((n, n))
    for lon, lat in corners:
        x, y = to_crs.transform(lon, lat)
        c, r = (x - left) / pixel, (top - y) / pixel
        value += np.exp(-((cols - c) ** 2 + (rows - r) ** 2) / (2 * sigma_px**2))
    gray = np.clip(20 + 230 * value, 0, 255).astype(np.uint8)
    return GeoImage(np.dstack([gray, gray, gray]), crs, transform)


def dot_centre(image: np.ndarray, x: float, y: float, reach: int = 12) -> tuple[float, float]:
    """Brightness-weighted centre of the dot near (x, y), in continuous pixel positions."""
    gray = image[..., 0].astype(float) - 20
    x0, y0 = int(x) - reach, int(y) - reach
    patch = np.clip(gray[y0 : y0 + 2 * reach + 1, x0 : x0 + 2 * reach + 1], 0, None)
    ys, xs = np.mgrid[0 : patch.shape[0], 0 : patch.shape[1]]
    total = patch.sum()
    return (x0 + (xs * patch).sum() / total + 0.5, y0 + (ys * patch).sum() / total + 0.5)
