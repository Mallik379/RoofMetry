"""One quick photo of a place, to click on before a project exists.

Only sources whose detail is good enough to measure on later belong here, so "no photo"
is said before a project is created. API-11 adds the other states.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np
from pyproj import Transformer

from app.grid import GeoImage, Grid
from app.sources import http
from app.sources.base import SourceDown

TIMEOUT_S = 40.0


@dataclass
class QuickPhotoSource:
    """A map service of the ArcGIS ImageServer kind, asked for one small picture."""

    name: str
    area: str
    licence: str
    attribution: str
    url: str
    bounds: tuple[float, float, float, float]  # west, south, east, north
    offers: tuple[str, ...] = ("quick photo",)
    get: Callable[..., tuple[bytes, str]] = field(default=http.get, repr=False)

    def covers(self, lon: float, lat: float) -> bool:
        west, south, east, north = self.bounds
        return west <= lon <= east and south <= lat <= north

    def photo(self, grid: Grid) -> GeoImage | None:
        """The picture under the grid, or None when the source has nothing there.
        Raises SourceDown when it cannot answer."""
        to_map = Transformer.from_crs(grid.crs, "EPSG:3857", always_xy=True)
        px = np.array([0, grid.width_px, grid.width_px, 0])
        py = np.array([0, 0, grid.height_px, grid.height_px])
        x, y = to_map.transform(*grid.pixel_to_metres(px, py))
        left, right, low, high = min(x) - 1, max(x) + 1, min(y) - 1, max(y) + 1
        width, height = grid.width_px, grid.height_px
        params = {
            "bbox": f"{left},{low},{right},{high}",
            "bboxSR": "3857",
            "imageSR": "3857",
            "size": f"{width},{height}",
            "bandIds": "0,1,2",
            "format": "jpgpng",  # a PNG with see-through pixels where there is no photo
            "f": "image",
        }
        data, _ = self.get(self.name, self.url, params, TIMEOUT_S)
        picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        if picture is None or picture.ndim != 3:
            raise SourceDown(self.name)  # an error page instead of a picture
        if picture.shape[2] == 4:
            h, w = picture.shape[:2]
            middle = picture[h // 4 : h - h // 4, w // 4 : w - w // 4, 3]
            if (middle > 0).mean() < 0.5:
                return None
        rgb = cv2.cvtColor(picture[:, :, :3], cv2.COLOR_BGR2RGB)
        # The service may widen the box to keep pixels square; ours is square to < 0.1%.
        step_x, step_y = (right - left) / rgb.shape[1], (high - low) / rgb.shape[0]
        return GeoImage(rgb, "EPSG:3857", (step_x, 0.0, left, 0.0, -step_y, high))


KENTUCKY = QuickPhotoSource(
    name="kyfromabove-ortho-p3",
    area="Kentucky",
    licence="State open data",
    attribution="Commonwealth of Kentucky, KyFromAbove",
    url="https://kyraster.ky.gov/arcgis/rest/services/ImageServices/"
    "Ky_KYAPED_Phase3_3IN_WGS84WM/ImageServer/exportImage",
    bounds=(-89.6, 36.45, -81.9, 39.2),
)

QUICK_PHOTO_SOURCES: list[QuickPhotoSource] = [KENTUCKY]
