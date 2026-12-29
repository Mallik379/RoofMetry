"""Refuses changes that another website sends through a signed-in person's browser."""

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.errors import error_response

READING = {"GET", "HEAD", "OPTIONS"}


def from_another_site(headers: Headers) -> bool:
    """Browsers say in `Origin` which site a change comes from. Programs such as curl send
    nothing; they also carry nobody's cookie."""
    origin = headers.get("origin")
    if origin is None:
        return headers.get("sec-fetch-site") == "cross-site"
    try:
        site = urlsplit(origin).netloc
    except ValueError:
        return True
    return not site or site.lower() != headers.get("host", "").lower()


class RefuseOtherSites:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] not in READING
            and from_another_site(Headers(scope=scope))
        ):
            refused = error_response(
                403,
                "other_site",
                "This change came from another website and was refused. Open the app itself "
                "and try again.",
            )
            await refused(scope, receive, send)
            return
        await self.app(scope, receive, send)
