"""Free data sources, one small class each, and one list of them.

API-11 adds the photo side. Adding a state or country means one class, one entry in
PHOTO_SOURCES and one test.
"""

from app.sources.base import (
    PhotoFound,
    PhotoSource,
    SourceDown,
)

# The real photo sources (KyFromAbove, New Jersey, Missouri, Vermont, Palm Beach,
# Florida) are ported from the old code once it is available; see docs/PROGRESS.md.
PHOTO_SOURCES: list[PhotoSource] = []

__all__ = ["PHOTO_SOURCES", "PhotoFound", "PhotoSource", "SourceDown"]
