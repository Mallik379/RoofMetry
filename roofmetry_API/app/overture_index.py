"""Build the index of the newest Overture release. Run it once a month:

    python -m app.overture_index

It reads only the header of every file, not the data. The old index stays in use until
the new one is complete.
"""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pyarrow import fs

from app.settings import get_settings
from app.sources.overture import KINDS, ROOT, Index, public_storage

READERS = 24
TRIES = 3


def index_path(storage_dir: Path) -> Path:
    return Path(storage_dir) / "overture" / "index.npz"


def newest_release(storage: fs.FileSystem, root: str = ROOT) -> str:
    folders = storage.get_file_info(fs.FileSelector(root))
    names = [f.base_name for f in folders if f.type == fs.FileType.Directory]
    if not names:
        raise RuntimeError("No Overture release was found.")
    return max(names)  # named by date, such as 2026-12-16.0


def _areas(storage: fs.FileSystem, path: str) -> np.ndarray:
    for attempt in range(TRIES):
        try:
            header = pq.read_metadata(path, filesystem=storage)
            break
        except (OSError, pa.ArrowException):
            if attempt == TRIES - 1:
                raise
            time.sleep(1 + attempt)
    names = [header.schema.column(i).path for i in range(header.num_columns)]
    wanted = [names.index(f"bbox.{side}") for side in ("xmin", "ymin", "xmax", "ymax")]
    rows = []
    for i in range(header.num_row_groups):
        block = header.row_group(i)
        west, south, east, north = (block.column(c).statistics for c in wanted)
        rows.append((west.min, south.min, east.max, north.max))
    return np.array(rows, dtype=np.float64).reshape(-1, 4)


def build(storage: fs.FileSystem, root: str = ROOT) -> Index:
    release = newest_release(storage, root)
    files: list[str] = []
    blocks, areas = {}, {}
    with ThreadPoolExecutor(READERS) as pool:
        for kind, folder in KINDS.items():
            listed = storage.get_file_info(fs.FileSelector(f"{root}/{release}/{folder}"))
            paths = sorted(f.path for f in listed if f.path.endswith(".parquet"))
            if not paths:
                raise RuntimeError(f"Overture release {release} has no {kind}.")
            found = list(pool.map(lambda p: _areas(storage, p), paths))
            blocks[kind] = np.array(
                [(len(files) + f, b) for f, rows in enumerate(found) for b in range(len(rows))],
                dtype=np.int32,
            ).reshape(-1, 2)
            areas[kind] = np.concatenate(found)
            files += paths
    return Index(release, files, blocks, areas)


def main() -> None:
    path = index_path(get_settings().STORAGE_DIR)
    started = time.monotonic()
    try:
        index = build(public_storage())
    except (OSError, pa.ArrowException, RuntimeError) as error:
        sys.exit(f"The index was not built; the old one, if any, is unchanged. {error}")
    index.save(path)
    count = sum(len(b) for b in index.blocks.values())
    seconds = time.monotonic() - started
    print(f"Overture {index.release}: {len(index.files)} files, {count} blocks, {seconds:.0f} s")
    print(f"Saved to {path}")


if __name__ == "__main__":
    main()
