"""The one way the free sources read from the internet.

Addresses of requests hold the building's position, so they are never logged and never
put into an error message.
"""

import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache

from app.sources.base import SourceDown

TIMEOUT_S = 25.0
USER_AGENT = "roof-photo-reader/1.0"


class NotThere(Exception):
    """The server works, but has nothing under this address (404)."""


@lru_cache
def tls_context() -> ssl.SSLContext:
    """Secure connections, checked against the computer's own certificates.

    Not `ssl.create_default_context()`: that one writes to the file in SSLKEYLOGFILE,
    which some virus scanners set for every program. On Windows that stops Python with
    "OPENSSL_Uplink: no OPENSSL_Applink".
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # checks certificate and host name
    context.load_default_certs()
    return context


def get(url: str, params: dict | None = None, first: int = 0, last: int | None = None) -> bytes:
    """The answer's bytes, or only bytes `first` to `last` (inclusive) of a file.
    Raises SourceDown when there is no proper answer, NotThere for a 404."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    headers = {"User-Agent": USER_AGENT}
    if last is not None:
        headers["Range"] = f"bytes={first}-{last}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S, context=tls_context()) as answer:
            if last is not None and answer.status != 206:
                raise SourceDown("the server ignored the requested range")
            return answer.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise NotThere from None
        raise SourceDown(f"HTTP {error.code}") from None
    except (OSError, http.client.HTTPException) as error:
        raise SourceDown(type(error).__name__) from None


def get_json(url: str, params: dict) -> dict:
    """An ArcGIS answer. These servers report errors inside a normal (200) answer."""
    try:
        answer = json.loads(get(url, {**params, "f": "json"}))
    except (NotThere, ValueError):
        raise SourceDown("no readable answer") from None
    if not isinstance(answer, dict) or "error" in answer:
        raise SourceDown("the server answered with an error")
    return answer
