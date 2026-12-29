"""One small way to ask a web service, which never puts the question in a log or an error."""

import http.client
import ssl
from functools import lru_cache
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.sources.base import SourceDown

MAX_ANSWER_BYTES = 60 * 1024 * 1024


@lru_cache
def secure() -> ssl.SSLContext:
    """Certificates and host names are checked as usual, but no encryption keys are written
    to a file. Python's default context obeys SSLKEYLOGFILE, which some antivirus programs
    set for every program; on Windows that can end the whole process ("no OPENSSL_Applink").
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    return context


def get(source: str, url: str, params: dict[str, str], timeout: float) -> tuple[bytes, str]:
    """The answer and its content type. Any failure is SourceDown(source): the address is
    part of the request, so the original error (which may quote it) is dropped."""
    request = Request(f"{url}?{urlencode(params)}", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(request, timeout=timeout, context=secure()) as answer:
            data = answer.read(MAX_ANSWER_BYTES + 1)
            kind = answer.headers.get_content_type()
    except (URLError, http.client.HTTPException, OSError):
        raise SourceDown(source) from None
    if len(data) > MAX_ANSWER_BYTES:
        raise SourceDown(source)
    return data, kind
