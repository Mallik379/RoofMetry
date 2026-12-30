"""From a customer's request to a project."""

import logging
import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.address import AddressFinder
from app.audit import log_automatic
from app.customer_requests import with_state
from app.errors import ApiError
from app.models import CustomerRequest, Location, Project, Website
from app.projects import create_project
from app.routes.projects import project_from_file
from app.storage import LocalStorage
from app.uploads import detect_kind

log = logging.getLogger(__name__)


def project_of(
    db: Session,
    storage: LocalStorage,
    finder: AddressFinder,
    row: CustomerRequest,
    source_kind: str,
    belongs: Callable[[Project], None],
) -> Project:
    """The project with everything the customer gave. Commits."""
    name = (row.address or row.contact_name)[:200]
    if row.upload_key:
        try:
            data = storage.get(row.upload_key)
        except FileNotFoundError:
            raise ApiError(409, "file_missing", "The file of this request is missing.") from None
        if detect_kind(data) in ("pdf", "dxf"):
            source_kind = "drawing"
        return project_from_file(
            db, storage, row.company_id, name, data, row.upload_name, source_kind,
            address=row.address, also=belongs,
        )  # fmt: skip
    project = create_project(db, row.company_id, name, address=row.address)
    db.add(
        Location(
            project_id=project.id,
            label=row.address,
            lon=row.lon,
            lat=row.lat,
            # The customer pointed at the building, or at a spot on the photo.
            match="exact" if row.building else "approximate",
            geocoder=finder.geocoder.name,
            building_id=row.building_id,
            building=row.building,
            building_source=(
                (f"overture {finder.overture.release}" if row.building_id else "customer")
                if row.building
                else ""
            ),
        )
    )
    belongs(project)
    db.commit()
    return project


def prepare_by_itself(
    db: Session, storage: LocalStorage, finder: AddressFinder, request_id: uuid.UUID
) -> None:
    """The project of a new request, when its website says so (`auto_prepare`). A request
    that waits for its payment waits here too. Never fails: a person can still start it."""
    try:
        found = db.execute(
            with_state(CustomerRequest)
            .join(Website, Website.id == CustomerRequest.website_id)
            .where(CustomerRequest.id == request_id, Website.auto_prepare)
            .with_for_update(of=CustomerRequest)
        ).one_or_none()
        if found is None or found.state != "new":
            db.rollback()
            return
        row = found[0]

        def belongs(project: Project) -> None:
            give_to_customer(row, project)
            log_automatic(
                db, row.company_id, "automatic", "request_started", str(row.id),
                project_id=project.id,
            )  # fmt: skip

        project_of(db, storage, finder, row, "drawing", belongs)
    except Exception:
        db.rollback()
        log.exception("request %s could not be prepared", request_id)


def give_to_customer(row: CustomerRequest, project: Project) -> None:
    row.project_id = project.id
    project.customer_name = row.contact_name[:200]
    project.customer_user_id = row.customer_user_id
