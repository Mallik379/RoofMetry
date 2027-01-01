"""Print the ratings of all photos for a list of addresses (API-12).

The points and limits in app/rating.py are starting values that nobody has tested on real
roofs. Compare the pick with your own eyes:

    uv run python scripts/rate_photos.py "200 E Main St, Lexington, KY" --save photos/
    uv run python scripts/rate_photos.py --file addresses.txt --save photos/

Saved pictures show the map outline in yellow and the lined-up outline in red. This asks
the live map services and stores nothing in the database.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np

from app.address import AddressFinder
from app.grid import building_rings, grid_for
from app.overture_index import index_path
from app.photos import collect
from app.settings import get_settings
from app.sources import SourceDown, photo_sources
from app.sources.census import CensusGeocoder
from app.sources.overture import Overture


def rate_address(finder: AddressFinder, address: str, number: int, save: Path | None) -> None:
    places, _ = finder.search(address)
    if not places:
        print(f"{number}. {address}: not found\n")
        return
    place = places[0]
    near = finder.buildings(place.lon, place.lat)
    building = near[0].geometry if near else None
    grid = grid_for(place.lon, place.lat, building)
    collected = collect(
        place.lon, place.lat, grid, photo_sources(), building=building, today=date.today()
    )
    print(f"{number}. {place.label} ({place.match}{'' if near else ', no building on the map'})")
    print(
        f"   {'':2}{'photo':<28}{'score':>6}{'usable':>8}{'border':>8}{'dark':>6}{'trees':>7}"
        f"{'blur':>6}{'cm':>6}{'match':>7}{'shift m':>14}  reasons"
    )

    def show(value, form):
        return "-" if value is None else format(value, form)

    best = collected.best()
    for i, photo in enumerate(collected.photos):
        r = photo.rating
        shift = "{:+.1f}, {:+.1f}".format(*(v * grid.m_per_px for v in r.shift_px))
        print(
            f"   {'> ' if i == best else '  '}{photo.found.label:<28}{r.score:>6}"
            f"{'yes' if r.usable else 'no':>8}{show(r.border_visible, '.0%'):>8}"
            f"{r.dark_share:>6.0%}{show(r.trees, '.0%'):>7}{show(r.blur, '.2f'):>6}"
            f"{photo.source_m_per_px * 100:>6.1f}{show(r.match, '.2f'):>7}{shift:>14}"
            f"  {' '.join(r.reasons)}"
        )
        if save:
            picture = cv2.imdecode(np.frombuffer(photo.png, np.uint8), cv2.IMREAD_COLOR)
            for ring in building_rings(building, grid):
                for colour, move in (((0, 255, 255), (0, 0)), ((0, 0, 255), r.shift_px)):
                    corners = np.round(ring + np.array(move)).astype(np.int32)
                    cv2.polylines(picture, [corners], True, colour, 2, cv2.LINE_AA)
            name = f"{number}-{photo.found.label}{' BEST' if i == best else ''}.jpg"
            (save / name).write_bytes(cv2.imencode(".jpg", picture)[1].tobytes())
    if not collected.photos:
        print("   no photo")
    elif best is None:
        print("   none is usable: a person has to choose")
    if collected.note():
        print(f"   {collected.note()}")
    print(flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("addresses", nargs="*")
    parser.add_argument("--file", type=Path, help="a text file with one address per line")
    parser.add_argument("--save", type=Path, help="folder for pictures with the outlines")
    args = parser.parse_args()
    addresses = list(args.addresses)
    if args.file:
        addresses += [a for a in args.file.read_text(encoding="utf-8").splitlines() if a.strip()]
    if not addresses:
        parser.print_help()
        return 2
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
    overture = Overture(index_path(get_settings().STORAGE_DIR))
    finder = AddressFinder(CensusGeocoder(), overture, photo_sources())
    failed = 0
    for number, address in enumerate(addresses, 1):
        try:
            rate_address(finder, address.strip(), number, args.save)
        except SourceDown as error:
            failed += 1
            print(f"{number}. {address}: {error} is not answering\n", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
