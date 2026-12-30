"""The API for other software, under /api/v1. It is an app of its own that answers with the
same functions as the UI, but knows the caller by an API key and never by a cookie.

Confirming and drawing are not here on purpose: an order waits for a person."""

from urllib.parse import urlencode

from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse
from fastapi.routing import APIRoute
from starlette.datastructures import State

from app.api_docs import page
from app.api_keys import key_user, scope
from app.deps import current_user
from app.errors import install_error_handlers
from app.only_once import OnlyOnce
from app.routes import address, groups, projects, proposals, reports, takeoffs

READ, WRITE, LOOK = "projects:read", "projects:write", "address:read"

# The right each one needs. In the order of the documentation.
ROUTES = {
    "GET /address/search": LOOK,
    "GET /address/buildings": LOOK,
    "GET /address/photo": LOOK,
    "POST /projects/from-address": WRITE,
    "POST /projects": WRITE,
    "GET /projects": READ,
    "GET /projects/{project_id}": READ,
    "GET /projects/{project_id}/image": READ,
    "GET /projects/{project_id}/proposals": READ,
    "POST /projects/{project_id}/prepare": WRITE,
    "GET /projects/{project_id}/measurements": READ,
    "GET /projects/{project_id}/export/{kind}": READ,
    "PUT /projects/{project_id}/takeoffs/{product}": WRITE,
    "GET /projects/{project_id}/takeoffs/{product}": READ,
    "POST /projects/{project_id}/reports": WRITE,
    "GET /projects/{project_id}/reports": READ,
    "GET /reports/{report_id}/download": READ,
    "POST /groups": WRITE,
    "GET /groups": READ,
    "GET /groups/{group_id}": READ,
    "POST /groups/{group_id}/buildings": WRITE,
    "POST /groups/{group_id}/reports": WRITE,
}


def buildings(lon: address.Lon, lat: address.Lat, finder: address.Finder) -> address.BuildingsOut:
    found = address.buildings(lon, lat, finder)
    if found.photo:
        found.photo.url = f"/api/v1/address/photo?{urlencode({'lon': lon, 'lat': lat})}"
    return found


OWN = {"GET /address/buildings": buildings}


def make_v1(state: State, product: str) -> FastAPI:
    v1 = FastAPI(
        title=f"{product} API",
        version="1",
        docs_url=None,
        redoc_url=None,
        description="Order roof measurements from your own software, and read the results.",
    )
    v1.state = state  # one database, one storage and one set of limits for both
    v1.dependency_overrides[current_user] = key_user
    v1.router.route_class = OnlyOnce
    install_error_handlers(v1)

    known = {}
    for module in (address, projects, reports, takeoffs, groups, proposals):
        for route in module.router.routes:
            if isinstance(route, APIRoute):
                for method in route.methods:
                    known[f"{method} {route.path.removeprefix('/api')}"] = route
    for name, right in ROUTES.items():
        method, path = name.split(" ")
        route = known[name]
        v1.add_api_route(
            path,
            OWN.get(name, route.endpoint),
            methods=[method],
            response_model=route.response_model,
            response_class=route.response_class,
            status_code=route.status_code,
            summary=route.summary,
            responses=route.responses,
            tags=[path.split("/")[1]],
            dependencies=[Depends(scope(right))],
        )

    @v1.get("/docs", include_in_schema=False)
    def docs() -> HTMLResponse:
        return HTMLResponse(page(v1.openapi(), ROUTES, product), headers=DOC_HEADERS)

    return v1


DOC_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
    "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "public, max-age=300",
}
