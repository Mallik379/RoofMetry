"""File storage behind a small interface: put, get, delete.

Local disk for now. API-39 swaps in an S3-compatible service with the same methods.
Keys look like "<project_id>/<image_id>/original" and are always relative.
"""

import shutil
from collections.abc import Iterator
from pathlib import Path, PurePosixPath


class StorageError(RuntimeError):
    pass


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        parts = PurePosixPath(key).parts
        if not parts or key.startswith("/") or any(p in ("..", ".", "") for p in parts):
            raise StorageError(f"not a valid storage key: {key!r}")
        path = self.root.joinpath(*parts).resolve()
        if self.root not in path.parents:
            raise StorageError(f"not a valid storage key: {key!r}")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".part")
        temp.write_bytes(data)
        temp.replace(path)  # a reader never sees a half-written file

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise FileNotFoundError(key)
        return path.read_bytes()

    def put_file(self, key: str, source: Path) -> None:
        """Like `put`, for a file that is too large for the memory. It is moved."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".part")
        shutil.move(source, temp)
        temp.replace(path)

    def read(self, key: str, piece: int = 1024 * 1024) -> Iterator[bytes]:
        """The file in pieces."""
        path = self._path(key)
        if not path.is_file():
            raise FileNotFoundError(key)

        def pieces() -> Iterator[bytes]:
            with path.open("rb") as file:
                while data := file.read(piece):
                    yield data

        return pieces()

    def keys(self, folder: str) -> list[str]:
        """Every file under a folder key. None when there is no such folder."""
        path = self._path(folder)
        found = (p for p in path.rglob("*") if p.is_file() and p.suffix != ".part")
        return sorted(p.relative_to(self.root).as_posix() for p in found)

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def delete(self, key: str) -> None:
        """Delete one file, or a folder key with everything under it. Missing is fine."""
        path = self._path(key)
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
        # Remove folders left empty, up to the root.
        parent = path.parent
        while parent != self.root and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
