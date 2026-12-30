"""Storing a final measurement: the one place, for a person and for the worker."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.credits import charge
from app.customer_requests import tell_if_done
from app.engine import Outline as OutlineShape
from app.engine import Result
from app.measuring import based_on
from app.models import Image, Location, Measurement, Outline, Project
from app.product_takeoffs import again as products_again
from app.product_takeoffs import newest_roof
from app.webhooks import tell_confirmed


def store_measurement(
    db: Session,
    project: Project,
    saved: Outline,
    outline: OutlineShape,
    result: Result,
    image: Image | None,
    location: Location | None,
    by: uuid.UUID | None,
) -> Measurement:
    """`by` None: nobody looked at it. The caller holds the locks of the project and its
    outline, has checked the result, and commits. IntegrityError: confirmed already."""
    totals = result.totals
    last = db.execute(
        select(func.max(Measurement.version)).where(Measurement.project_id == project.id)
    ).scalar_one()
    if last is None:  # correcting and confirming again is free
        from_file = image is not None and image.origin != "address"
        charge(db, project.company_id, project.id, "roof", from_file=from_file)
    before = newest_roof(db, project.id)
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
        confirmed_by=by,
        automatic=by is None,
    )
    db.add(row)
    saved.result = row.result  # the stored result is the confirmed one
    project.status = "confirmed"
    project.updated_at = func.now()
    db.flush()
    products_again(db, before, row)
    tell_if_done(db, project.id)
    tell_confirmed(db, project, row)
    return row
