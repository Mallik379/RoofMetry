"""Gutters and the other products beside the roof (API-20)."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from app.customer_requests import tell_if_done
from app.deps import Db, current_company_id
from app.errors import ApiError
from app.models import Measurement, Takeoff
from app.product_takeoffs import newest_roof, store
from app.projects import get_project
from app.takeoffs import PRODUCTS

router = APIRouter(prefix="/api/projects/{project_id}/takeoffs", tags=["products"])

CompanyId = Annotated[uuid.UUID, Depends(current_company_id)]
ProductName = Literal["gutter", "fascia", "siding", "commercial"]


class TakeoffOut(BaseModel):
    product: str
    measurement_version: int
    options: dict[str, Any]
    result: dict[str, Any]
    updated_at: datetime


def _out(row: Takeoff, roof: Measurement) -> TakeoffOut:
    return TakeoffOut(
        product=row.product,
        measurement_version=roof.version,
        options=row.options,
        result=row.result,
        updated_at=row.updated_at,
    )


@router.put("/{product}", summary="Calculate a product from the newest confirmed roof")
def put_takeoff(
    project_id: uuid.UUID,
    product: ProductName,
    db: Db,
    company_id: CompanyId,
    options: Annotated[dict[str, Any], Body()],
) -> TakeoffOut:
    try:
        chosen = PRODUCTS[product].options.model_validate(options)
    except ValidationError as error:
        raise RequestValidationError(error.errors(include_url=False)) from None
    project = get_project(db, company_id, project_id, for_update=True)
    roof = newest_roof(db, project.id)
    if roof is None:
        raise ApiError(409, "not_confirmed", "Confirm the roof first. Then this can be calculated.")
    row = store(db, roof, product, chosen)
    tell_if_done(db, project.id)
    db.commit()
    db.refresh(row)
    return _out(row, roof)


@router.get("/{product}", summary="The stored result of a product")
def get_takeoff(
    project_id: uuid.UUID, product: ProductName, db: Db, company_id: CompanyId
) -> TakeoffOut:
    project = get_project(db, company_id, project_id)
    roof = newest_roof(db, project.id)
    row = (
        roof
        and db.execute(
            select(Takeoff).where(Takeoff.measurement_id == roof.id, Takeoff.product == product)
        ).scalar_one_or_none()
    )
    if not row:
        raise ApiError(404, "takeoff_not_found", "This product was not calculated yet.")
    return _out(row, roof)
