"""Made-up photo sources for worker tests: real map projections, no internet."""

import os
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.grid import GeoImage, Grid
from app.sources import PhotoFound, PhotoSource, SourceDown
from tests.geophotos import building, photo_with_dots


@dataclass
class FakeSource(PhotoSource):
    years: tuple[int, ...] = ()
    crs: str = "EPSG:32616"
    pixel: float = 0.076
    fail_list: int = 0  # list_photos is down this many times first
    fail_fetch: int = 0  # every fetch is down this many times first
    always_down: bool = False
    calls: list[str] = field(default_factory=list)

    def list_photos(self, lon: float, lat: float, grid: Grid) -> list[PhotoFound]:
        self.calls.append("list")
        if self.always_down or self.calls.count("list") <= self.fail_list:
            raise SourceDown(self.name)
        return [
            PhotoFound(self.name, str(y), date(y, 4, 1), date(y, 4, 20), f"{self.name} {y}")
            for y in self.years
        ]

    def fetch(self, found: PhotoFound, grid: Grid) -> GeoImage:
        self.calls.append(f"fetch {found.ref}")
        if self.calls.count(f"fetch {found.ref}") <= self.fail_fetch:
            raise SourceDown(self.name)
        marker = os.environ.get("FAKE_SLOW_MARKER")
        if marker and sum(c.startswith("fetch") for c in self.calls) == 2:
            Path(marker).write_text(str(os.getpid()), encoding="utf-8")  # the real worker
            time.sleep(120)  # the test kills the worker here
        return photo_with_dots(self.crs, self.pixel, building())


def kentucky(**kw) -> FakeSource:
    return FakeSource(
        name="Fake state",
        area="Kentucky",
        attribution="Fake state imagery",
        licence="Test only",
        bounds=(-89.6, 36.5, -81.9, 39.2),
        **kw,
    )


def county(**kw) -> FakeSource:
    return FakeSource(
        name="Fake county",
        area="One county",
        attribution="Fake county",
        licence="Test only",
        crs="EPSG:3857",
        pixel=0.15,
        bounds=(-84.7, 37.9, -84.3, 38.2),
        **kw,
    )


# For `python -m app.worker --sources tests.fake_sources:SOURCES`
SOURCES = [kentucky(years=(2022, 2024, 2019)), county(years=(2023,))]
