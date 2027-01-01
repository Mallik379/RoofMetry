"""Show the roof faces that the laser heights give for some addresses (API-13).

    uv run python scripts/check_heights.py "3308 Nantucket Dr, Lexington, KY" --save folder/

The saved picture shows the faces and their pitch on the newest photo, so you can compare
them with your own eyes. Heights and photo may be from different years, and a photo can
lie a metre or two beside the map. This asks the live services and stores nothing in the
database.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np

from app.address import AddressFinder, quick_grid
from app.grid import grid_for
from app.overture_index import index_path
from app.roof_heights import find_roof
from app.settings import get_settings
from app.sources import SourceDown, photo_sources
from app.sources.census import CensusGeocoder
from app.sources.lidar import height_sources
from app.sources.overture import Overture


def picture(finder: AddressFinder, place, grid, faces) -> np.ndarray | None:
    quick = quick_grid(place.lon, place.lat)
    try:
        photo = finder.photo(place.lon, place.lat)
    except SourceDown:
        photo = None
    if photo:
        image = cv2.imdecode(np.frombuffer(photo.jpeg, np.uint8), cv2.IMREAD_COLOR)
    else:
        image = np.full((quick.height_px, quick.width_px, 3), 60, np.uint8)
    rings = []
    for face in faces:
        east, north = np.array(face.corners).T
        rings.append(np.column_stack(quick.to_pixel(*grid.to_lonlat(
            *grid.metres_to_pixel(east, north)))))  # fmt: skip
    every = np.concatenate(rings)
    (x0, y0), (x1, y1) = np.maximum(every.min(axis=0) - 40, 0), every.max(axis=0) + 40
    part = image[int(y0) : int(y1), int(x0) : int(x1)]
    zoom = max(1, round(900 / max(part.shape[:2])))
    part = cv2.resize(part, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
    for face, ring in zip(faces, rings, strict=True):
        corners = np.round((ring - [int(x0), int(y0)]) * zoom).astype(np.int32)
        cv2.polylines(part, [corners], True, (0, 0, 255), 2, cv2.LINE_AA)
        at = tuple(int(v) for v in corners.mean(axis=0))
        cv2.putText(part, f"{face.pitch12:.1f}", at, 0, 0.7, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(part, f"{face.pitch12:.1f}", at, 0, 0.7, (0, 255, 255), 2, cv2.LINE_AA)
    return part


def show(finder: AddressFinder, sources, address: str, number: int, save: Path | None) -> None:
    places, _ = finder.search(address)
    if not places:
        print(f"{number}. {address}: not found\n")
        return
    place = places[0]
    near = finder.buildings(place.lon, place.lat)
    building = near[0].geometry if near else None
    grid = grid_for(place.lon, place.lat, building)
    began = time.monotonic()
    found = find_roof(place.lon, place.lat, grid, building, sources)
    print(f"{number}. {place.label} ({place.match}), {time.monotonic() - began:.0f} s")
    if found.down:
        print(f"   did not answer: {', '.join(dict.fromkeys(found.down))}")
    if not found.roof:
        print(f"   {found.note()}\n", flush=True)
        return
    facts = found.as_json()
    print(f"   {facts['provider']}, flown {facts['captured_from']} to {facts['captured_to']}, "
          f"outline from the {facts['outline']}")  # fmt: skip
    print(f"   {'pitch':>8}{'downhill':>10}{'points':>8}{'corners':>9}")
    for face in found.roof.faces:
        way = "flat" if face.downhill_deg is None else f"{face.downhill_deg:.0f}°"
        print(f"   {face.pitch12:>5.1f}/12{way:>10}{face.points:>8}{len(face.corners):>9}")
    print(flush=True)
    if save:
        image = picture(finder, place, grid, found.roof.faces)
        (save / f"{number}-roof.jpg").write_bytes(cv2.imencode(".jpg", image)[1].tobytes())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("addresses", nargs="*")
    parser.add_argument("--file", type=Path, help="a text file with one address per line")
    parser.add_argument("--save", type=Path, help="folder for pictures with the faces")
    args = parser.parse_args()
    addresses = list(args.addresses)
    if args.file:
        addresses += [a for a in args.file.read_text(encoding="utf-8").splitlines() if a.strip()]
    if not addresses:
        parser.print_help()
        return 2
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
    storage = get_settings().STORAGE_DIR
    finder = AddressFinder(CensusGeocoder(), Overture(index_path(storage)), photo_sources())
    failed = 0
    for number, address in enumerate(addresses, 1):
        try:
            show(finder, height_sources(storage), address.strip(), number, args.save)
        except SourceDown as error:
            failed += 1
            print(f"{number}. {address}: {error} is not answering\n", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
