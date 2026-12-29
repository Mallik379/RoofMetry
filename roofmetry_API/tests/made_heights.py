"""Made-up laser points of simple roofs, and made-up files that hold them (API-13)."""

import io
import json
import struct

import laspy
import lazrs
import numpy as np
from pyproj import CRS, Transformer
from shapely import contains_xy
from shapely.geometry import Polygon

from app.heights import Points

GROUND_Z = 300.0
EAVE = 3.0


def gable(e, n, pitch=6.0, half=4.0):
    """A ridge from west to east over a house 2 * half deep: height above the ground."""
    return EAVE + (half - np.abs(n)) * pitch / 12


def hip(e, n, pitch=6.0, half_w=6.0, half_d=4.0):
    return EAVE + np.minimum(half_d - np.abs(n), half_w - np.abs(e)) * pitch / 12


def flat(e, n):
    return np.full(len(e), 4.0)


def rectangle(w=10.0, d=8.0) -> Polygon:
    return Polygon([(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)])


def scan(house: Polygon, roof, per_m2=8.0, noise=0.02, seed=1, turn=0.0, size=20.0) -> Points:
    """Laser points over a square of 2 * size metres with one house, turned by `turn`."""
    rng = np.random.default_rng(seed)
    count = int(per_m2 * (2 * size) ** 2)
    xy = rng.uniform(-size, size, (count, 2))
    a = np.radians(turn)
    own = xy @ np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])  # turned back
    on = contains_xy(house, own[:, 0], own[:, 1])
    z = np.full(count, GROUND_Z)
    z[on] += roof(own[on, 0], own[on, 1])
    z += rng.normal(0, noise, count)
    return Points(np.column_stack([xy, z]), np.where(on, 1, 2), np.full(count, True))


# --- files --------------------------------------------------------------------------------

HALVES = 2  # the COPC file has a coarse block and finer ones


def _records(xyz, kind, last, gps, offset, scale=0.001) -> np.ndarray:
    raw = np.zeros((len(xyz), 30), np.uint8)
    raw[:, :12] = (
        np.round((xyz - offset) / scale).astype("<i4").copy().view(np.uint8).reshape(-1, 12)
    )
    raw[:, 14] = np.where(last, 0x11, 0x21)  # echo 1 of 1, or 1 of 2
    raw[:, 16] = kind
    raw[:, 22:30] = (
        np.broadcast_to(gps, len(xyz)).astype("<f8").copy().view(np.uint8).reshape(-1, 8)
    )
    return raw


def copc_file(xyz, kind, last, gps, wkt: str) -> bytes:
    """A small COPC file, put together byte by byte from the published description."""
    offset = np.floor(xyz.min(axis=0))
    middle, half = (xyz.min(axis=0) + xyz.max(axis=0)) / 2, float(np.ptp(xyz, axis=0).max()) / 2 + 1
    laz = lazrs.LazVlr.new_for_compression(6, 0, use_variable_size_chunks=True)

    def vlr(user, number, data):
        return struct.pack("<H16sHH32s", 0, user, number, len(data), b"") + data

    vlrs = [
        ("laszip encoded", 22204, bytes(laz.record_data())),
        ("LASF_Projection", 2112, wkt.encode() + b"\0"),
    ]
    tail = b"".join(vlr(u.encode(), n, d) for u, n, d in vlrs)
    points_at = 375 + 54 + 160 + len(tail)

    # One coarse block over everything, then one per quarter of the ground.
    low = middle - half
    order = np.arange(len(xyz))
    blocks = [((0, 0, 0, 0), order % 4 == 0)]
    cell = ((xyz - low) // half).astype(int).clip(0, 1)
    for i in (0, 1):
        for j in (0, 1):
            for k in (0, 1):
                mine = (cell == [i, j, k]).all(axis=1) & (order % 4 != 0)
                blocks.append(((1, i, j, k), mine))
    body, entries = b"", []
    for key, mine in blocks:
        if not mine.any():
            continue
        raw = _records(xyz[mine], kind[mine], last[mine], gps, offset)
        packed = bytes(lazrs.compress_points(laz, raw.ravel(), False))
        chunk = packed[8 : struct.unpack("<q", packed[:8])[0]]
        entries.append((*key, points_at + 8 + len(body), len(chunk), int(mine.sum())))
        body += chunk
    points = struct.pack("<q", -1) + body
    # The finer blocks are listed on a second page, as in real files.
    second = b"".join(struct.pack("<4iQ2i", *e) for e in entries[1:])
    first_at = points_at + len(points)
    pages = struct.pack("<4iQ2i", *entries[0])
    links = b"".join(
        struct.pack("<4iQ2i", *e[:4], first_at + 32 * len(entries) + 32 * n, 32, -1)
        for n, e in enumerate(entries[1:])
    )
    info = struct.pack("<5d2Q2d", *middle, half, 1.0, first_at, len(pages + links), 0, 0)
    head = laspy.LasHeader(version="1.4", point_format=6)
    head.scales, head.offsets = np.full(3, 0.001), offset
    out = io.BytesIO()
    head.write_to(out)
    fixed = bytearray(out.getvalue()[:375])
    struct.pack_into("<I", fixed, 96, points_at)
    struct.pack_into("<I", fixed, 100, 1 + len(vlrs))
    fixed[104] = 6 | 128
    struct.pack_into("<Q", fixed, 247, len(xyz))
    file = bytes(fixed) + vlr(b"copc", 1, info.ljust(160, b"\0")) + tail
    assert len(file) == points_at
    return file + points + pages + links + second


def ept_files(xyz, kind, last, gps, name="KY_Test_2019") -> dict[str, bytes]:
    """The files of a small Entwine tree, by the end of their address."""
    middle = xyz.mean(axis=0)
    half = 1000.0
    low = middle - half
    out = {
        "ept.json": json.dumps(
            {
                "dataType": "laszip",
                "bounds": [*low, *(middle + half)],
                "srs": {"authority": "EPSG", "horizontal": "3857", "wkt": "…"},
            }
        ).encode()
    }

    def tile(mine):
        header = laspy.LasHeader(version="1.2", point_format=3)
        header.scales, header.offsets = np.full(3, 0.001), np.floor(low)
        las = laspy.LasData(header)
        las.x, las.y, las.z = xyz[mine].T
        las.classification = kind[mine]
        las.return_number = np.ones(mine.sum(), np.uint8)
        las.number_of_returns = np.where(last[mine], 1, 2)
        las.gps_time = np.broadcast_to(gps, mine.sum())
        file = io.BytesIO()
        las.write(file, do_compress=True)
        return file.getvalue()

    order = np.arange(len(xyz))
    main, sub = {"0-0-0-0": int((order % 4 == 0).sum())}, {}
    out["ept-data/0-0-0-0.laz"] = tile(order % 4 == 0)
    cell = ((xyz - low) // half).astype(int)
    for i in (0, 1):
        for j in (0, 1):
            for k in (0, 1):
                mine = (cell == [i, j, k]).all(axis=1) & (order % 4 != 0)
                if not mine.any():
                    continue
                key = f"1-{i}-{j}-{k}"
                out[f"ept-data/{key}.laz"] = tile(mine)
                if not sub:  # this one is described in a file of its own
                    main[key] = -1
                    sub[key] = int(mine.sum())
                    out[f"ept-hierarchy/{key}.json"] = json.dumps(sub).encode()
                else:
                    main[key] = int(mine.sum())
    main["1-9-9-9"] = 5  # somewhere else: must not be read
    out["ept-hierarchy/0-0-0-0.json"] = json.dumps(main).encode()
    return out


def in_projection(points: Points, crs, grid, z_unit=1.0) -> np.ndarray:
    """The points in a survey's own coordinates."""
    to_file = Transformer.from_crs(grid.crs, crs, always_xy=True)
    x, y = to_file.transform(points.xyz[:, 0], points.xyz[:, 1])
    return np.column_stack([x, y, points.xyz[:, 2] / z_unit])


FEET_WKT = CRS.from_epsg(3089).to_wkt("WKT1_GDAL")
BOTH_FEET_WKT = CRS.from_user_input("EPSG:3089+6360").to_wkt("WKT1_GDAL")
