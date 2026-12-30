"""Projects: create with an upload, list, open, delete, choose another PDF page."""

import copy
import logging
import uuid
from collections.abc import Callable
from datetime import date, datetime
from pathlib import PureWindowsPath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import log as log_action
from app.customer_requests import tell_if_done
from app.deps import CurrentUser, Db, current_company_id, get_scan, get_storage
from app.engine import Outline as OutlineShape
from app.engine.edges import edge_keys
from app.engine.validate import outline_problems
from app.errors import ApiError
from app.imaging import BRIGHTEN_VERSION, brighten, rate_quality
from app.measuring import (
    HEIGHT_FACTS,
    automatic_drawing,
    based_on,
    measure_on,
    selected_image,
    working_key,
)
from app.models import Image, Location, Measurement, Outline, Project
from app.photos import NO_BETTER, ROUGH
from app.product_takeoffs import again as products_again
from app.product_takeoffs import newest_roof
from app.projects import create_project, get_project, save_outline
from app.scanner import Scan, read_upload
from app.site_checks import checked_edges
from app.storage import LocalStorage
from app.uploads import MAX_BYTES, UploadRefused, detect_kind, make_working_image, sha256

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects", tags=["projects"])

Storage = Annotated[LocalStorage, Depends(get_storage)]
CompanyId = Annotated[uuid.UUID, Depends(current_company_id)]


# --- answer shapes (shared contract) -------------------------------------------------


class ImageOut(BaseModel):
    source_kind: str
    file_name: str
    page: int
    page_count: int
    width_px: int
    height_px: int
    quality: dict[str, Any]


class ProjectSummary(BaseModel):
    id: uuid.UUID
    name: str
    address: str
    display_units: str
    status: str
    created_at: datetime
    updated_at: datetime
    image: ImageOut | None
    revision: int
    area_m2: float | None
    prep_status: str | None  # of an address project: queued, running, ready or failed


class PrepOut(BaseModel):
    status: str
    step: str
    error: str | None


class LocationOut(BaseModel):
    label: str
    match: str
    lon: float
    lat: float
    prep: PrepOut
    can_look_again: bool  # better photos may come, and nobody has changed the drawing
    heights: dict[str, Any] | None


class ImageChoice(BaseModel):
    """One photo to choose from. An upload project has just its own image."""

    id: uuid.UUID
    selected: bool
    provider: str | None
    width_px: int
    height_px: int
    captured_from: date | None
    captured_to: date | None
    m_per_px: float | None
    source_m_per_px: float | None
    attribution: str | None
    rating: dict[str, Any]


class ProjectDetail(BaseModel):
    id: uuid.UUID
    name: str
    address: str
    display_units: str
    status: str
    created_at: datetime
    updated_at: datetime
    image: ImageOut | None
    revision: int
    outline: dict[str, Any]
    result: dict[str, Any]
    location: LocationOut | None
    images: list[ImageChoice]


class PageChange(BaseModel):
    page: int = Field(ge=1)


class ImagePick(BaseModel):
    image_id: uuid.UUID
    revision: int = Field(ge=0)


class DraftRequest(BaseModel):
    revision: int = Field(ge=0)


class OutlineSave(BaseModel):
    revision: int = Field(ge=0)
    outline: OutlineShape


class ConfirmRequest(BaseModel):
    revision: int = Field(ge=0)


class MeasurementSummary(BaseModel):
    id: uuid.UUID
    version: int
    outline_revision: int | None
    engine_version: str
    plan_area_m2: float
    area_m2: float
    estimated_share: float
    created_at: datetime


class MeasurementOut(MeasurementSummary):
    outline: dict[str, Any]
    result: dict[str, Any]
    source: dict[str, Any]


class OutlineSaved(BaseModel):
    revision: int
    result: dict[str, Any]
    status: str


# --- storage keys -------------------------------------------------------------------


def original_key(image: Image) -> str:
    return f"{image.storage_key}/original"


def brightened_key(image: Image, page: int | None = None) -> str:
    """The brightened copy, for looking at only. Made on first request."""
    return f"{image.storage_key}/brightened-{page or image.page}-v{BRIGHTEN_VERSION}.png"


# --- helpers ------------------------------------------------------------------------


def _image_out(image: Image | None) -> ImageOut | None:
    if image is None:
        return None
    return ImageOut(
        source_kind=image.source_kind,
        file_name=image.file_name,
        page=image.page,
        page_count=image.page_count,
        width_px=image.width_px,
        height_px=image.height_px,
        quality=image.quality,
    )


def _location_out(location: Location | None, can_look_again: bool) -> LocationOut | None:
    if location is None:
        return None
    return LocationOut(
        label=location.label,
        match=location.match,
        lon=location.lon,
        lat=location.lat,
        prep=PrepOut(
            status=location.prep_status, step=location.prep_step, error=location.prep_error
        ),
        can_look_again=can_look_again,
        heights={k: location.heights.get(k) for k in HEIGHT_FACTS} if location.heights else None,
    )


def _images(db: Session, project_id: uuid.UUID) -> list[ImageChoice]:
    """The selected photo first, then the newest."""
    rows = db.execute(
        select(Image)
        .where(Image.project_id == project_id)
        .order_by(Image.selected.desc(), Image.captured_to.desc().nulls_last(), Image.id)
    ).scalars()
    return [ImageChoice.model_validate(row, from_attributes=True) for row in rows]


def _only_rough(photos: list[Any]) -> bool:
    return bool(photos) and all(ROUGH in (p.rating or {}).get("reasons", []) for p in photos)


def _drawn_by_a_person(outline: Outline | None, location: Location) -> bool:
    return bool(outline and outline.data) and outline.data != location.draft


def project_detail(db: Session, project: Project) -> ProjectDetail:
    outline = db.get(Outline, project.id)
    location, images = db.get(Location, project.id), _images(db, project.id)
    can_look_again = (
        location is not None
        and _only_rough(images)
        and not any(NO_BETTER in i.rating.get("reasons", []) for i in images)
        and not _drawn_by_a_person(outline, location)
    )
    return ProjectDetail(
        id=project.id,
        name=project.name,
        address=project.address,
        display_units=project.display_units,
        status=project.status,
        created_at=project.created_at,
        updated_at=project.updated_at,
        image=_image_out(selected_image(db, project.id)),
        revision=outline.revision if outline else 0,
        outline=outline.data if outline else {},
        result=outline.result if outline else {},
        location=_location_out(location, can_look_again),
        images=images,
    )


def _area(result: dict[str, Any] | None) -> float | None:
    totals = (result or {}).get("totals") or {}
    value = totals.get("area_m2")
    return float(value) if isinstance(value, int | float) else None


def clean_file_name(name: str | None) -> str:
    # Keep only the last part, whether the browser sent / or \\ separators.
    base = PureWindowsPath(name or "").name.strip()
    return (base or "upload")[:255]


def _refused(error: UploadRefused) -> ApiError:
    return ApiError(error.status, error.code, error.message)


def project_from_file(
    db: Session,
    storage: LocalStorage,
    company_id: uuid.UUID,
    name: str,
    data: bytes,
    file_name: str | None,
    source_kind: str,
    *,
    page: int = 1,
    also: Callable[[Project], None] | None = None,
    **values: Any,
) -> Project:
    """A project with an uploaded file. `also` runs in the same transaction. Commits."""
    try:
        _, working = make_working_image(data, page)  # every check, before anything is stored
    except UploadRefused as error:
        raise _refused(error) from None
    project = create_project(db, company_id, name, **values)
    image_id = uuid.uuid4()
    image = Image(
        id=image_id,
        project_id=project.id,
        source_kind=source_kind,
        file_name=clean_file_name(file_name),
        storage_key=f"{project.id}/{image_id}",
        sha256=sha256(data),
        page=working.page,
        page_count=working.page_count,
        width_px=working.width_px,
        height_px=working.height_px,
        quality=rate_quality(working.png, source_kind),  # advice only, never refuses
    )
    db.add(image)
    if also:
        also(project)
    project_id = project.id
    try:
        db.flush()
        storage.put(original_key(image), data)  # the original, unchanged
        storage.put(working_key(image), working.png)
        db.commit()
    except BaseException:
        db.rollback()
        storage.delete(str(project_id))  # a failed upload leaves no files
        raise
    db.refresh(project)
    return project


# --- endpoints ----------------------------------------------------------------------


@router.post("", status_code=201, summary="Create a project from an uploaded drawing or photo")
def create(
    db: Db,
    storage: Storage,
    company_id: CompanyId,
    name: Annotated[str, Form(min_length=1, max_length=200)],
    source_kind: Annotated[Literal["drawing", "photo"], Form()],
    file: Annotated[UploadFile, File()],
    scan: Annotated[Scan, Depends(get_scan)],
    address: Annotated[str, Form(max_length=500)] = "",
    display_units: Annotated[Literal["ft", "m"], Form()] = "ft",
    page: Annotated[int, Form(ge=1)] = 1,
) -> ProjectDetail:
    data = read_upload(file, MAX_BYTES, scan)
    project = project_from_file(
        db, storage, company_id, name.strip() or name, data, file.filename, source_kind,
        page=page, address=address, display_units=display_units,
    )  # fmt: skip
    return project_detail(db, project)


@router.get("", summary="All projects of the company, last changed first")
def list_projects(db: Db, company_id: CompanyId) -> list[ProjectSummary]:
    rows = db.execute(
        select(Project, Outline.revision, Outline.result, Image, Location.prep_status)
        .outerjoin(Outline, Outline.project_id == Project.id)
        .outerjoin(Image, (Image.project_id == Project.id) & Image.selected)
        .outerjoin(Location, Location.project_id == Project.id)
        .where(Project.company_id == company_id)
        .order_by(Project.updated_at.desc(), Project.created_at.desc())
    ).all()
    return [
        ProjectSummary(
            id=p.id,
            name=p.name,
            address=p.address,
            display_units=p.display_units,
            status=p.status,
            created_at=p.created_at,
            updated_at=p.updated_at,
            image=_image_out(image),
            revision=revision or 0,
            area_m2=_area(result),
            prep_status=prep_status,
        )
        for p, revision, result, image, prep_status in rows
    ]


@router.get("/{project_id}", summary="One project with its image, outline and result")
def read(project_id: uuid.UUID, db: Db, company_id: CompanyId) -> ProjectDetail:
    return project_detail(db, get_project(db, company_id, project_id))


@router.delete("/{project_id}", status_code=204, summary="Delete a project and its files")
def remove(
    project_id: uuid.UUID, db: Db, storage: Storage, company_id: CompanyId, user: CurrentUser
) -> None:
    project = get_project(db, company_id, project_id, for_update=True)
    log_action(db, user, "project_deleted", project.name, project_id=project.id)
    db.execute(delete(Project).where(Project.id == project.id))
    db.commit()
    # Files go after the rows are gone: a failure here leaves unused files, never a
    # project whose files are missing.
    try:
        storage.delete(str(project_id))
    except OSError:
        log.exception("could not delete the files of project %s", project_id)


@router.put("/{project_id}/page", summary="Use another page of the uploaded PDF")
def change_page(
    project_id: uuid.UUID, body: PageChange, db: Db, storage: Storage, company_id: CompanyId
) -> ProjectDetail:
    project = get_project(db, company_id, project_id, for_update=True)
    outline = db.execute(
        select(Outline).where(Outline.project_id == project.id).with_for_update()
    ).scalar_one_or_none()
    if outline is not None and (outline.revision > 0 or outline.data):
        raise ApiError(
            409,
            "already_drawn",
            "Something is already drawn on this page. Another page would not match it. "
            "Start a new project for the other page.",
        )
    image = selected_image(db, project.id)
    if image is None:
        raise ApiError(409, "no_image", "This project has no uploaded file.")
    original = storage.get(original_key(image))
    if detect_kind(original) != "pdf":
        raise ApiError(409, "not_a_pdf", "Only a PDF has pages. This file is an image.")
    if body.page == image.page:
        return project_detail(db, project)
    try:
        _, working = make_working_image(original, body.page)
    except UploadRefused as error:
        raise _refused(error) from None

    old_key = working_key(image)
    old_brightened = brightened_key(image)
    new_key = working_key(image, body.page)
    storage.put(new_key, working.png)
    try:
        image.page = working.page
        image.page_count = working.page_count
        image.width_px = working.width_px
        image.height_px = working.height_px
        image.quality = rate_quality(working.png, image.source_kind)
        project.updated_at = func.now()
        db.commit()
    except BaseException:
        db.rollback()
        storage.delete(new_key)
        raise
    storage.delete(old_key)
    storage.delete(old_brightened)
    db.refresh(project)
    return project_detail(db, project)


@router.get(
    "/{project_id}/image",
    summary="The working image, or its brightened copy for looking at",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}, 304: {"description": "Not changed"}},
)
def read_image(
    project_id: uuid.UUID,
    request: Request,
    db: Db,
    storage: Storage,
    company_id: CompanyId,
    version: Annotated[Literal["original", "brightened"], Query()] = "original",
    image_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Response:
    project = get_project(db, company_id, project_id)
    if image_id is not None:  # look at another photo without selecting it
        image = _image_of(db, project.id, image_id)
    else:
        image = selected_image(db, project.id)
    if image is None:
        raise ApiError(404, "no_image", "This project has no image yet.")

    # The tag changes whenever the picture can change: another file, page or recipe.
    recipe = f"b{BRIGHTEN_VERSION}" if version == "brightened" else "w"
    etag = f'"{image.sha256[:16]}-{image.id.hex[:8]}-p{image.page}-{recipe}"'
    # The browser keeps its copy but asks each time; an unchanged image costs a 304.
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if etag in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)

    if version == "original":
        data = storage.get(working_key(image))
    else:
        key = brightened_key(image)
        try:
            data = storage.get(key)
        except FileNotFoundError:
            data = brighten(storage.get(working_key(image)))
            storage.put(key, data)
    return Response(content=data, media_type="image/png", headers=headers)


def _image_of(db: Session, project_id: uuid.UUID, image_id: uuid.UUID) -> Image:
    image = db.execute(
        select(Image).where(Image.id == image_id, Image.project_id == project_id)
    ).scalar_one_or_none()
    if image is None:
        raise ApiError(404, "image_not_found", "This project has no such photo.")
    return image


@router.put("/{project_id}/image", summary="Draw on another photo of this project")
def pick_image(
    project_id: uuid.UUID, body: ImagePick, db: Db, storage: Storage, company_id: CompanyId
) -> ProjectDetail:
    project = get_project(db, company_id, project_id, for_update=True)
    image = _image_of(db, project.id, body.image_id)
    saved = db.execute(
        select(Outline).where(Outline.project_id == project.id).with_for_update()
    ).scalar_one()
    if saved.revision != body.revision:
        db.rollback()
        raise ApiError(
            409,
            "revision_conflict",
            "The drawing was changed after this version, maybe in another tab. Reload it, "
            "then choose the photo again.",
        )
    if image.selected:
        return project_detail(db, project)

    before = selected_image(db, project.id)
    if before is not None:
        before.selected = False
        db.flush()  # the database allows one selected photo at any moment
    image.selected = True
    location = _location(db, project.id)
    # Nobody has changed the automatic drawing: draw it again where this photo shows it.
    drawn = _untouched(saved, location) and _store_drawing(
        db, storage, project, saved, location, image
    )
    if not drawn and saved.data:
        # Every corner stays exactly where it is. What the person decided about edges was
        # seen on the other photo, so those decisions are cleared; edge types stay.
        data = copy.deepcopy(saved.data)
        notes = data.get("edge_notes") or {}
        data["edge_notes"] = {
            key: note | {"review": None} for key, note in notes.items() if note.get("type")
        }
        result = measure_on(
            OutlineShape.model_validate(data),
            image,
            location,
            storage,
            checked_edges(db, project.id),
        )
        save_outline(db, project.id, saved.revision, data, result.model_dump(mode="json"))
        project.status = "draft"
    project.updated_at = func.now()
    db.commit()
    db.refresh(project)
    return project_detail(db, project)


def _location(db: Session, project_id: uuid.UUID) -> Location | None:
    return db.get(Location, project_id, populate_existing=True)


def _untouched(saved: Outline, location: Location | None) -> bool:
    """Is the drawing still the automatic one? Also true when it is ready to be made and
    only waited for a photo. Exactly equal: whatever a person changed or decided counts."""
    if location is None:
        return False
    if saved.data:
        return saved.data == location.draft
    return saved.revision == 0 and location.prep_status == "ready"


def _store_drawing(
    db: Session,
    storage: LocalStorage,
    project: Project,
    saved: Outline,
    location: Location,
    image: Image,
) -> bool:
    """Store the automatic drawing for this photo as the next revision. False when there is
    nothing to draw from."""
    data = automatic_drawing(location, image)
    if data is None:
        return False
    data["waste_pct"] = (saved.data or {}).get("waste_pct", data["waste_pct"])
    result = measure_on(
        OutlineShape.model_validate(data), image, location, storage, checked_edges(db, project.id)
    )
    location.draft = data
    db.flush()
    save_outline(db, project.id, saved.revision, data, result.model_dump(mode="json"))
    project.status = "draft"
    return True


@router.post("/{project_id}/draft", summary="Go back to the automatic drawing")
def go_back_to_draft(
    project_id: uuid.UUID, body: DraftRequest, db: Db, storage: Storage, company_id: CompanyId
) -> ProjectDetail:
    project = get_project(db, company_id, project_id, for_update=True)
    location = _location(db, project.id)
    if location is None:
        raise ApiError(
            409, "not_an_address_project", "This project was made from an upload, not an address."
        )
    if location.prep_status in ("queued", "running"):
        raise ApiError(409, "still_preparing", "This project is still being prepared.")
    saved = db.execute(
        select(Outline).where(Outline.project_id == project.id).with_for_update()
    ).scalar_one()
    if saved.revision != body.revision:
        db.rollback()
        raise ApiError(
            409,
            "revision_conflict",
            "The drawing was changed after this version, maybe in another tab. Reload it, "
            "then go back to the automatic drawing.",
        )
    image = selected_image(db, project.id)
    if image is None:
        raise ApiError(409, "no_photo_selected", "Choose a photo first.")
    if not _store_drawing(db, storage, project, saved, location, image):
        db.rollback()
        raise ApiError(
            409,
            "no_automatic_drawing",
            "There is no automatic drawing: neither roof heights nor the building's outline "
            "are known here. Draw the roof on the photo.",
        )
    project.updated_at = func.now()
    db.commit()
    db.refresh(project)
    return project_detail(db, project)


@router.put("/{project_id}/outline", summary="Save the drawing and get the new result")
def save(
    project_id: uuid.UUID, body: OutlineSave, db: Db, storage: Storage, company_id: CompanyId
) -> OutlineSaved:
    outline = body.outline
    problems = outline_problems(outline)
    if problems:
        raise ApiError(422, "invalid_outline", " ".join(problems))

    # Notes on edges that no longer exist are dropped.
    keys = edge_keys(outline)
    outline = outline.model_copy(
        update={"edge_notes": {k: v for k, v in outline.edge_notes.items() if k in keys}}
    )

    project = get_project(db, company_id, project_id, for_update=True)

    # The server measures; the UI never calculates final numbers itself.
    location = _location(db, project.id)
    result = measure_on(
        outline, selected_image(db, project.id), location, storage, checked_edges(db, project.id)
    )
    result = result.model_dump(mode="json")
    data = outline.model_dump(mode="json")  # corners exactly as sent

    new_revision = save_outline(db, project.id, body.revision, data, result)
    if new_revision is None:
        db.rollback()
        raise ApiError(
            409,
            "revision_conflict",
            "This drawing was saved somewhere else in the meantime, maybe in another tab. "
            "Reload it to see the latest version, then make your change again.",
        )
    # Changing a confirmed roof makes it a draft again. Its confirmed history stays.
    project.status = "draft"
    project.updated_at = func.now()
    db.commit()
    return OutlineSaved(revision=new_revision, result=result, status="draft")


def _measurement_out(row: Measurement) -> MeasurementOut:
    return MeasurementOut.model_validate(row, from_attributes=True)


@router.post(
    "/{project_id}/confirm",
    status_code=201,
    summary="Store a final measurement",
    responses={200: {"description": "This revision was confirmed already: the first row"}},
)
def confirm(
    project_id: uuid.UUID,
    body: ConfirmRequest,
    response: Response,
    db: Db,
    storage: Storage,
    company_id: CompanyId,
    user: CurrentUser,
) -> MeasurementOut:
    # The project row is locked until the end: two confirms at the same moment take
    # turns, and the second one finds the row the first one stored.
    project = get_project(db, company_id, project_id, for_update=True)
    already = db.execute(
        select(Measurement).where(
            Measurement.project_id == project.id, Measurement.outline_revision == body.revision
        )
    ).scalar_one_or_none()
    if already is not None:
        db.rollback()
        response.status_code = 200
        return _measurement_out(already)

    saved = db.execute(
        select(Outline).where(Outline.project_id == project.id).with_for_update()
    ).scalar_one()
    if saved.revision != body.revision:
        db.rollback()
        raise ApiError(
            409,
            "revision_conflict",
            "The drawing was changed after this version, maybe in another tab. Reload it, "
            "check the numbers, then confirm again.",
        )

    # Measure again on the server: a stored result is never trusted for a final number.
    outline = OutlineShape.model_validate(saved.data or {})
    image, location = selected_image(db, project.id), _location(db, project.id)
    result = measure_on(outline, image, location, storage, checked_edges(db, project.id))
    blockers = [i for i in result.issues if i.level == "blocker"]
    if blockers:
        db.rollback()
        raise ApiError(
            409,
            "not_ready",
            "This roof cannot be confirmed yet: " + " ".join(i.message for i in blockers),
            {"blockers": [i.model_dump(mode="json") for i in blockers]},
        )

    totals = result.totals
    last = db.execute(
        select(func.max(Measurement.version)).where(Measurement.project_id == project.id)
    ).scalar_one()
    row = Measurement(
        project_id=project.id,
        version=(last or 0) + 1,
        outline_revision=saved.revision,
        engine_version=result.engine_version,
        outline=outline.model_dump(mode="json"),
        result=result.model_dump(mode="json"),
        plan_area_m2=totals.plan_area_m2,
        area_m2=totals.area_m2,
        estimated_share=totals.estimated_share or 0.0,
        source=based_on(outline, image, location),
        confirmed_by=user.id,
    )
    before = newest_roof(db, project.id)
    db.add(row)
    log_action(
        db,
        user,
        "measurement_confirmed",
        project.name,
        project_id=project.id,
        version=row.version,
    )
    saved.result = row.result  # the stored result is the confirmed one
    project.status = "confirmed"
    project.updated_at = func.now()
    try:
        db.flush()
        products_again(db, before, row)
        tell_if_done(db, project.id)
        db.commit()
    except IntegrityError:
        # Another confirm of this revision got there first (the lock makes this rare);
        # the unique rule refused a second row. Answer with the first one.
        db.rollback()
        first = db.execute(
            select(Measurement).where(
                Measurement.project_id == project_id,
                Measurement.outline_revision == body.revision,
            )
        ).scalar_one_or_none()
        if first is None:
            raise
        response.status_code = 200
        return _measurement_out(first)
    db.refresh(row)
    return _measurement_out(row)


@router.post(
    "/{project_id}/prepare",
    status_code=202,
    summary="Prepare an address project again, after a failure or with only a rough photo",
)
def prepare_again(project_id: uuid.UUID, db: Db, company_id: CompanyId) -> ProjectDetail:
    project = get_project(db, company_id, project_id, for_update=True)
    location = db.execute(
        select(Location).where(Location.project_id == project.id).with_for_update()
    ).scalar_one_or_none()
    if location is None:
        raise ApiError(
            409, "not_an_address_project", "This project was made from an upload, not an address."
        )
    if location.prep_status in ("queued", "running"):
        raise ApiError(409, "already_preparing", "The photos are being collected already.")
    photos = list(db.execute(select(Image).where(Image.project_id == project.id)).scalars())
    saved = db.execute(
        select(Outline).where(Outline.project_id == project.id).with_for_update()
    ).scalar_one()
    if _only_rough(photos) and not _drawn_by_a_person(saved, location):
        # Look for better ones. The worker removes the files when it starts, and draws the
        # roof again on the new photo: the automatic drawing goes too.
        saved.revision, saved.data, saved.result = 0, {}, {}
        location.draft = None
        for photo in photos:
            db.delete(photo)
        photos = []
    has_photos = bool(photos)
    if location.prep_status == "ready" and has_photos:
        raise ApiError(409, "already_prepared", "This project already has its photos.")
    location.prep_status = "queued"
    if not has_photos:
        location.prep_step = ""  # from the start; otherwise from the step that failed
    location.prep_error = None
    location.prep_changed_at = func.now()
    db.commit()
    db.refresh(project)
    return project_detail(db, project)


@router.get("/{project_id}/measurements", summary="Confirmed versions, newest first")
def measurements(project_id: uuid.UUID, db: Db, company_id: CompanyId) -> list[MeasurementSummary]:
    project = get_project(db, company_id, project_id)
    rows = db.execute(
        select(Measurement)
        .where(Measurement.project_id == project.id)
        .order_by(Measurement.version.desc())
    ).scalars()
    return [MeasurementSummary.model_validate(r, from_attributes=True) for r in rows]
