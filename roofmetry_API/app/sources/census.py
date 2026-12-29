"""US Census geocoder: reads a typed US address and says roughly where it is.

Written from https://geocoding.geo.census.gov/geocoder/Geocoding_Services_API.html
The position is worked out along the street from the range of house numbers, so it is
never at the house itself: always `approximate`.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass

from app.sources import http
from app.sources.base import SourceDown
from app.sources.streets import DIRECTIONS

URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
TIMEOUT_S = 20.0


@dataclass(frozen=True)
class CensusMatch:
    label: str
    number: str
    street: str
    lon: float
    lat: float


def _nice(text: str) -> str:
    """ "E SHORT ST" as "E Short St"."""
    return " ".join(w if w in DIRECTIONS.values() else w.capitalize() for w in text.split())


class CensusGeocoder:
    name = "us-census"
    offers = ("addresses",)
    area = "United States"
    licence = "Public domain"
    attribution = "U.S. Census Bureau"

    def __init__(self, get: Callable[..., tuple[bytes, str]] = http.get) -> None:
        self._get = get

    def search(self, text: str) -> list[CensusMatch]:
        """Every match, in the order of the service. [] when it knows none."""
        params = {"address": text, "benchmark": "Public_AR_Current", "format": "json"}
        data, _ = self._get(self.name, URL, params, TIMEOUT_S)
        try:
            found = [self._match(m) for m in json.loads(data)["result"]["addressMatches"]]
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            raise SourceDown(self.name) from None  # not an answer we understand
        return list(dict.fromkeys(found))

    @staticmethod
    def _match(m: dict) -> CensusMatch:
        parts = m["addressComponents"]
        number = m["matchedAddress"].split()[0]
        names = ("preQualifier", "preDirection", "preType", "streetName")
        names += ("suffixType", "suffixDirection", "suffixQualifier")
        street = " ".join(parts[n] for n in names if parts.get(n))
        place = f"{parts['state']} {parts.get('zip') or ''}".strip()
        return CensusMatch(
            label=f"{number} {_nice(street)}, {_nice(parts['city'])}, {place}",
            number=number,
            street=street,
            lon=float(m["coordinates"]["x"]),
            lat=float(m["coordinates"]["y"]),
        )
