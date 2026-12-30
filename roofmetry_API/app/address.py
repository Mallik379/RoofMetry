"""The address flow before a project exists: find the place, its buildings and a photo."""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import lru_cache

import cv2

from app.grid import GeoImage, Grid, draw_on_grid
from app.photos import GIVE_UP_AFTER
from app.sources.base import PhotosDown, PhotoSource, SourceDown
from app.sources.census import CensusGeocoder, CensusMatch
from app.sources.overture import Building, Overture

PHOTO_PX = 1200
PHOTO_M = 160.0  # shows everything within 60 m, and a building's far side
BUILDINGS_WITHIN_M = 60.0
MOST_EXACT_LOOKUPS = 5  # each may read a few megabytes

# "12 Main St", "12-14 Main St", "N6W23001 Bluemound Rd", but not "5th Avenue".
_HOUSE_NUMBER = re.compile(
    r"^\s*(?!\d+(?:st|nd|rd|th)\b)(?:[NSEW]\s?\d+\s?[NSEW])?\d", re.IGNORECASE
)

EXACT_DOWN = (
    "Exact house positions cannot be looked up right now. These positions are along the street."
)
MANY_MATCHES = "Many places match. Add the city or ZIP code to get the exact position of the house."


@dataclass(frozen=True)
class Place:
    label: str
    match: str  # "exact" or "approximate"
    lon: float
    lat: float
    attribution: str


@dataclass(frozen=True)
class QuickPhoto:
    jpeg: bytes
    attribution: str
    rough: bool = False  # good enough to pick the building and for a rough estimate
    # Why there is only a rough one: "server_down" or "no_better". None for a good photo.
    rough_because: str | None = None


def has_house_number(text: str) -> bool:
    return _HOUSE_NUMBER.match(text) is not None


def quick_grid(lon: float, lat: float) -> Grid:
    return Grid(lon, lat, PHOTO_M / PHOTO_PX, PHOTO_PX, PHOTO_PX)


def as_jpeg(picture: GeoImage, grid: Grid) -> bytes:
    drawn = cv2.cvtColor(draw_on_grid(picture, grid), cv2.COLOR_RGB2BGR)
    return cv2.imencode(".jpg", drawn, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()


class AddressFinder:
    def __init__(
        self,
        geocoder: CensusGeocoder,
        overture: Overture,
        photos: list[PhotoSource],
        rough: PhotoSource | None = None,
    ) -> None:
        self.geocoder = geocoder
        self.overture = overture
        self.photos = photos
        self.rough = rough  # the last choice: only asked when no other source has a photo
        self._good = lru_cache(maxsize=32)(self._photo)  # a source that is down is not kept
        self._backup = lru_cache(maxsize=32)(self._rough_photo)

    def search(self, text: str) -> tuple[list[Place], str | None]:
        """Every place that matches, and a note when exact positions are missing."""
        matches = self.geocoder.search(text)
        if not matches:
            return [], None
        if len(matches) > MOST_EXACT_LOOKUPS:
            return [self._approximate(m) for m in matches], MANY_MATCHES
        with ThreadPoolExecutor(len(matches)) as pool:
            looked_up = list(pool.map(self._exact, matches))
        places: list[Place] = []
        for match, exact in zip(matches, looked_up, strict=True):
            places += exact or [self._approximate(match)]
        note = EXACT_DOWN if any(exact is None for exact in looked_up) else None
        return list(dict.fromkeys(places)), note

    def _approximate(self, m: CensusMatch) -> Place:
        return Place(m.label, "approximate", m.lon, m.lat, self.geocoder.attribution)

    def _exact(self, m: CensusMatch) -> list[Place] | None:
        """Overture's positions of the house; [] when it has none, None when it is down."""
        try:
            houses = self.overture.houses(m.number, m.street, m.lon, m.lat)
        except SourceDown:
            return None
        several = len(houses) > 1
        places = []
        for house in houses:
            label = f"{m.label} (unit {house.unit})" if several and house.unit else m.label
            places.append(Place(label, "exact", house.lon, house.lat, "Overture Maps Foundation"))
        return places

    def buildings(self, lon: float, lat: float) -> list[Building]:
        return self.overture.buildings(quick_grid(lon, lat), lon, lat, BUILDINGS_WITHIN_M)

    def buildings_and_photo(
        self, lon: float, lat: float
    ) -> tuple[list[Building], QuickPhoto | None]:
        with ThreadPoolExecutor(2) as pool:  # both take seconds: ask at the same time
            buildings = pool.submit(self.buildings, lon, lat)
            photo = pool.submit(self.photo, lon, lat)
            return buildings.result(), photo.result()

    def photo(self, lon: float, lat: float) -> QuickPhoto | None:
        """The quick photo: a good one first, the rough national one last. None when nobody
        has one. PhotosDown when none was found but a source did not answer."""
        down: PhotosDown | None = None
        try:
            good = self._good(lon, lat)
            if good is not None:
                return good
        except PhotosDown as error:
            down = error
        try:
            rough = self._backup(lon, lat)
        except SourceDown:
            raise down or PhotosDown(self.rough) from None
        if rough is not None:
            return replace(rough, rough_because="server_down" if down else "no_better")
        if down is not None:
            raise down
        return None

    def _rough_photo(self, lon: float, lat: float) -> QuickPhoto | None:
        if self.rough is None or not self.rough.covers(lon, lat):
            return None
        grid = quick_grid(lon, lat)
        for item in self.rough.list_photos(lon, lat, grid):
            picture = self.rough.fetch(item, grid)
            if picture is not None:
                return QuickPhoto(as_jpeg(picture, grid), self.rough.attribution, rough=True)
        return None

    def _photo(self, lon: float, lat: float) -> QuickPhoto | None:
        """The first photo of the place; None when no source has one. PhotosDown when
        none was found but a source that covers the place did not answer."""
        grid = quick_grid(lon, lat)
        down: PhotoSource | None = None
        for source in self.photos:
            if not source.covers(lon, lat):
                continue
            failed = 0
            try:
                listed = source.list_photos(lon, lat, grid)
            except SourceDown:
                down = source
                continue
            for item in sorted(listed, key=lambda f: f.captured_to, reverse=True):
                try:
                    picture = source.fetch(item, grid)
                except SourceDown:
                    down = source
                    failed += 1
                    if failed == GIVE_UP_AFTER:
                        break
                    continue
                if picture is None:
                    continue
                return QuickPhoto(as_jpeg(picture, grid), source.attribution)
        if down is not None:
            raise PhotosDown(down)
        return None
