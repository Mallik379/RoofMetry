"""One small way to ask a web service, which never puts the question in a log or an error."""

import http.client
import re
import ssl
from functools import lru_cache
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.sources.base import SourceDown

MAX_ANSWER_BYTES = 200 * 1024 * 1024


class _NotThere(SourceDown):
    """The server answered that it has no such thing."""


@lru_cache
def secure() -> ssl.SSLContext:
    """Certificates and host names are checked as usual, but no encryption keys are written
    to a file. Python's default context obeys SSLKEYLOGFILE, which some antivirus programs
    set for every program; on Windows that can end the whole process ("no OPENSSL_Applink").
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    return context


def _ask(source: str, url: str, headers: dict[str, str], timeout: float):
    """Body and headers. Any failure is SourceDown(source): the place is part of the
    request, so the original error (which may quote it) is dropped."""
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"} | headers)
    try:
        with urlopen(request, timeout=timeout, context=secure()) as answer:
            data = answer.read(MAX_ANSWER_BYTES + 1)
            found = answer.headers
    except HTTPError as error:
        raise (_NotThere if error.code == 404 else SourceDown)(source) from None
    except (URLError, http.client.HTTPException, OSError):
        raise SourceDown(source) from None
    if len(data) > MAX_ANSWER_BYTES:
        raise SourceDown(source)
    return data, found


def get(source: str, url: str, params: dict[str, str], timeout: float) -> tuple[bytes, str]:
    """The answer and its content type."""
    data, headers = _ask(source, f"{url}?{urlencode(params)}", {}, timeout)
    return data, headers.get_content_type()


def get_if_there(source: str, url: str, timeout: float) -> bytes | None:
    """A file, or None when the server says that there is none (404)."""
    try:
        return _ask(source, url, {}, timeout)[0]
    except _NotThere:
        return None


def get_part(source: str, url: str, start: int, length: int, timeout: float) -> tuple[bytes, int]:
    """Some bytes of a file, and the size of the whole file."""
    wanted = {"Range": f"bytes={start}-{start + length - 1}"}
    data, headers = _ask(source, url, wanted, timeout)
    size = re.fullmatch(r"bytes \d+-\d+/(\d+)", headers.get("Content-Range") or "")
    if size is None:  # the server ignored the question and sent something else
        raise SourceDown(source)
    return data, int(size.group(1))
