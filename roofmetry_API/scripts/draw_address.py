"""From an address to the automatic drawing, as the worker makes it (API-14).

    uv run python scripts/draw_address.py "3308 Nantucket Dr, Lexington, KY" --save folder/

Prints the sections, lengths and issues, and saves the best photo with the drawing on it:
red ridge, pink hip, blue valley, green eave, yellow rake, light blue flashing, white
other. Thin lines are borders that the photo does not show clearly. This asks the live
services and stores nothing in the database.
"""

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np

from app.address import AddressFinder
from app.drawing import draw
from app.engine import EdgeImage, Facts, PhotoScale, measure
from app.grid import grid_for
from app.overture_index import index_path
from app.photos import collect
from app.roof_heights import find_roof
from app.settings import get_settings
from app.sources import SourceDown, photo_sources
from app.sources.census import CensusGeocoder
from app.sources.lidar import height_sources
from app.sources.overture import Overture

COLOURS = {  # blue, green, red
    "ridge": (0, 0, 255),
    "hip": (255, 0, 255),
    "valley": (255, 120, 0),
    "eave": (0, 255, 0),
    "rake": (0, 200, 255),
    "wall_flashing": (255, 255, 0),
    "step_flashing": (255, 255, 0),
}


def show(finder: AddressFinder, sources, address: str, number: int, save: Path | None) -> None:
    places, _ = finder.search(address)
    if not places:
        print(f"{number}. {address}: not found\n")
        return
    place = places[0]
    print(f"{number}. {place.label} ({place.match})")
    near = finder.buildings(place.lon, place.lat)
    building = near[0].geometry if near else None
    grid = grid_for(place.lon, place.lat, building)
    today = date.today()
    photos = collect(place.lon, place.lat, grid, photo_sources(), building=building, today=today)
    best = photos.best()
    if best is None:
        print("   no photo is good enough: a person has to choose one\n", flush=True)
        return
    photo = photos.photos[best]
    found = find_roof(place.lon, place.lat, grid, building, sources, today=today)
    heights = found.as_json()
    outline = draw(heights.get("faces") or [], building, grid, tuple(photo.rating.shift_px))
    if outline is None:
        print("   nothing to draw from: a person has to draw this roof\n", flush=True)
        return
    picture = cv2.imdecode(np.frombuffer(photo.png, np.uint8), cv2.IMREAD_COLOR)
    flown = heights.get("captured_from"), heights.get("captured_to")
    result = measure(
        outline,
        photo_scale=PhotoScale(grid.m_per_px, photo.source_m_per_px),
        image=EdgeImage(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), "photo"),
        facts=Facts(
            photo=(str(photo.found.captured_from), str(photo.found.captured_to)),
            heights=flown if all(flown) else None,
            aligned="not_aligned" not in photo.rating.reasons,
        ),
    )
    down = [*photos.down, *found.down]
    if down:
        print(f"   did not answer: {', '.join(dict.fromkeys(down))}")
    print(f"   photo: {photo.found.label}; heights: {heights.get('provider') or found.note()}")
    for s in result.sections:
        pitch = "no pitch" if s.pitch12 is None else f"{s.pitch12:g}/12"
        print(f"   section {s.label}: {pitch}, {s.plan_area_m2} m2 seen from above")
    total = result.totals.area_m2
    print(f"   roof area: {'not known yet' if total is None else f'{total} m2'}")
    for kind, length in result.totals.lengths.items():
        if length.count:
            print(f"   {kind}: {length.length_m} m")
    issues = Counter(i.code for i in result.issues)
    print(
        "   issues: " + ", ".join(f"{code} x{n}" for code, n in issues.items()) + "\n", flush=True
    )
    if save:
        for e in result.edges:
            ends = [(round(p.x), round(p.y)) for p in (e.a, e.b)]
            width = 2 if e.unclear else 5
            cv2.line(picture, *ends, COLOURS.get(e.type, (255, 255, 255)), width, cv2.LINE_AA)
        path = save / f"{number}-drawing.jpg"
        path.write_bytes(cv2.imencode(".jpg", picture)[1].tobytes())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("addresses", nargs="+")
    parser.add_argument("--save", type=Path, help="folder for pictures with the drawing")
    args = parser.parse_args()
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
    storage = get_settings().STORAGE_DIR
    finder = AddressFinder(CensusGeocoder(), Overture(index_path(storage)), photo_sources())
    failed = 0
    for number, address in enumerate(args.addresses, 1):
        try:
            show(finder, height_sources(storage), address.strip(), number, args.save)
        except SourceDown as error:
            failed += 1
            print(f"{number}. {address}: {error} is not answering\n", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
