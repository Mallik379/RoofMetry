"""Numbers a person measured on site (API-19). See `app/site_checks.py`."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select

from app.deps import CurrentUser, Db, current_company_id, get_storage
from app.engine import Outline as OutlineShape
from app.engine import Result
from app.errors import ApiError
from app.materials import M_PER_FT, SQFT
from app.measuring import measure_on, selected_image
from app.models import CheckedValue, Location, Measurement, Outline
from app.projects import get_project
from app.site_checks import UnknownKey, calculated, checked_edges, newest_checks
from app.storage import LocalStorage

router = APIRouter(prefix="/api/projects/{project_id}/checked-values", tags=["checked on site"])

CompanyId = Annotated[uuid.UUID, Depends(current_company_id)]
# What a person may send, the unit it is kept in, and how much of that one is.
UNITS = {
    "ft": ("m", M_PER_FT),
    "m": ("m", 1.0),
    "sqft": ("m2", SQFT),
    "squares": ("m2", 100 * SQFT),
    "m2": ("m2", 1.0),
    "pitch12": ("pitch12", 1.0),
    "count": ("count", 1.0),
}


class CheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=200)
    value: float = Field(ge=0, le=1_000_000, allow_inf_nan=False)
    unit: Literal["ft", "m", "sqft", "squares", "m2", "pitch12", "count"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class CheckOut(BaseModel):
    key: str
    label: str | None  # None when the border is no longer part of the roof
    calculated: float | None  # what the app said when the value was entered
    value: float
    unit: str  # m, m2, pitch12 or count
    note: str
    created_at: datetime


class CheckSaved(BaseModel):
    check: CheckOut
    result: dict[str, Any]  # the drawing's result, with a warning when a length does not fit


def _confirmed(db: Db, project_id: uuid.UUID) -> Measurement | None:
    return db.execute(
        select(Measurement)
        .where(Measurement.project_id == project_id)
        .order_by(Measurement.version.desc())
        .limit(1)
    ).scalar_one_or_none()


def _out(row: CheckedValue, label: str | None) -> CheckOut:
    return CheckOut(
        key=row.key,
        label=label,
        calculated=row.measured,
        value=row.value,
        unit=row.unit,
        note=row.note,
        created_at=row.created_at,
    )


@router.get("", summary="The newest value checked on site for every number")
def list_checks(project_id: uuid.UUID, db: Db, company_id: CompanyId) -> list[CheckOut]:
    project = get_project(db, company_id, project_id)
    roof = _confirmed(db, project.id)
    if roof is None:
        return []
    outline, result = OutlineShape.model_validate(roof.outline), Result.model_validate(roof.result)
    out = []
    for row in newest_checks(db, project.id):
        try:
            label = calculated(row.key, outline, result).label
        except UnknownKey:
            label = None
        out.append(_out(row, label))
    return out


@router.post("", status_code=201, summary="Store a number that was measured on site")
def add_check(
    project_id: uuid.UUID,
    body: CheckIn,
    db: Db,
    company_id: CompanyId,
    user: CurrentUser,
    storage: Annotated[LocalStorage, Depends(get_storage)],
) -> CheckSaved:
    project = get_project(db, company_id, project_id, for_update=True)
    roof = _confirmed(db, project.id)
    if roof is None:
        raise ApiError(
            409, "not_confirmed", "Confirm the measurement first. Then enter values from the site."
        )
    try:
        app_says = calculated(
            body.key,
            OutlineShape.model_validate(roof.outline),
            Result.model_validate(roof.result),
        )
    except UnknownKey:
        raise ApiError(
            422, "unknown_key", "The confirmed roof has no such number. Reload the page."
        ) from None
    unit, per = UNITS[body.unit]
    if unit != app_says.unit:
        raise ApiError(422, "wrong_unit", f"{app_says.label} cannot be given in this unit.")
    row = CheckedValue(
        measurement_id=roof.id,
        key=body.key,
        measured=app_says.value,
        value=body.value * per,
        unit=unit,
        note=body.note,
        checked_by=user.id,
    )
    db.add(row)
    db.flush()
    # The drawing stays as it is, corner by corner. Only its list of warnings is new.
    draft = db.get(Outline, project.id, with_for_update=True, populate_existing=True)
    result = measure_on(
        OutlineShape.model_validate(draft.data),
        selected_image(db, project.id),
        db.get(Location, project.id),
        storage,
        checked_edges(db, project.id),
    ).model_dump(mode="json")
    draft.result = result
    out = _out(row, app_says.label)
    db.commit()
    return CheckSaved(check=out, result=result)
