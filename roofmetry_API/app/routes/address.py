"""Finding a place by its address, and creating a project from a clicked building."""

import uuid
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.exc import DataError, IntegrityError

from app.address import PHOTO_PX, AddressFinder, has_house_number, quick_grid
from app.errors import ApiError
from app.models import Location
from app.projects import create_project
from app.routes.projects import CompanyId, Db, ProjectDetail, project_detail
from app.sources.base import PhotosDown, SourceDown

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


class FromAddress(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=200)
    display_units: Literal["ft", "m"] = "ft"
    label: str = Field(min_length=1, max_length=500)
    match: Literal["exact", "approximate"]
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-85, le=85)
    building_id: str | None = Field(max_length=200)
    # The clicked position on the quick photo, when there is no outline to click.
    x: float | None = Field(default=None, ge=0, le=PHOTO_PX)
    y: float | None = Field(default=None, ge=0, le=PHOTO_PX)

    @field_validator("name", "label")
    @classmethod
    def _readable(cls, value: str) -> str:
        value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
        if not value:
            raise ValueError("must not be empty")
        return value

    @model_validator(mode="after")
    def _building_or_click(self) -> "FromAddress":
        if self.building_id is None and (self.x is None or self.y is None):
            raise ValueError("send a building_id, or null with the clicked x and y")
        return self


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


@router.post(
    "/api/projects/from-address",
    status_code=202,
    tags=["projects"],
    summary="Create a project from a clicked building; its photos are collected afterwards",
)
def create_from_address(
    body: FromAddress, db: Db, company_id: CompanyId, finder: Finder
) -> ProjectDetail:
    lon, lat = body.lon, body.lat
    building, building_source = None, ""
    try:
        if body.building_id is not None:
            # Looked up again here: an outline sent by the browser is never trusted.
            near = finder.buildings(lon, lat)
            building = next((b for b in near if b.id == body.building_id), None)
            if building is None:
                raise ApiError(
                    404,
                    "building_not_found",
                    "This building is no longer on the map near this place. Search the address "
                    "again and pick a building.",
                )
            building_source = f"overture {finder.overture.release}"
        else:
            if finder.photo(lon, lat) is None:  # a click needs a photo to click on
                raise no_photo_here()
            lon, lat = (float(v) for v in quick_grid(lon, lat).to_lonlat(body.x, body.y))
    except SourceDown as error:
        raise source_down(error) from None

    geocoder = finder.overture.name if body.match == "exact" else finder.geocoder.name
    try:
        project = create_project(
            db, company_id, body.name, address=body.label, display_units=body.display_units
        )
        db.add(
            Location(
                project_id=project.id,
                label=body.label,
                lon=lon,
                lat=lat,
                match=body.match,
                geocoder=geocoder,
                building_id=building.id if building else None,
                building=building.geometry if building else None,
                building_source=building_source,
            )
        )
        db.commit()
    except (IntegrityError, DataError):
        # The database's own message quotes the row, and with it the address.
        db.rollback()
        reference = uuid.uuid4().hex[:8]
        raise ApiError(
            500, "internal_error", f"The project could not be stored. Reference {reference}."
        ) from None
    db.refresh(project)
    return project_detail(db, project)
