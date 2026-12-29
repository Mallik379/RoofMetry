"""Ask the live sources of the address flow and say what each one answers.

    uv run python scripts/check_sources.py
    uv run python scripts/check_sources.py "100 Some St, Lexington, KY" --photo out.jpg

This is the only check that uses the internet; the automated tests never do.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.address import AddressFinder
from app.overture_index import index_path, newest_release, public_storage
from app.settings import get_settings
from app.sources.base import SourceDown
from app.sources.census import CensusGeocoder
from app.sources.overture import Overture
from app.sources.quick import QUICK_PHOTO_SOURCES

PUBLIC_BUILDING = "200 E Main St, Lexington, KY"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("address", nargs="?", default=PUBLIC_BUILDING)
    parser.add_argument("--photo", type=Path, help="save the quick photo to this file")
    args = parser.parse_args()
    overture = Overture(index_path(get_settings().STORAGE_DIR))
    finder = AddressFinder(CensusGeocoder(), overture, QUICK_PHOTO_SOURCES)
    failed = 0

    def step(name, ask):
        nonlocal failed
        started = time.monotonic()
        try:
            answer = ask()
        except (SourceDown, OSError) as error:
            failed += 1
            print(f"DOWN  {name}: {type(error).__name__} {error}")
            return None
        print(f"ok    {name} ({time.monotonic() - started:.1f} s)")
        return answer

    newest = step("Overture releases", lambda: newest_release(public_storage()))
    release = step("Overture index", lambda: overture.release)
    if newest and release and newest != release:
        print(f"      index is {release}, newest is {newest}: run python -m app.overture_index")
    answer = step("address search", lambda: finder.search(args.address))
    if not answer or not answer[0]:
        print("      no match")
        return 1
    places, note = answer
    for p in places[:5]:
        print(f"      {p.match}: {p.label} ({p.lon:.6f}, {p.lat:.6f})")
    if note:
        print(f"      note: {note}")
    lon, lat = places[0].lon, places[0].lat
    for b in step("buildings", lambda: finder.buildings(lon, lat)) or []:
        print(f"      {b.id}: {len(b.corners)} corners, contains the place: {b.contains_point}")
    photo = step("quick photo", lambda: finder.photo(lon, lat))
    print(f"      {len(photo.jpeg)} bytes, {photo.attribution}" if photo else "      no photo")
    if photo and args.photo:
        args.photo.write_bytes(photo.jpeg)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
