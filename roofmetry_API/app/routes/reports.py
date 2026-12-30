"""Reports: make the PDF of a confirmed roof, list the versions, download one."""

import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.audit import log as log_action
from app.deps import CurrentUser, Db, current_company_id, get_storage
from app.engine import Outline as OutlineShape
from app.engine import Result
from app.errors import ApiError
from app.exports import Exported, as_csv, as_dxf, as_geojson, as_json
from app.grid import grid_for
from app.materials import MaterialSettings
from app.measuring import selected_image, working_key
from app.models import (
    Company,
    Image,
    Location,
    Measurement,
    Outline,
    Project,
    Report,
    SidePhoto,
    Takeoff,
)
from app.photos import ROUGH
from app.projects import get_project
from app.reports.product import product_pdf
from app.reports.roof import OlderPhoto, ReportFacts, SideView, plain, roof_pdf
from app.site_checks import for_report
from app.storage import LocalStorage
from app.takeoffs import PRODUCTS
from app.uploads import sha256

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["reports"])

Storage = Annotated[LocalStorage, Depends(get_storage)]
CompanyId = Annotated[uuid.UUID, Depends(current_company_id)]


class ReportRequest(BaseModel):
    product: Literal["roof", "gutter", "fascia", "siding", "commercial"] = "roof"
    # Who it is for: name, phone, email. Left out keeps what was given before.
    customer: str | None = Field(default=None, max_length=200)


class ReportOut(BaseModel):
    id: uuid.UUID
    product: str
    version: int
    measurement_version: int
    size_bytes: int
    created_at: datetime


class ReportList(BaseModel):
    customer: str
    reports: list[ReportOut]


def _out(report: Report, measurement_version: int) -> ReportOut:
    return ReportOut(
        id=report.id,
        product=report.product,
        version=report.version,
        measurement_version=measurement_version,
        size_bytes=report.size_bytes,
        created_at=report.created_at,
    )


def _older(db: Db, storage: LocalStorage, image: Image) -> OlderPhoto | None:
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


@router.post("/projects/{project_id}/reports", status_code=201, summary="Make the PDF report")
def make_report(
    project_id: uuid.UUID,
    body: ReportRequest,
    db: Db,
    storage: Storage,
    company_id: CompanyId,
    user: CurrentUser,
) -> ReportOut:
    # Locked: two reports asked for at once get two versions.
    project = get_project(db, company_id, project_id, for_update=True)
    revision = db.execute(
        select(Outline.revision).where(Outline.project_id == project.id)
    ).scalar_one()
    measured = db.execute(
        select(Measurement)
        .where(Measurement.project_id == project.id)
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
    takeoff = None
    if body.product != "roof":
        takeoff = db.execute(
            select(Takeoff).where(
                Takeoff.measurement_id == measured.id, Takeoff.product == body.product
            )
        ).scalar_one_or_none()
        if takeoff is None:
            raise ApiError(409, "takeoff_missing", "Calculate this product first, then print it.")
        blockers = [i for i in takeoff.result.get("issues", []) if i["level"] == "blocker"]
        if blockers:
            raise ApiError(409, "not_ready", " ".join(i["message"] for i in blockers))
    if body.customer is not None:
        project.customer_name = body.customer.strip()
    image = selected_image(db, project.id)
    company = db.get(Company, company_id)
    sides = db.execute(select(SidePhoto).where(SidePhoto.project_id == project.id)).scalars()
    now = db.execute(select(func.now())).scalar_one()
    last = db.execute(
        select(func.max(Report.version)).where(
            Report.project_id == project.id, Report.product == body.product
        )
    ).scalar_one()
    version = (last or 0) + 1
    try:
        facts = ReportFacts(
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
            outline=OutlineShape.model_validate(measured.outline),
            result=Result.model_validate(measured.result),
            source=measured.source,
            source_kind=image.source_kind,
            picture=storage.get(working_key(image)),
            side_views=tuple(
                SideView(s.side, storage.get(s.storage_key), s.taken_on) for s in sides
            ),
            materials=MaterialSettings.model_validate(company.materials),
            older=_older(db, storage, image),
            checks=for_report(
                db,
                project.id,
                OutlineShape.model_validate(measured.outline),
                Result.model_validate(measured.result),
            ),
        )
        if body.product == "roof":
            data = roof_pdf(facts)
        else:
            data = product_pdf(facts, body.product, takeoff.result)
    except FileNotFoundError:
        db.rollback()
        raise ApiError(
            409, "file_missing", "A picture of this project is missing, so no report can be made."
        ) from None
    report_id = uuid.uuid4()
    key = f"{project.id}/reports/{report_id}.pdf"
    report = Report(
        id=report_id,
        project_id=project.id,
        measurement_id=measured.id,
        product=body.product,
        version=version,
        storage_key=key,
        sha256=sha256(data),
        size_bytes=len(data),
    )
    storage.put(key, data)
    try:
        db.add(report)
        log_action(
            db,
            user,
            "report_made",
            project.name,
            project_id=project.id,
            product=body.product,
            version=version,
        )
        db.commit()
    except BaseException:
        db.rollback()
        storage.delete(key)
        raise
    db.refresh(report)
    return _out(report, measured.version)


@router.get("/projects/{project_id}/reports", summary="Reports of a project, newest first")
def list_reports(project_id: uuid.UUID, db: Db, company_id: CompanyId) -> ReportList:
    project = get_project(db, company_id, project_id)
    rows = db.execute(
        select(Report, Measurement.version)
        .join(Measurement, Measurement.id == Report.measurement_id)
        .where(Report.project_id == project.id)
        .order_by(Report.created_at.desc(), Report.version.desc())
    ).all()
    return ReportList(customer=project.customer_name, reports=[_out(r, v) for r, v in rows])


@router.get("/reports/{report_id}/download", summary="The PDF file")
def download(report_id: uuid.UUID, db: Db, storage: Storage, company_id: CompanyId) -> Response:
    found = db.execute(
        select(Report, Project)
        .join(Project, Project.id == Report.project_id)
        .where(Report.id == report_id, Project.company_id == company_id)
    ).one_or_none()
    if found is None:
        raise ApiError(404, "not_found", "This report does not exist.")
    report, project = found
    try:
        data = storage.get(report.storage_key)
    except FileNotFoundError:
        raise ApiError(404, "file_missing", "The file of this report is missing.") from None
    return _file(project, data, "application/pdf", f"{TITLES[report.product]} {report.version}.pdf")


def _file(project: Project, data: bytes, media_type: str, ending: str) -> Response:
    name = plain(project.address or project.name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9 ,.-]+", " ", name).strip(" .")[:100] or "Roof"
    return Response(
        data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name} - {ending}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


TITLES = {"roof": "Roof Report"} | {k: p.title.title() for k, p in PRODUCTS.items()}

KINDS = {
    "json": "application/json",
    "csv": "text/csv; charset=utf-8",
    "geojson": "application/geo+json",
    "dxf": "application/dxf",
}


@router.get(
    "/projects/{project_id}/export/{kind}",
    summary="The confirmed measurement as JSON, CSV, GeoJSON or DXF",
    response_class=Response,
)
def export(
    project_id: uuid.UUID,
    kind: Literal["json", "csv", "geojson", "dxf"],
    db: Db,
    company_id: CompanyId,
    user: CurrentUser,
    version: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> Response:
    """The newest confirmed version, or the one asked for."""
    project = get_project(db, company_id, project_id)
    question = select(Measurement).where(Measurement.project_id == project.id)
    if version is not None:
        question = question.where(Measurement.version == version)
    row = db.execute(question.order_by(Measurement.version.desc()).limit(1)).scalar_one_or_none()
    if row is None and version is not None:
        raise ApiError(404, "measurement_not_found", "This version does not exist.")
    if row is None:
        raise ApiError(409, "not_confirmed", "Confirm the measurement first. Then export it.")
    facts = Exported(
        name=project.name,
        address=project.address,
        units=project.display_units,
        version=row.version,
        confirmed_at=row.created_at,
        outline=OutlineShape.model_validate(row.outline),
        result=Result.model_validate(row.result),
        source=row.source,
    )
    if kind == "geojson":
        location = db.get(Location, project.id)
        if location is None:
            raise ApiError(
                409,
                "no_place",
                "This project was made from an upload, so its place on the earth is not known. "
                "Use DXF instead.",
            )
        data = as_geojson(facts, grid_for(location.lon, location.lat, location.building))
    else:
        data = {"json": as_json, "csv": as_csv, "dxf": as_dxf}[kind](facts)
    log_action(
        db, user, "exported", project.name, project_id=project.id, kind=kind, version=row.version
    )
    db.commit()
    return _file(project, data, KINDS[kind], f"Roof {row.version}.{kind}")
