"""The photos of the four sides of a building, for the report (API-19, first part)."""

import logging
import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.deps import Db, current_company_id, get_scan, get_storage
from app.errors import ApiError
from app.models import SidePhoto
from app.projects import get_project
from app.scanner import Scan, read_upload
from app.side_photos import save_side_photo
from app.storage import LocalStorage
from app.uploads import MAX_SIDE_BYTES, UploadRefused, clean_photo

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects/{project_id}/side-photos", tags=["side photos"])

Storage = Annotated[LocalStorage, Depends(get_storage)]
CompanyId = Annotated[uuid.UUID, Depends(current_company_id)]
Side = Literal["north", "east", "south", "west"]


class SidePhotoOut(BaseModel):
    side: Side
    taken_on: date | None
    tag: str  # another one for every new photo, so a browser never shows the old one


def _out(row: SidePhoto) -> SidePhotoOut:
    tag = row.storage_key.rsplit("/", 1)[-1].removesuffix(".jpg")
    return SidePhotoOut(side=row.side, taken_on=row.taken_on, tag=tag)


def _row(db: Db, project_id: uuid.UUID, side: str) -> SidePhoto | None:
    return db.get(SidePhoto, (project_id, side), populate_existing=True)


def _drop(storage: LocalStorage, key: str) -> None:
    try:
        storage.delete(key)
    except OSError:  # the photo is gone for the user either way
        log.exception("a side photo's file could not be deleted")


@router.get("", summary="Which sides have a photo")
def list_sides(project_id: uuid.UUID, db: Db, company_id: CompanyId) -> list[SidePhotoOut]:
    project = get_project(db, company_id, project_id)
    rows = db.execute(select(SidePhoto).where(SidePhoto.project_id == project.id)).scalars()
    return [_out(r) for r in rows]


@router.put("/{side}", summary="Store the photo of one side; it replaces the one before")
def put_side(
    project_id: uuid.UUID,
    side: Side,
    db: Db,
    storage: Storage,
    company_id: CompanyId,
    scan: Annotated[Scan, Depends(get_scan)],
    file: Annotated[UploadFile, File()],
    taken_on: Annotated[date | None, Form()] = None,
) -> SidePhotoOut:
    project = get_project(db, company_id, project_id)
    try:
        photo, day = clean_photo(read_upload(file, MAX_SIDE_BYTES, scan))
    except UploadRefused as error:
        raise ApiError(error.status, error.code, error.message) from None
    key = f"{project.id}/sides/{uuid.uuid4()}.jpg"
    storage.put(key, photo)
    try:
        before = save_side_photo(db, project.id, side, key, taken_on or day)
        db.commit()
    except BaseException:
        db.rollback()
        storage.delete(key)
        raise
    if before:
        _drop(storage, before)
    return _out(_row(db, project.id, side))


@router.get("/{side}", summary="The photo of one side")
def read_side(
    project_id: uuid.UUID, side: Side, db: Db, storage: Storage, company_id: CompanyId
) -> Response:
    project = get_project(db, company_id, project_id)
    row = _row(db, project.id, side)
    try:
        data = storage.get(row.storage_key) if row else None
    except FileNotFoundError:
        data = None
    if data is None:
        raise ApiError(404, "no_side_photo", "There is no photo of this side.")
    headers = {"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"}
    return Response(data, media_type="image/jpeg", headers=headers)


@router.delete("/{side}", status_code=204, summary="Remove the photo of one side")
def remove_side(
    project_id: uuid.UUID, side: Side, db: Db, storage: Storage, company_id: CompanyId
) -> None:
    project = get_project(db, company_id, project_id, for_update=True)
    row = _row(db, project.id, side)
    if row is None:
        return
    key = row.storage_key
    db.delete(row)
    db.commit()
    _drop(storage, key)
