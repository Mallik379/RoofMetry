"""Finding a place by its address, and creating a project from a clicked building."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import DataError, IntegrityError

from app.address import PHOTO_PX, AddressFinder, has_house_number, quick_grid
from app.errors import ApiError
from app.models import Location
from app.projects import create_project
from app.routes.projects import CompanyId, Db, ProjectDetail, project_detail
from app.sources.base import PhotosDown, SourceDown
from app.sources.overture import Building

router = APIRouter(tags=["address"])


def get_finder(request: Request) -> AddressFinder:
    return request.app.state.address_finder


Finder = Annotated[AddressFinder, Depends(get_finder)]
Lon = Annotated[float, Query(ge=-180, le=180, allow_inf_nan=False)]
Lat = Annotated[float, Query(ge=-85, le=85, allow_inf_nan=False)]


class PlaceOut(BaseModel):
    label: str
    match: str
    lon: float
    lat: float
    attribution: str


class SearchOut(BaseModel):
    matches: list[PlaceOut]
    note: str | None


class Pixel(BaseModel):
    x: float
    y: float


class BuildingOut(BaseModel):
    id: str
    corners: list[Pixel]
    contains_point: bool
    distance_m: float


class PhotoOut(BaseModel):
    url: str
    width_px: int
    height_px: int
    attribution: str
    rough: bool  # the coarse national photo, the last choice
    rough_because: Literal["server_down", "no_better"] | None


class BuildingsOut(BaseModel):
    photo: PhotoOut | None
    buildings: list[BuildingOut]
    attribution: str


def readable(value: str) -> str:
    value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    if not value:
        raise ValueError("must not be empty")
    return value


class Place(BaseModel):
    """A place the address search gave."""

    model_config = ConfigDict(allow_inf_nan=False)

    label: Annotated[str, AfterValidator(readable)] = Field(min_length=1, max_length=500)
    match: Literal["exact", "approximate"]
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-85, le=85)


class Picked(BaseModel):
    """A building on the quick photo of a place."""

    model_config = ConfigDict(allow_inf_nan=False)

    building_id: str | None = Field(max_length=200)
    # The clicked position on the quick photo, when there is no outline to click.
    x: float | None = Field(default=None, ge=0, le=PHOTO_PX)
    y: float | None = Field(default=None, ge=0, le=PHOTO_PX)

    @model_validator(mode="after")
    def _building_or_click(self) -> "Picked":
        if self.building_id is None and (self.x is None or self.y is None):
            raise ValueError("send a building_id, or null with the clicked x and y")
        return self


class FromAddress(Picked, Place):
    name: Annotated[str, AfterValidator(readable)] = Field(min_length=1, max_length=200)
    display_units: Literal["ft", "m"] = "ft"


def source_down(error: SourceDown) -> ApiError:
    if isinstance(error, PhotosDown):
        return ApiError(
            503,
            "source_down",
            f"The aerial photo server for {error.area} is not answering right now. There may "
            "still be photos of this place. Try again later, or use your own photo or drawing.",
        )
    return ApiError(
        503,
        "source_down",
        "A map service we need is not answering right now. This does not mean there is no "
        "data for this place. Try again later.",
    )


def no_photo_here() -> ApiError:
    return ApiError(
        404,
        "no_photo_here",
        "There is no free aerial photo of this place. Upload your own photo or drawing instead.",
    )


@router.get("/api/address/search", summary="Places that match a typed address")
def search(q: Annotated[str, Query(min_length=1, max_length=100)], finder: Finder) -> SearchOut:
    if not has_house_number(q):
        raise ApiError(
            422,
            "no_house_number",
            "Start with the house number, for example: 12 Sample St, Lexington, KY.",
        )
    try:
        places, note = finder.search(q.strip())
    except SourceDown as error:
        raise source_down(error) from None
    if not places:
        raise ApiError(
            404,
            "address_not_found",
            "This address was not found. Check the spelling, and add the city and state or "
            "the ZIP code. Only addresses in the United States can be searched.",
        )
    matches = [PlaceOut.model_validate(p, from_attributes=True) for p in places]
    return SearchOut(matches=matches, note=note)


@router.get("/api/address/buildings", summary="Buildings near a place, with a photo to click on")
def buildings(lon: Lon, lat: Lat, finder: Finder) -> BuildingsOut:
    try:
        found, photo = finder.buildings_and_photo(lon, lat)
    except SourceDown as error:
        raise source_down(error) from None
    photo_out = None
    if photo is not None:
        photo_out = PhotoOut(
            url=f"/api/address/photo?{urlencode({'lon': lon, 'lat': lat})}",
            width_px=PHOTO_PX,
            height_px=PHOTO_PX,
            attribution=photo.attribution,
            rough=photo.rough,
            rough_because=photo.rough_because,
        )
    return BuildingsOut(
        photo=photo_out,
        buildings=[
            BuildingOut(
                id=b.id,
                corners=[Pixel(x=round(x, 2), y=round(y, 2)) for x, y in b.corners],
                contains_point=b.contains_point,
                distance_m=round(b.distance_m, 1),
            )
            for b in found
        ],
        attribution=finder.overture.attribution,
    )


@router.get(
    "/api/address/photo",
    summary="The quick photo of a place",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
def photo(lon: Lon, lat: Lat, finder: Finder) -> Response:
    try:
        found = finder.photo(lon, lat)
    except SourceDown as error:
        raise source_down(error) from None
    if found is None:
        raise no_photo_here()
    headers = {"Cache-Control": "private, max-age=3600"}
    return Response(found.jpeg, media_type="image/jpeg", headers=headers)


@dataclass(frozen=True)
class Spot:
    lon: float
    lat: float
    building: Building | None


def find_spots(finder: AddressFinder, place: Place, picked: Sequence[Picked]) -> list[Spot]:
    """Where each picked building stands. Looked up again here: an outline sent by the
    browser is never trusted."""
    lon, lat = place.lon, place.lat
    try:
        near = {}
        if any(p.building_id is not None for p in picked):
            near = {b.id: b for b in finder.buildings(lon, lat)}
        if any(p.building_id is None for p in picked) and finder.photo(lon, lat) is None:
            raise no_photo_here()  # a click needs a photo to click on
    except SourceDown as error:
        raise source_down(error) from None
    out = []
    for p in picked:
        if p.building_id is None:
            x, y = (float(v) for v in quick_grid(lon, lat).to_lonlat(p.x, p.y))
            out.append(Spot(x, y, None))
        elif p.building_id in near:
            out.append(Spot(lon, lat, near[p.building_id]))
        else:
            raise ApiError(
                404,
                "building_not_found",
                "This building is no longer on the map near this place. Search the address "
                "again and pick a building.",
            )
    return out


def location_for(
    project_id: uuid.UUID, place: Place, spot: Spot, finder: AddressFinder
) -> Location:
    building = spot.building
    return Location(
        project_id=project_id,
        label=place.label,
        lon=spot.lon,
        lat=spot.lat,
        match=place.match,
        geocoder=finder.overture.name if place.match == "exact" else finder.geocoder.name,
        building_id=building.id if building else None,
        building=building.geometry if building else None,
        building_source=f"overture {finder.overture.release}" if building else "",
    )


def not_stored() -> ApiError:
    reference = uuid.uuid4().hex[:8]
    message = f"The project could not be stored. Reference {reference}."
    return ApiError(500, "internal_error", message)


@router.post(
    "/api/projects/from-address",
    status_code=202,
    tags=["projects"],
    summary="Create a project from a clicked building; its photos are collected afterwards",
)
def create_from_address(
    body: FromAddress, db: Db, company_id: CompanyId, finder: Finder
) -> ProjectDetail:
    [spot] = find_spots(finder, body, [body])
    try:
        project = create_project(
            db, company_id, body.name, address=body.label, display_units=body.display_units
        )
        db.add(location_for(project.id, body, spot, finder))
        db.commit()
    except (IntegrityError, DataError):
        # The database's own message quotes the row, and with it the address.
        db.rollback()
        raise not_stored() from None
    db.refresh(project)
    return project_detail(db, project)
