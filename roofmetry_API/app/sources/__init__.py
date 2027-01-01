"""Free data sources, one small class each, and one list of them.

Adding a state or country means one class or entry, one line in PHOTO_SOURCES
(app/sources/states.py) and one test.
"""

from app.sources.base import PhotoFound, PhotoSource, SourceDown
from app.sources.states import PHOTO_SOURCES, ROUGH_PHOTOS, photo_sources

__all__ = [
    "PHOTO_SOURCES",
    "ROUGH_PHOTOS",
    "PhotoFound",
    "PhotoSource",
    "SourceDown",
    "photo_sources",
]
