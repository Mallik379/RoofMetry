"""Looks for viruses in uploaded files with ClamAV, when it is set up (CLAMAV_HOST).

Without it nothing is scanned. When it is set up but does not answer, the upload is refused:
a file nobody looked at is never stored.
"""

import logging
import socket
import struct
from collections.abc import Callable

from fastapi import UploadFile

from app.settings import Settings
from app.uploads import UploadRefused

log = logging.getLogger(__name__)
TIMEOUT_S = 60
CHUNK = 64 * 1024

Scan = Callable[[bytes], None]


def no_scan(_: bytes) -> None:
    """ClamAV is not set up."""


def _ask(host: str, port: int, data: bytes) -> str:
    """The INSTREAM question of clamd: pieces with their length in front, then a zero."""
    with socket.create_connection((host, port), timeout=TIMEOUT_S) as line:
        line.sendall(b"zINSTREAM\0")
        for at in range(0, len(data), CHUNK):
            piece = data[at : at + CHUNK]
            line.sendall(struct.pack(">I", len(piece)) + piece)
        line.sendall(struct.pack(">I", 0))
        answer = b""
        while not answer.endswith(b"\0") and (more := line.recv(4096)):
            answer += more
    return answer.rstrip(b"\0").decode("utf-8", "replace").strip()


def clamav(host: str, port: int) -> Scan:
    def scan(data: bytes) -> None:
        try:
            answer = _ask(host, port, data)
        except OSError as error:
            answer = f"no answer: {type(error).__name__}"
        if answer == "stream: OK":
            return
        if answer.startswith("stream: ") and answer.endswith(" FOUND"):
            log.warning("an upload was refused: %s", answer)
            raise UploadRefused(
                422,
                "virus_found",
                "A virus was found in this file, so it was not stored. Check your computer, "
                "then choose another file.",
            )
        # Also when the file is larger than StreamMaxLength of clamd (set it to 50M).
        log.error("the virus scanner gave no clear answer: %s", answer[:200])
        raise UploadRefused(
            503,
            "scanner_down",
            "Files cannot be checked for viruses right now, so nothing was stored. "
            "Try again in a few minutes.",
        )

    return scan


def scanner_from(settings: Settings) -> Scan:
    if not settings.CLAMAV_HOST:
        return no_scan
    return clamav(settings.CLAMAV_HOST, settings.CLAMAV_PORT)


def read_upload(file: UploadFile, most_bytes: int, scan: Scan) -> bytes:
    """The one way to read an uploaded file. At most one byte past the limit, so a huge
    upload is never held in memory; whoever uses the data then refuses it as too large."""
    data = file.file.read(most_bytes + 1)
    if len(data) <= most_bytes:
        scan(data)
    return data
