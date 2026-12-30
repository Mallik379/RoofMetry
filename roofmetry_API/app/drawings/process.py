"""Runs child.py with a time and memory limit, a few at a time."""

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SECONDS = 25
AT_ONCE = threading.BoundedSemaphore(2)

TOO_MUCH = "This drawing has too many lines to be read. Set the scale and draw the roof yourself."
DAMAGED = "The lines in this file cannot be read. Set the scale and draw the roof yourself."
SLOW = "Reading this drawing took too long. Set the scale and draw the roof yourself."
BUSY = "Other drawings are being read right now. Try again in a minute."


class CannotRead(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Vectors:
    """Lines and words of one page, in its own units, with y going down."""

    width: float
    height: float
    lines: list[list[float]]
    words: list[list]  # text, left, top, right, bottom
    m_per_unit: float | None  # on paper for a PDF, in reality for a DXF
    real: bool
    unit_words: str | None = None


def _run(data: bytes, kind: str, page: int, want: str, seconds: float) -> bytes:
    if not AT_ONCE.acquire(timeout=seconds):
        raise CannotRead("busy", BUSY)
    try:
        folder = tempfile.gettempdir()  # some libraries keep small files "at home"
        # Nothing of the server's settings or keys goes to the process that reads the file.
        keep = ("SYSTEMROOT", "PATH", "TEMP", "TMP", "LANG")
        done = subprocess.run(
            [sys.executable, "-m", "app.drawings.child", kind, str(page), want],
            input=data,
            capture_output=True,
            timeout=seconds,
            cwd=Path(__file__).parents[2],
            env={k: os.environ[k] for k in keep if k in os.environ}
            | {"PYTHONUTF8": "1", "HOME": folder, "USERPROFILE": folder},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise CannotRead("too_slow", SLOW) from None
    finally:
        AT_ONCE.release()
    if done.returncode == 3:
        raise CannotRead("too_many_lines", TOO_MUCH)
    if done.returncode:
        log.info("a drawing could not be read: %s", done.stderr[-60:].decode("ascii", "replace"))
        raise CannotRead("damaged_file", DAMAGED)
    return done.stdout


def read_drawing(data: bytes, kind: str, page: int = 1, seconds: float = SECONDS) -> Vectors:
    try:
        return Vectors(**json.loads(_run(data, kind, page, "lines", seconds)))
    except ValueError:
        raise CannotRead("damaged_file", DAMAGED) from None


def draw_dxf(data: bytes, seconds: float = SECONDS) -> bytes:
    """A picture of a DXF file, to work on like on any drawing. b"" when it is empty."""
    return _run(data, "dxf", 1, "picture", seconds)
