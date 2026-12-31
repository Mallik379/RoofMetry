"""Making the PDF of a confirmed roof, for the endpoints and for background work.

    report, measured = add_report(db, storage, project, "roof")
    save_report(db, storage, report)

`add_report` does not commit; `save_report` does, and takes the file away when that fails."""

import uuid
from dataclasses import replace
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.credits import charge
from app.engine import Outline as OutlineShape
from app.engine import Result
from app.errors import ApiError
from app.materials import MaterialSettings
from app.measuring import selected_image, working_key
from app.models import Company, Image, Measurement, Outline, Project, Report, SidePhoto, Takeoff
from app.photos import ROUGH
from app.reports.product import product_pdf
from app.reports.roof import OlderPhoto, ReportFacts, SideView, roof_pdf
from app.site_checks import for_report
from app.storage import LocalStorage
from app.uploads import sha256


def confirmed_roof(db: Session, project_id: uuid.UUID) -> Measurement:
    """The newest confirmed roof, when the drawing is still that one."""
    revision = db.execute(
        select(Outline.revision).where(Outline.project_id == project_id)
    ).scalar_one()
    measured = db.execute(
        select(Measurement)
        .where(Measurement.project_id == project_id)
        .order_by(Measurement.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if measured is None:
        raise ApiError(
            409, "not_confirmed", "Confirm the measurement first. Then the report can be made."
        )
    if measured.outline_revision != revision:
        # The picture may have been changed too, so the old borders might not fit on it.
        raise ApiError(
            409,
            "changed_since_confirmed",
            "The roof was changed after it was confirmed. Confirm it again, then make the report.",
        )
    return measured


def facts_of(
    db: Session,
    storage: LocalStorage,
    project: Project,
    measured: Measurement,
    version: int,
    now: datetime,
) -> ReportFacts:
    """Raises FileNotFoundError when a picture is gone."""
    company = db.get(Company, project.company_id)
    image = selected_image(db, project.id)
    if image is None:
        raise FileNotFoundError(str(project.id))
    sides = db.execute(select(SidePhoto).where(SidePhoto.project_id == project.id)).scalars()
    outline = OutlineShape.model_validate(measured.outline)
    result = Result.model_validate(measured.result)
    return ReportFacts(
        company=company.name,
        contact=company.contact,
        colour=company.brand_colour,
        logo=storage.get(company.logo_key) if company.logo_key else None,
        customer=project.customer_name,
        address=project.address or project.name,
        units=project.display_units,
        version=version,
        made_at=now,
        measurement_version=measured.version,
        confirmed_at=measured.created_at,
        automatic=measured.automatic,
        outline=outline,
        result=result,
        source=measured.source,
        source_kind=image.source_kind,
        picture=storage.get(working_key(image)),
        side_views=tuple(SideView(s.side, storage.get(s.storage_key), s.taken_on) for s in sides),
        materials=MaterialSettings.model_validate(company.materials),
        older=_older(db, storage, image),
        checks=for_report(db, project.id, outline, result),
    )


def add_report(
    db: Session,
    storage: LocalStorage,
    project: Project,
    product: str,
    waste_pct: float | None = None,
) -> tuple[Report, Measurement]:
    """The caller holds the project's lock and commits with `save_report`. `waste_pct` is the
    waste this report highlights; without it, the one the roof was confirmed with."""
    measured = confirmed_roof(db, project.id)
    takeoff = None
    if product != "roof":
        takeoff = db.execute(
            select(Takeoff).where(Takeoff.measurement_id == measured.id, Takeoff.product == product)
        ).scalar_one_or_none()
        if takeoff is None:
            raise ApiError(409, "takeoff_missing", "Calculate this product first, then print it.")
        blockers = [i for i in takeoff.result.get("issues", []) if i["level"] == "blocker"]
        if blockers:
            raise ApiError(409, "not_ready", " ".join(i["message"] for i in blockers))
    now = db.execute(select(func.now())).scalar_one()
    last = db.execute(
        select(func.max(Report.version)).where(
            Report.project_id == project.id, Report.product == product
        )
    ).scalar_one()
    version = (last or 0) + 1
    try:
        facts = facts_of(db, storage, project, measured, version, now)
        if waste_pct is not None:
            outline = facts.outline.model_copy(update={"waste_pct": waste_pct})
            facts = replace(facts, outline=outline)
        data = roof_pdf(facts) if takeoff is None else product_pdf(facts, product, takeoff.result)
    except FileNotFoundError:
        raise ApiError(
            409, "file_missing", "A picture of this project is missing, so no report can be made."
        ) from None
    if product != "roof" and last is None:
        charge(db, project.company_id, project.id, product)
    report = new_report(
        storage,
        str(project.id),
        data,
        product,
        version,
        project_id=project.id,
        measurement_id=measured.id,
    )
    db.add(report)
    return report, measured


def new_report(
    storage: LocalStorage, folder: str, data: bytes, product: str, version: int, **owner
) -> Report:
    report_id = uuid.uuid4()
    key = f"{folder}/reports/{report_id}.pdf"
    storage.put(key, data)
    return Report(
        id=report_id,
        product=product,
        version=version,
        storage_key=key,
        sha256=sha256(data),
        size_bytes=len(data),
        **owner,
    )


def save_report(db: Session, storage: LocalStorage, report: Report) -> None:
    key = report.storage_key
    try:
        db.commit()
    except BaseException:
        db.rollback()
        storage.delete(key)
        raise
    db.refresh(report)


def _older(db: Session, storage: LocalStorage, image: Image) -> OlderPhoto | None:
    """The oldest photo of the roof that shows it, when it is at least a year older."""
    if image.origin != "address" or image.captured_from is None:
        return None
    others = db.execute(
        select(Image)
        .where(
            Image.project_id == image.project_id,
            Image.id != image.id,
            Image.origin == "address",
            Image.captured_to <= image.captured_from - timedelta(days=365),
            Image.width_px == image.width_px,
            Image.height_px == image.height_px,
        )
        .order_by(Image.captured_to)
    ).scalars()
    for other in others:
        reasons = (other.rating or {}).get("reasons", [])
        if "incomplete" in reasons or ROUGH in reasons:
            continue
        try:
            picture = storage.get(working_key(other))
        except FileNotFoundError:
            continue
        days = {
            "captured_from": (other.captured_from or other.captured_to).isoformat(),
            "captured_to": other.captured_to.isoformat(),
        }
        return OlderPhoto(picture, days, other.attribution or "")
    return None
