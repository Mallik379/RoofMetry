"""Reports: make the PDF of a confirmed roof, list the versions, download one."""

import logging
import re
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.audit import log as log_action
from app.deps import CurrentUser, Db, current_company_id, get_storage
from app.engine import Outline as OutlineShape
from app.engine import Result
from app.errors import ApiError
from app.measuring import selected_image, working_key
from app.models import Company, Measurement, Outline, Project, Report, SidePhoto
from app.projects import get_project
from app.reports.roof import ReportFacts, SideView, plain, roof_pdf
from app.storage import LocalStorage
from app.uploads import sha256

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["reports"])

Storage = Annotated[LocalStorage, Depends(get_storage)]
CompanyId = Annotated[uuid.UUID, Depends(current_company_id)]


class ReportRequest(BaseModel):
    product: Literal["roof"] = "roof"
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
        data = roof_pdf(
            ReportFacts(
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
            )
        )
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
    name = plain(project.address or project.name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9 ,.-]+", " ", name).strip(" .")[:100] or "Roof"
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{name} - Roof Report {report.version}.pdf"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
