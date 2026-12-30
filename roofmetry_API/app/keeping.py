"""The worker's part of "your data" (API-36): makes exports, removes old ones, erases projects
that were kept long enough and companies that were closed 30 days ago, and deletes files."""

import logging
import tempfile
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app import letters
from app.erasing import (
    delete_files,
    erase_company,
    erase_project,
    erase_request,
    export_key,
)
from app.exporting import write_export
from app.models import (
    Company,
    CustomerRequest,
    Export,
    FileDeletion,
    Measurement,
    Outline,
    Project,
    Report,
    User,
)
from app.settings import get_settings
from app.storage import LocalStorage

log = logging.getLogger(__name__)

EXPORT_DAYS = 7
CLOSING_DAYS = 30
LEASE = timedelta(minutes=30)
ATTEMPTS = 3
LOOK_EVERY_S = 600.0


# --- what is old ----------------------------------------------------------------------------------


def _latest(column, project):
    return func.coalesce(
        select(func.max(column)).where(project).correlate(Project).scalar_subquery(),
        Project.updated_at,
    )


# The last time anybody did something with the project.
LAST_USED = func.greatest(
    Project.updated_at,
    _latest(Outline.updated_at, Outline.project_id == Project.id),
    _latest(Measurement.created_at, Measurement.project_id == Project.id),
    _latest(Report.created_at, Report.project_id == Project.id),
)


def _older(moment, days, late: timedelta):
    return moment < func.now() - func.make_interval(0, 0, 0, days) - late


def old_projects(late: timedelta = timedelta(0)):
    return (
        select(Project.id)
        .join(Company, Company.id == Project.company_id)
        .where(Company.retention_days.is_not(None))
        .where(_older(LAST_USED, Company.retention_days, late))
    )


def old_requests(late: timedelta = timedelta(0)):
    """Those that never became a project."""
    return (
        select(CustomerRequest.id)
        .join(Company, Company.id == CustomerRequest.company_id)
        .where(CustomerRequest.project_id.is_(None), CustomerRequest.erased_at.is_(None))
        .where(Company.retention_days.is_not(None))
        .where(_older(CustomerRequest.created_at, Company.retention_days, late))
    )


def would_go(db: Session, company_id: uuid.UUID, days: int) -> tuple[int, int]:
    """Projects and requests that this time would erase now."""
    now = timedelta(0)
    projects = select(func.count()).where(
        Project.company_id == company_id, _older(LAST_USED, days, now)
    )
    requests = select(func.count()).where(
        CustomerRequest.company_id == company_id,
        CustomerRequest.project_id.is_(None),
        CustomerRequest.erased_at.is_(None),
        _older(CustomerRequest.created_at, days, now),
    )
    return db.execute(projects).scalar_one(), db.execute(requests).scalar_one()


def overdue(db: Session, late: timedelta = timedelta(days=2)) -> dict[str, int]:
    """For the health check: what should have gone and is still here."""

    def count(question) -> int:
        return db.execute(select(func.count()).select_from(question.subquery())).scalar_one()

    found = {
        "projects kept too long": count(old_projects(late)),
        "requests kept too long": count(old_requests(late)),
        "closed companies": count(select(Company.id).where(Company.closing_at < func.now() - late)),
        "files to delete": count(
            select(FileDeletion.storage_key).where(FileDeletion.run_after < func.now() - late)
        ),
        "old exports": count(select(Export.id).where(Export.expires_at < func.now() - late)),
    }
    return {words: n for words, n in found.items() if n}


# --- the worker -----------------------------------------------------------------------------------------


class DataKeeper:
    """A side job of the worker. One piece of work at a time."""

    def __init__(self, sessions: sessionmaker, storage: LocalStorage) -> None:
        self.sessions, self.storage = sessions, storage
        self._next_look = 0.0
        self._failed: set[uuid.UUID] = set()

    def work_one(self) -> bool:
        if self._files() or self._export():
            return True
        if time.monotonic() < self._next_look:
            return False
        if self._old_export() or self._company() or self._project() or self._request():
            return True
        self._next_look = time.monotonic() + LOOK_EVERY_S
        self._failed.clear()
        return False

    def _files(self) -> bool:
        with self.sessions() as db:
            row = db.execute(
                select(FileDeletion)
                .where(FileDeletion.run_after <= func.now())
                .order_by(FileDeletion.run_after)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if row is None:
                return False
            try:
                self.storage.delete(row.storage_key)
            except OSError:
                log.exception("erased files could not be deleted")
                row.run_after = func.now() + timedelta(hours=1)
            else:
                db.delete(row)
            db.commit()
        return True

    # --- exports ----------------------------------------------------------------------------

    def _export(self) -> bool:
        with self.sessions() as db:
            row = db.execute(
                select(Export)
                .where(Export.status.in_(("queued", "running")), Export.run_after <= func.now())
                .order_by(Export.run_after)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if row is None:
                return False
            if row.attempts >= ATTEMPTS:
                row.status = "failed"
                db.commit()
                return True
            row.status, row.run_after = "running", func.now() + LEASE
            row.attempts += 1
            export_id, company_id, attempt = row.id, row.company_id, row.attempts
            db.commit()
        try:
            self._make(export_id, company_id, attempt)
        except Exception:
            log.exception("export %s failed (attempt %s)", export_id, attempt)
            with self.sessions() as db:
                pause = timedelta(minutes=5 * attempt)
                db.execute(
                    update(Export)
                    .where(Export.id == export_id, Export.attempts == attempt)
                    .values(
                        status="failed" if attempt >= ATTEMPTS else "queued",
                        run_after=func.now() + pause,
                    )
                )
                db.commit()
        return True

    def _make(self, export_id: uuid.UUID, company_id: uuid.UUID, attempt: int) -> None:
        def still() -> None:
            with self.sessions() as own:
                own.execute(
                    update(Export)
                    .where(Export.id == export_id, Export.attempts == attempt)
                    .values(run_after=func.now() + LEASE)
                )
                own.commit()

        key = export_key(company_id, export_id)
        with tempfile.TemporaryDirectory(prefix="export-") as folder:
            path = Path(folder) / "all.zip"
            with self.sessions() as db:
                # One moment for all tables, however long it takes.
                db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
                write_export(db, self.storage, company_id, path, still)
            size = path.stat().st_size
            self.storage.put_file(key, path)
        with self.sessions() as db:
            row = db.execute(
                select(Export).where(Export.id == export_id).with_for_update()
            ).scalar_one_or_none()
            if row is None:  # something was erased meanwhile, and this still holds it
                self.storage.delete(key)
                return
            if row.attempts != attempt:
                return  # another worker makes it again, under the same name
            row.status, row.size_bytes = "ready", size
            row.expires_at = func.now() + timedelta(days=EXPORT_DAYS)
            person = db.get(User, row.requested_by) if row.requested_by else None
            if person is not None:
                link = f"{get_settings().APP_URL.rstrip('/')}/settings/data?export={row.id}"
                letters.export_ready(db, person.email, db.get(Company, company_id), link)
            db.commit()

    def _old_export(self) -> bool:
        with self.sessions() as db:
            row = db.execute(
                select(Export)
                .where(Export.expires_at <= func.now())
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if row is None:
                return False
            db.execute(
                delete(FileDeletion).where(
                    FileDeletion.storage_key == export_key(row.company_id, row.id)
                )
            )
            db.add(FileDeletion(storage_key=export_key(row.company_id, row.id)))
            db.delete(row)
            db.commit()
        return True

    # --- erasing ------------------------------------------------------------------------------

    def _company(self) -> bool:
        with self.sessions() as db:
            row = db.execute(
                select(Company)
                .where(Company.closing_at <= func.now(), Company.id.not_in(self._failed))
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if row is None:
                return False
            return self._try(row.id, lambda: erase_company(db, row), db)

    def _project(self) -> bool:
        with self.sessions() as db:
            found = db.execute(
                old_projects().where(Project.id.not_in(self._failed)).limit(1)
            ).scalar_one_or_none()
            if found is None:
                return False
            return self._try(found, lambda: erase_project(db, found, "automatic"), db)

    def _request(self) -> bool:
        with self.sessions() as db:
            row = db.execute(
                select(CustomerRequest)
                .where(CustomerRequest.id.in_(old_requests()))
                .where(CustomerRequest.id.not_in(self._failed))
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if row is None:
                return False

            def erase() -> list[str]:
                return erase_request(db, db.get(Company, row.company_id), row)

            return self._try(row.id, erase, db)

    def _try(self, what: uuid.UUID, work, db: Session) -> bool:
        """One that fails does not hold up the others; the health check sees it."""
        try:
            folders = work() or []
            db.commit()
            delete_files(db, self.storage, folders)
        except Exception:
            log.exception("%s could not be erased", what)
            db.rollback()
            self._failed.add(what)
        return True


def closing_date(moment: datetime) -> str:
    return f"{moment:%d %B %Y}"
