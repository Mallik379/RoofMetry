"""Free data sources, one small class each, and one list of them.

API-11 adds the photo side. Adding a state or country means one source (see
`states.py`), one entry in PHOTO_SOURCES and one test.
"""

from app.sources.base import (
    NoPhotoHere,
    PhotoFound,
    PhotoSource,
    SourceDown,
)
from app.sources.states import FLORIDA, KENTUCKY, MISSOURI, NEW_JERSEY, PALM_BEACH, VERMONT

PHOTO_SOURCES: list[PhotoSource] = [
    KENTUCKY,
    NEW_JERSEY,
    MISSOURI,
    VERMONT,
    PALM_BEACH,
    FLORIDA,
]

__all__ = ["PHOTO_SOURCES", "NoPhotoHere", "PhotoFound", "PhotoSource", "SourceDown"]
