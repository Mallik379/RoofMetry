"""Ask every live photo source for a public place in its area and save what it answers.

    uv run python scripts/check_photos.py                 # all sources
    uv run python scripts/check_photos.py --only vermont --save photos/

The automated tests never use the internet; this script does.
"""

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.grid import draw_on_grid, grid_for
from app.sources import PHOTO_SOURCES, SourceDown

PLACES = {  # town halls and other public buildings
    "kyfromabove-ortho": (-84.4956, 38.0448),
    "njogis-ortho": (-74.7701, 40.2202),
    "missouri-msdis-ortho": (-93.2923, 37.2090),
    "vermont-vcgi-ortho": (-73.2121, 44.4759),
    "palm-beach-county-ortho": (-80.0534, 26.7153),
    "florida-fdot-ortho": (-81.3792, 28.5384),
}


def check(source, newest: int, save: Path | None) -> tuple[bool, list[str]]:
    lon, lat = PLACES[source.name]
    grid = grid_for(lon, lat, None)
    lines = [f"{source.name} ({source.area})"]
    started = time.monotonic()
    try:
        listed = source.list_photos(lon, lat, grid)
    except SourceDown:
        return False, [*lines, "  DOWN while listing"]
    listed.sort(key=lambda f: f.captured_to, reverse=True)
    lines.append(f"  {len(listed)} photos listed in {time.monotonic() - started:.1f} s")
    seen = failed = 0
    for found in listed:
        if seen == newest or failed == 2:
            break
        started = time.monotonic()
        try:
            photo = source.fetch(found, grid)
        except SourceDown:
            failed += 1
            lines.append(f"  DOWN  {found.label}")
            continue
        seconds = time.monotonic() - started
        if photo is None:
            lines.append(f"  empty {found.label} ({seconds:.1f} s)")
            continue
        seen += 1
        pixel = max(photo.ground_m_per_px(grid), found.pixel_m) * 100
        lines.append(
            f"  ok    {found.label}: {found.captured_from} to {found.captured_to}, "
            f"{pixel:.1f} cm per pixel ({seconds:.1f} s)"
        )
        if save:
            pixels = cv2.cvtColor(draw_on_grid(photo, grid), cv2.COLOR_RGB2BGR)
            name = f"{source.name}-{found.captured_to.year}.png"
            (save / name).write_bytes(cv2.imencode(".png", pixels)[1].tobytes())
    return seen > 0 and failed == 0, lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--only", default="", help="part of a source's name")
    parser.add_argument("--newest", type=int, default=6, help="photos per source")
    parser.add_argument("--save", type=Path, help="folder for the pictures")
    args = parser.parse_args()
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
    sources = [s for s in PHOTO_SOURCES if args.only in s.name]
    good = True
    with ThreadPoolExecutor(max(1, len(sources))) as pool:
        for ok, lines in pool.map(lambda s: check(s, args.newest, args.save), sources):
            good &= ok
            print("\n".join(lines), flush=True)
    return 0 if good and sources else 1


if __name__ == "__main__":
    sys.exit(main())
