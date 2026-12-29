"""What every free source says about itself, and the photo side of it."""

from dataclasses import dataclass, field
from datetime import date

from app.grid import GeoImage, Grid


class SourceDown(Exception):
    """The source could not be reached or answered with an error. Never means "no data
    here": that is an empty list.

    `found` holds the photos of the parts that did answer, when only a part is down."""

    def __init__(self, message: str = "", found: "list[PhotoFound] | None" = None):
        super().__init__(message)
        self.found = found or []


class NoPhotoHere(Exception):
    """The source answered, but the listed photo is empty at the building."""


@dataclass(frozen=True)
class PhotoFound:
    """One photo a source has of a place, before it is downloaded."""

    source: str  # the source's name
    ref: str  # whatever the source needs to fetch it again (layer, year, url)
    captured_from: date
    captured_to: date
    label: str = ""  # such as "KyFromAbove 2024"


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

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage:
        """Download the part of the photo the grid needs, in its own projection.
        Raises SourceDown when the source cannot answer, NoPhotoHere when the photo turns
        out to be empty at the building."""
        raise NotImplementedError
