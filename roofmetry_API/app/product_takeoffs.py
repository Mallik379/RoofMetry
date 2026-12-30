"""Stores what each product needs, beside the confirmed roof it was worked out from."""

import logging
import uuid

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engine import Outline as OutlineShape
from app.engine import Result
from app.grid import grid_for
from app.measuring import selected_image
from app.models import Location, Measurement, Takeoff
from app.takeoffs import PRODUCTS, Roof, calculate
from app.takeoffs.common import Options

log = logging.getLogger(__name__)


def newest_roof(db: Session, project_id: uuid.UUID) -> Measurement | None:
    return db.execute(
        select(Measurement)
        .where(Measurement.project_id == project_id)
        .order_by(Measurement.version.desc())
        .limit(1)
    ).scalar_one_or_none()


def roof_of(db: Session, measurement: Measurement) -> Roof:
    location = db.get(Location, measurement.project_id)
    image = selected_image(db, measurement.project_id)
    outline = OutlineShape.model_validate(measurement.outline)
    result = Result.model_validate(measurement.result)
    if location is None or image is None or image.origin != "address":
        return Roof(outline, result)
    x, y = (image.rating or {}).get("shift_px") or (0, 0)
    grid = grid_for(location.lon, location.lat, location.building)
    return Roof(outline, result, location.heights or {}, grid, (x, y))


def store(db: Session, measurement: Measurement, product: str, options: Options) -> Takeoff:
    """Works it out and keeps it, in place of the one before for the same roof."""
    result = calculate(product, roof_of(db, measurement), options).model_dump(mode="json")
    row = db.execute(
        select(Takeoff)
        .where(Takeoff.measurement_id == measurement.id, Takeoff.product == product)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        row = Takeoff(measurement_id=measurement.id, product=product)
        db.add(row)
    row.options = options.model_dump(mode="json")
    row.result = result
    row.updated_at = func.now()
    db.flush()
    return row


def again(db: Session, before: Measurement | None, now: Measurement) -> None:
    """After a new confirmation: every product again, with the same options."""
    if before is None:
        return
    rows = db.execute(select(Takeoff).where(Takeoff.measurement_id == before.id)).scalars()
    for row in list(rows):
        try:
            options = PRODUCTS[row.product].options.model_validate(row.options)
        except (KeyError, ValidationError):  # options of an older version of the app
            log.warning("a takeoff's stored options do not fit any more")
            continue
        store(db, now, row.product, options)
