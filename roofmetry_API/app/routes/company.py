"""The company itself: name, colour, contact line, logo and material settings."""

import re
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log as log_action
from app.company import set_logo
from app.deps import CurrentUser, Db, Manager, get_scan, get_storage
from app.errors import ApiError
from app.materials import MaterialSettings
from app.models import Company
from app.scanner import Scan, read_upload
from app.storage import LocalStorage
from app.uploads import MAX_LOGO_BYTES

router = APIRouter(prefix="/api/company", tags=["company"])

Storage = Annotated[LocalStorage, Depends(get_storage)]


def one_line(value: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())


class CompanyDetail(BaseModel):
    id: uuid.UUID
    name: str
    brand_colour: str
    contact: str
    # Another one for every new logo, so a browser never shows the old one. Empty: no logo.
    logo_tag: str | None
    materials: MaterialSettings


class CompanyChange(BaseModel):
    name: str = Field(max_length=120)
    brand_colour: str
    contact: str = Field(default="", max_length=200)
    # Left out keeps them; a value left out inside becomes the usual one again.
    materials: MaterialSettings | None = None

    @field_validator("name", "contact")
    @classmethod
    def _line(cls, value: str) -> str:
        return one_line(value)

    @field_validator("name")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("brand_colour")
    @classmethod
    def _colour(cls, value: str) -> str:
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("give a colour such as #1f4e79")
        return value.lower()


def _out(row: Company) -> CompanyDetail:
    return CompanyDetail(
        id=row.id,
        name=row.name,
        brand_colour=row.brand_colour,
        contact=row.contact,
        logo_tag=row.logo_key.rsplit("/logo-")[-1].removesuffix(".png") if row.logo_key else None,
        materials=MaterialSettings.model_validate(row.materials),
    )


def _mine(db: Session, company_id: uuid.UUID, *, lock: bool = False) -> Company:
    question = select(Company).where(Company.id == company_id)
    return db.execute(question.with_for_update() if lock else question).scalar_one()


@router.get("", summary="The company I am working in")
def read(db: Db, user: CurrentUser) -> CompanyDetail:
    return _out(_mine(db, user.company_id))


@router.put("", summary="Change name, colour, contact line and material settings")
def change(body: CompanyChange, db: Db, user: Manager) -> CompanyDetail:
    row = _mine(db, user.company_id, lock=True)
    row.name, row.brand_colour, row.contact = body.name, body.brand_colour, body.contact
    if body.materials is not None:
        # Only what differs, so a better usual value reaches every company that never
        # chose its own.
        row.materials = body.materials.model_dump(exclude_defaults=True)
    log_action(db, user, "company_changed", body.name)
    db.commit()
    return _out(row)


@router.get(
    "/logo",
    summary="The logo",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
def read_logo(db: Db, storage: Storage, user: CurrentUser) -> Response:
    key = _mine(db, user.company_id).logo_key
    try:
        data = storage.get(key) if key else None
    except FileNotFoundError:
        data = None
    if data is None:
        raise ApiError(404, "no_logo", "This company has no logo yet.")
    headers = {"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"}
    return Response(data, media_type="image/png", headers=headers)


@router.put("/logo", summary="Store the logo; it replaces the one before")
def put_logo(
    db: Db,
    storage: Storage,
    user: Manager,
    scan: Annotated[Scan, Depends(get_scan)],
    file: Annotated[UploadFile, File()],
) -> CompanyDetail:
    data = read_upload(file, MAX_LOGO_BYTES, scan)
    row = _mine(db, user.company_id, lock=True)
    log_action(db, user, "logo_changed")
    set_logo(db, storage, row, data)
    return _out(row)


@router.delete("/logo", status_code=204, summary="Remove the logo")
def remove_logo(db: Db, storage: Storage, user: Manager) -> None:
    row = _mine(db, user.company_id, lock=True)
    if row.logo_key:
        log_action(db, user, "logo_changed")
        set_logo(db, storage, row, None)
