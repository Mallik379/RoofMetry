"""Ask the real photo sources (API-11). The automated tests never use the internet; this
script does.

    uv run python scripts/check_sources.py [folder for the pictures]

For one public place per source it lists the photos, downloads them and draws them on
the grid. It changes nothing in the database. Exit code 1 when a source failed.
"""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2

from app.grid import grid_for
from app.photos import collect
from app.sources import PHOTO_SOURCES

PLACES = {
    "KyFromAbove": (-84.5040, 38.0497),
    "NJ Office of GIS": (-74.7699, 40.2204),
    "Missouri MSDIS": (-92.3290, 38.9517),
    "Vermont VCGI": (-72.5806, 44.2624),
    "Palm Beach County": (-80.0534, 26.7153),
    "Florida DEP / FDOT": (-84.2807, 30.4383),
}


def check(source) -> tuple[bool, str]:
    lon, lat = PLACES[source.name]
    grid = grid_for(lon, lat, None)
    start = time.monotonic()
    got = collect(lon, lat, grid, [source], waits=(1.0,))
    lines = []
    for photo in got.photos:
        lines.append(
            f"    {photo.found.label}: {photo.found.captured_from} to {photo.found.captured_to}, "
            f"{photo.source_m_per_px * 100:.1f} cm per pixel"
        )
        if len(sys.argv) > 1:
            folder = Path(sys.argv[1])
            folder.mkdir(parents=True, exist_ok=True)
            name = photo.found.label.replace("/", "-").replace(" ", "_")
            (folder / f"{name}.png").write_bytes(photo.png)
    ok = bool(got.photos) and not got.down
    state = "ok" if ok else "DOWN" if got.down else "NO PHOTO"
    return ok, "\n".join([f"{state:8} {source.name} ({time.monotonic() - start:.0f} s)", *lines])


def main() -> int:
    cv2.setNumThreads(2)
    with ThreadPoolExecutor(len(PHOTO_SOURCES)) as pool:
        results = list(pool.map(check, PHOTO_SOURCES))
    print("\n".join(text for _, text in results))
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
