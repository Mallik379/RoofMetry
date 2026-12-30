"""What every free source says about itself, and the photo side of it."""

from dataclasses import dataclass, field
from datetime import date

import numpy as np

from app.grid import GeoImage, Grid


class SourceDown(Exception):
    """The source could not be reached or answered with an error. Never means "no data
    here": that is an empty list."""


class PhotosDown(SourceDown):
    """No photo could be had, because the source for this area is down."""

    def __init__(self, source: "PhotoSource") -> None:
        super().__init__(source.name)
        self.area = source.area.split(",")[0]  # such as "Florida"


@dataclass(frozen=True)
class PhotoFound:
    """One photo a source has of a place, before it is downloaded."""

    source: str  # the source's name
    ref: str  # whatever the source needs to fetch it again (layer, year, url)
    captured_from: date
    captured_to: date
    label: str = ""  # such as "KyFromAbove 2024"
    pixel_m: float = 0.0  # detail of the original photo; 0 when not known


@dataclass
class PhotoSource:
    """A free photo source. Subclasses fill in the facts and the two methods."""

    name: str = ""
    offers: tuple[str, ...] = ("photos",)
    area: str = ""  # in words, such as "Kentucky"
    pixel_m: float = 0.0  # its usual detail
    licence: str = ""
    attribution: str = ""  # the credit line shown under the photo
    bounds: tuple[float, float, float, float] = field(default=(-180.0, -90.0, 180.0, 90.0))

    def covers(self, lon: float, lat: float) -> bool:
        west, south, east, north = self.bounds
        return west <= lon <= east and south <= lat <= north

    def list_photos(self, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        """Every photo (every year) this source has of the place. [] when none.
        Raises SourceDown when the source cannot answer."""
        raise NotImplementedError

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage | None:
        """Download the part of the photo the grid needs, in its own projection, no finer
        than the grid needs. None when the photo turns out to be empty at this place.
        Raises SourceDown when the source cannot answer."""
        raise NotImplementedError

    def infrared(self, found: PhotoFound, grid: Grid, photo: GeoImage) -> np.ndarray | None:
        """The near-infrared band in the same pixels as `photo`, for finding leaves. None
        when there is none, or when it cannot be had right now: it is only advice."""
        return photo.infrared
