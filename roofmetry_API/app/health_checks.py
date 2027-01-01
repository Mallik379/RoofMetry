"""Checks that run by themselves (API-35), on the timetable in `schedules`.

A check looks and reports. It never changes a project, a measurement or a price. When it finds
a problem it opens one alert, which stays the only one until a person closes it. Its
results hold numbers and ids, never a name, an address or an email."""

import logging
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import case, delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app import cleaning
from app.alerts import raise_alert
from app.grid import grid_for
from app.keeping import overdue
from app.models import (
    Alert,
    CheckRun,
    Company,
    CreditEntry,
    Email,
    Location,
    Payment,
    Schedule,
    WebhookDelivery,
    Website,
)
from app.settings import Settings
from app.sources.base import PhotoSource, SourceDown
from app.sources.census import CensusGeocoder
from app.sources.lidar import HeightSource
from app.sources.overture import Overture
from app.storage import LocalStorage

log = logging.getLogger(__name__)

# Town halls and other public buildings, one in the area of each photo source.
LEXINGTON = (-84.4956, 38.0448)
PLACES = {
    "kyfromabove-ortho": LEXINGTON,
    "njogis-ortho": (-74.7701, 40.2202),
    "missouri-msdis-ortho": (-93.2923, 37.2090),
    "vermont-vcgi-ortho": (-73.2121, 44.4759),
    "palm-beach-county-ortho": (-80.0534, 26.7153),
    "florida-fdot-ortho": (-81.3792, 28.5384),
    "alachua-county-ortho": (-82.3247, 29.6516),
    "usgs-naip-plus": LEXINGTON,
}
PUBLIC_ADDRESS = "1600 Pennsylvania Ave NW, Washington, DC 20500"
WHITE_HOUSE = (-77.0365, 38.8977)

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
# After a person closed an alert, the same problem is quiet for this long.
QUIET = timedelta(days=7)
PAUSE_S = 5.0  # before a source is asked a second time

TOO_LATE = timedelta(minutes=30)
LEAST_FREE_BYTES = 5 * 1024**3
LEAST_FREE_PART = 0.10
MOST_CONNECTIONS = 0.85
MOST_DATABASE = 0.85
BACKUP_AGE = timedelta(hours=26)


@dataclass(frozen=True)
class Result:
    ok: bool
    says: str
    todo: str = ""
    facts: dict[str, Any] = field(default_factory=dict)
    # What exactly is wrong. Another key is another problem, also after a closed alert.
    key: str = ""


def fine(says: str, **facts: Any) -> Result:
    return Result(True, says, facts=facts)


def problem(says: str, todo: str, key: str = "", **facts: Any) -> Result:
    return Result(False, says, todo, facts, key)


@dataclass(frozen=True)
class Check:
    name: str
    every: timedelta
    look: Callable[[Session], Result]


# --- data sources --------------------------------------------------------------------------


def _twice(ask: Callable[[], Result], area: str, pause_s: float) -> Result:
    """A source that hiccups once is not a problem."""
    for attempt in (1, 2):
        try:
            return ask()
        except SourceDown:
            if attempt == 1:
                time.sleep(pause_s)
    return problem(
        f"It does not answer. New projects there wait or go without it ({area}).",
        "Look at the website of the source. Often it comes back by itself. If its address "
        "changed, the entry in app/sources needs the new one.",
        key="down",
    )


def _photos(source: PhotoSource) -> Result:
    lon, lat = PLACES[source.name]
    grid = grid_for(lon, lat, None)
    listed = sorted(source.list_photos(lon, lat, grid), key=lambda f: f.captured_to, reverse=True)
    for found in listed[:3]:
        if source.fetch(found, grid) is not None:
            return fine("It answers.", photos=len(listed), newest=found.captured_to.isoformat())
    return problem(
        "It answers, but has no photo any more of a place where it had one.",
        "Look whether the source moved its photos, and correct the entry in app/sources.",
        key="empty",
        photos=len(listed),
    )


def _heights(source: HeightSource) -> Result:
    surveys = source.list_surveys(*LEXINGTON)
    if surveys:
        return fine("It answers.", surveys=len(surveys))
    return problem(
        "It answers, but knows no survey any more of a place where it had one.",
        "Look whether the source moved its data, and correct app/sources/lidar.py.",
        key="empty",
    )


def _census(geocoder: CensusGeocoder) -> Result:
    if geocoder.search(PUBLIC_ADDRESS):
        return fine("It finds addresses.")
    return problem(
        "It answers, but does not find a well-known address.",
        "Try it at geocoding.geo.census.gov. Its answers may have changed.",
        key="empty",
    )


def _overture(overture: Overture) -> Result:
    buildings = overture.buildings(grid_for(*WHITE_HOUSE, None), *WHITE_HOUSE, 60.0)
    if buildings:
        return fine("It finds buildings.", release=overture.release)
    return problem(
        "It answers, but does not find a well-known building.",
        "Run: python -m app.overture_index",
        key="empty",
    )


# --- our own work -------------------------------------------------------------------------------


def _jobs(db: Session) -> Result:
    waiting, late, oldest = db.execute(
        select(
            func.count(),
            func.count().filter(Location.prep_changed_at < func.now() - TOO_LATE),
            func.min(Location.prep_changed_at),
        ).where(Location.prep_status.in_(("queued", "running")))
    ).one()
    if not late:
        return fine("No project waits too long.", waiting=waiting)
    return problem(
        f"{late} projects wait for more than 30 minutes to be prepared.",
        "Look at the log of the worker. Restart it, or start a second one.",
        waiting=waiting,
        late=late,
        oldest=oldest.isoformat(),
    )


def _queue(db: Session, model: type, what: str, todo: str) -> Result:
    waiting, late = db.execute(
        select(func.count(), func.count().filter(model.run_after < func.now() - TOO_LATE)).where(
            model.status == "queued"
        )
    ).one()
    if not late:
        return fine(f"No {what} waits too long.", waiting=waiting)
    return problem(
        f"{late} {what}s should have gone out more than 30 minutes ago.",
        todo,
        waiting=waiting,
        late=late,
    )


def _emails(db: Session) -> Result:
    found = _queue(
        db, Email, "email", "Look at the log of the worker, and at the SMTP_… settings in .env."
    )
    if not found.ok:
        return found
    sent, failed = db.execute(
        select(
            func.count().filter(Email.status == "sent"),
            func.count().filter(Email.status == "failed"),
        ).where(Email.created_at > func.now() - 2 * DAY)
    ).one()
    if failed >= 3 and failed > sent:  # a few wrong addresses are normal
        return problem(
            f"{failed} emails could not be sent in two days, and only {sent} were.",
            "The mail service may refuse us. Try scripts/send_test_mail.py.",
            sent=sent,
            failed=failed,
        )
    return fine(found.says, sent=sent, failed=failed, **found.facts)


def _webhooks(db: Session) -> Result:
    return _queue(db, WebhookDelivery, "webhook message", "Look at the log of the worker.")


def _websites(db: Session) -> Result:
    """Each domain is looked at once a day, and the company hears about a problem."""
    proved = (Website.kind == "site") & Website.verified_at.is_not(None) & ~Website.disabled
    active, late, wrong = db.execute(
        select(
            func.count(),
            func.count().filter(Website.checked_at < func.now() - 2 * DAY),
            func.count().filter(Website.problem != ""),
        ).where(proved)
    ).one()
    if not late:
        return fine("Every website was looked at.", active=active, with_problem=wrong)
    return problem(
        f"{late} websites were not looked at for two days.",
        "Look at the log of the worker.",
        active=active,
        late=late,
    )


def _old_data(db: Session) -> Result:
    left = cleaning.left_over(db) | overdue(db)
    if not left:
        return fine("Nothing old is left.")
    return problem(
        "Old data was not removed: " + ", ".join(f"{n} {what}" for what, n in left.items()) + ".",
        "Look at the log of the worker.",
        **left,
    )


def _ledger(db: Session) -> Result:
    """Each paid order has given exactly its credits, once, and a refund took them back."""
    bought = (
        select(CreditEntry.ref, func.sum(CreditEntry.delta).label("credits"))
        .where(CreditEntry.reason == "purchase")
        .group_by(CreditEntry.ref)
        .subquery()
    )
    ref = func.split_part(CreditEntry.ref, ":", 1)
    returned = (
        select(ref.label("ref"), func.sum(CreditEntry.delta).label("credits"))
        .where(CreditEntry.reason == "refund")
        .group_by(ref)
        .subquery()
    )
    platform = (Payment.kind == "platform") & Payment.company_id.is_not(None)
    given = case((Payment.status.in_(("paid", "refunded")), Payment.credits), else_=0)
    came = func.coalesce(bought.c.credits, 0)
    went = func.coalesce(returned.c.credits, 0)
    wrong = (
        db.execute(
            select(Payment.id)
            .outerjoin(bought, bought.c.ref == func.cast(Payment.id, CreditEntry.ref.type))
            .outerjoin(returned, returned.c.ref == func.cast(Payment.id, CreditEntry.ref.type))
            .where(
                platform,
                (came != given)
                | (came + went < 0)
                | ((Payment.status == "refunded") & (came + went != 0)),
            )
            .order_by(Payment.id)
        )
        .scalars()
        .all()
    )
    alone = (
        db.execute(
            select(CreditEntry.ref)
            .outerjoin(Payment, func.cast(Payment.id, CreditEntry.ref.type) == CreditEntry.ref)
            .where(CreditEntry.reason == "purchase", Payment.id.is_(None))
            .order_by(CreditEntry.ref)
        )
        .scalars()
        .all()
    )
    ids = [str(i) for i in wrong] + list(alone)
    if not ids:
        return fine("Every payment has its credits.")
    return problem(
        f"{len(ids)} payments do not agree with the credits.",
        "Compare them with the page of the payment provider. Correct credits with: "
        "python -m app.operator grant",
        key=",".join(ids),
        payments=ids[:20],
    )


# --- room and backups ------------------------------------------------------------------------------


def free_space(storage: LocalStorage) -> tuple[int, int]:
    """Free and all bytes of the disk with the files."""
    folder = storage.root
    while not folder.exists():
        folder = folder.parent
    disk = shutil.disk_usage(folder)
    return disk.free, disk.total


def _storage(storage: LocalStorage) -> Result:
    key = f"check/{uuid.uuid4()}"
    try:
        storage.put(key, b"check")
        works = storage.get(key) == b"check"
        storage.delete(key)
    except OSError:
        works = False
    if not works:
        return problem(
            "Files cannot be written and read.",
            "Look at the folder STORAGE_DIR and who may write there.",
            key="broken",
        )
    free, total = free_space(storage)
    facts = {"free_gb": round(free / 1024**3, 1), "total_gb": round(total / 1024**3, 1)}
    if free < LEAST_FREE_BYTES or free < LEAST_FREE_PART * total:
        return problem(
            f"Only {facts['free_gb']} GB are free for files.",
            "Make room, or move the files to a larger disk.",
            key="full",
            **facts,
        )
    return fine("There is room for files.", **facts)


def _database(db: Session, most_gb: float) -> Result:
    size, used, most = db.execute(
        text(
            "SELECT pg_database_size(current_database()),"
            " (SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'),"
            " current_setting('max_connections')::int"
        )
    ).one()
    gb = size / 1024**3
    facts = {"size_gb": round(gb, 2), "connections": used, "most_connections": most}
    if used > MOST_CONNECTIONS * most:
        return problem(
            f"{used} of {most} connections to the database are in use.",
            "Look which programs hold them, or raise max_connections.",
            key="connections",
            **facts,
        )
    if most_gb and gb > MOST_DATABASE * most_gb:
        return problem(
            f"The database has {gb:.1f} of {most_gb:g} GB.",
            "Make more room for the database, then raise DATABASE_MAX_GB.",
            key="full",
            **facts,
        )
    return fine("There is room in the database.", **facts)


def _backups(folder: Path | None, development: bool) -> Result:
    if folder is None:
        if development:
            return fine("Not set up. That is all right on your own computer.")
        return problem(
            "No backups are set up.", "Set BACKUP_DIR in .env to their folder.", key="not set up"
        )
    try:
        files = [f.stat() for f in folder.iterdir() if f.is_file()]
    except OSError:
        files = []
    newest = max((s.st_mtime for s in files if s.st_size), default=None)
    if newest is None:
        return problem(
            "There is no backup.", "Look at the backup job and at BACKUP_DIR.", key="none"
        )
    made = datetime.fromtimestamp(newest, UTC)
    if datetime.now(UTC) - made > BACKUP_AGE:
        return problem(
            f"The newest backup is from {made:%Y-%m-%d %H:%M} UTC.",
            "Look at the backup job.",
            key="old",
            newest=made.isoformat(),
        )
    return fine("The newest backup is fresh.", newest=made.isoformat())


# --- the list ----------------------------------------------------------------------------------------


def all_checks(
    settings: Settings,
    storage: LocalStorage,
    photos: list[PhotoSource],
    heights: list[HeightSource],
    geocoder: CensusGeocoder | None = None,
    overture: Overture | None = None,
    pause_s: float = PAUSE_S,
) -> list[Check]:
    def source(name: str, area: str, ask: Callable[[], Result]) -> Check:
        return Check(name, 6 * HOUR, lambda _: _twice(ask, area, pause_s))

    checks = [source(f"photos:{s.name}", s.area, lambda s=s: _photos(s)) for s in photos]
    checks += [source(f"heights:{s.name}", s.area, lambda s=s: _heights(s)) for s in heights]
    if geocoder is not None:
        checks.append(
            source(f"address:{geocoder.name}", "new addresses", lambda: _census(geocoder))
        )
    if overture is not None:
        checks.append(source("address:overture", "map outlines", lambda: _overture(overture)))
    return [
        *checks,
        Check("jobs", timedelta(minutes=10), _jobs),
        Check("emails", timedelta(minutes=10), _emails),
        Check("webhooks", timedelta(minutes=10), _webhooks),
        Check("storage", HOUR, lambda _: _storage(storage)),
        Check("database", HOUR, lambda db: _database(db, settings.DATABASE_MAX_GB)),
        Check(
            "backups",
            HOUR,
            lambda _: _backups(settings.BACKUP_DIR, settings.ENVIRONMENT == "development"),
        ),
        Check("ledger", HOUR, _ledger),
        Check("websites", 6 * HOUR, _websites),
        Check("old_data", DAY, _old_data),
    ]


class HealthChecks:
    """A side job of the worker: the next check whose time has come."""

    def __init__(self, sessions: sessionmaker, checks: list[Check]) -> None:
        self.sessions = sessions
        self.checks = {check.name: check for check in checks}
        self._planned = False

    def _plan(self, db: Session) -> None:
        every = {cleaning.NAME: DAY} | {c.name: c.every for c in self.checks.values()}
        for name, pause in every.items():
            db.execute(
                insert(Schedule)
                .values(name=name, every=pause)
                .on_conflict_do_update(index_elements=["name"], set_={"every": pause})
            )
        db.execute(delete(Schedule).where(Schedule.name.not_in(list(every))))
        db.commit()
        self._planned = True

    def work_one(self) -> bool:
        with self.sessions() as db:
            if not self._planned:
                self._plan(db)
            row = db.execute(
                select(Schedule)
                .where(Schedule.enabled, Schedule.next_run <= func.now())
                .order_by(Schedule.next_run, Schedule.name)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if row is None or (row.name != cleaning.NAME and row.name not in self.checks):
                return False
            name = row.name
            row.next_run = func.now() + row.every  # nobody else takes it meanwhile
            db.commit()
        if name == cleaning.NAME:
            self._clean()
        else:
            self._check(self.checks[name])
        return True

    def _clean(self) -> None:
        with self.sessions() as db:
            gone = cleaning.clean(db)
            db.commit()
        log.info("cleaning removed %d rows", sum(gone.values()))

    def _check(self, check: Check) -> None:
        started = time.monotonic()
        try:
            with self.sessions() as db:
                result = check.look(db)
            status = "ok" if result.ok else "problem"
        except Exception as error:
            log.exception("the check %s did not work", check.name)
            result = problem(
                "The check itself did not work.",
                "Look at the log of the worker.",
                key=type(error).__name__,
                error=type(error).__name__,
            )
            status = "failed"
        ms = round((time.monotonic() - started) * 1000)
        with self.sessions() as db:
            row = db.get(Schedule, check.name, with_for_update=True)
            if row is not None:
                row.failures = 0 if result.ok else row.failures + 1
                if not result.ok:  # look again soon, to see when it works again
                    row.next_run = func.now() + min(check.every, HOUR)
            if not result.ok and not _is_quiet(db, check.name, result.key):
                detail = {"problem": result.says, "todo": result.todo, "key": result.key}
                raise_alert(db, check.name, detail | {"facts": result.facts})
            output = {"says": result.says, "facts": result.facts}
            db.add(CheckRun(name=check.name, status=status, output=output, ms=ms))
            db.commit()
        if not result.ok:
            log.warning("check %s: %s", check.name, result.says)


def _is_quiet(db: Session, source: str, key: str) -> bool:
    """A person has closed the alert about exactly this, and it never worked since."""
    last = db.execute(
        select(Alert)
        .where(Alert.source == source, Alert.closed_at > func.now() - QUIET)
        .order_by(Alert.closed_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if last is None or last.detail.get("key") != key:
        return False
    worked = db.execute(
        select(CheckRun.id)
        .where(
            CheckRun.name == source,
            CheckRun.status == "ok",
            CheckRun.created_at > last.last_seen,
        )
        .limit(1)
    ).first()
    return worked is None


def checks_alive(db: Session) -> bool:
    """The worker itself can stand still, and then no check says so."""
    last = db.execute(select(func.max(CheckRun.created_at))).scalar_one()
    return last is not None and datetime.now(UTC) - last < timedelta(minutes=30)


def count_companies(db: Session) -> int:
    return db.execute(
        select(func.count()).select_from(Company).where(Company.closed_at.is_(None))
    ).scalar_one()
