"""Reports: make the PDF of a confirmed roof, list the versions, download one."""

import re
import unicodedata
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.audit import log as log_action
from app.deps import CurrentUser, Db, current_company_id, get_storage
from app.engine import Outline as OutlineShape
from app.engine import Result
from app.errors import ApiError
from app.exports import Exported, as_csv, as_dxf, as_geojson, as_json
from app.grid import grid_for
from app.making_reports import add_report, save_report
from app.models import BuildingGroup, Location, Measurement, Project, Report
from app.projects import get_project
from app.storage import LocalStorage
from app.takeoffs import PRODUCTS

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
    if body.customer is not None:
        project.customer_name = body.customer.strip()
    report, measured = add_report(db, storage, project, body.product)
    log_action(
        db,
        user,
        "report_made",
        project.name,
        project_id=project.id,
        product=body.product,
        version=report.version,
    )
    save_report(db, storage, report)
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
        select(Report, Project, BuildingGroup)
        .outerjoin(Project, Project.id == Report.project_id)
        .outerjoin(BuildingGroup, BuildingGroup.id == Report.group_id)
        .where(
            Report.id == report_id,
            or_(Project.company_id == company_id, BuildingGroup.company_id == company_id),
        )
    ).one_or_none()
    if found is None:
        raise ApiError(404, "not_found", "This report does not exist.")
    report, project, group = found
    return report_file(project or group, storage, report)


def report_file(of: Project | BuildingGroup, storage: LocalStorage, report: Report) -> Response:
    try:
        data = storage.get(report.storage_key)
    except FileNotFoundError:
        raise ApiError(404, "file_missing", "The file of this report is missing.") from None
    title = "Buildings Report" if report.group_id else TITLES[report.product]
    return _file(of, data, "application/pdf", f"{title} {report.version}.pdf")


def _file(of: Project | BuildingGroup, data: bytes, media_type: str, ending: str) -> Response:
    name = unicodedata.normalize("NFKD", of.address or of.name).encode("ascii", "ignore").decode()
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
