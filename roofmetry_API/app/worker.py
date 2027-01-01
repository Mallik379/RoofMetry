"""The preparation worker for address projects (API-11).

    python -m app.worker            # runs until stopped
    python -m app.worker --once     # prepares at most one project, then ends

It claims one waiting `locations` row at a time and goes through the steps
`photos`, `heights` and `drawing`.
A project left `running` for 10 minutes is claimed again (app/preparation.py).

Stopping it at any moment is safe: a step's results are stored in one transaction
together with the move to the next step, so a step that was cut off is simply done
again, and its half-written files are removed first. No address appears in a log line.
"""

import argparse
import importlib
import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date

import cv2
import numpy as np
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.automatic import confirm_alone, switched_on
from app.db import get_engine
from app.engine import Outline as OutlineShape
from app.grid import Grid, grid_for
from app.health_checks import HealthChecks, all_checks
from app.heights.simplify import simplify
from app.keeping import DataKeeper
from app.logs import set_up_logs
from app.mail import Mailer, sender_from
from app.measuring import automatic_drawing, measure_on, selected_image, working_key
from app.metrics import serve
from app.models import Company, Image, Location, Outline, Project
from app.outside import Outside
from app.overture_index import index_path
from app.photos import ROUGH, WAITS_S, collect, collect_rough, png_quality
from app.preparation import claim_next_location
from app.projects import save_outline
from app.rating import realign
from app.roof_heights import find_roof
from app.settings import get_settings
from app.sources import ROUGH_PHOTOS, PhotoSource, photo_sources
from app.sources.census import CensusGeocoder
from app.sources.lidar import HeightSource, height_sources, official_elevation
from app.sources.overture import Overture
from app.storage import LocalStorage
from app.webhooks import WebhookSender, tell, tell_needs_review
from app.websites import WebsiteChecks

log = logging.getLogger("app.worker")

STEPS = ("photos", "heights", "drawing")
IDLE_SLEEP_S = 2.0
ROUGH_NOTE = (
    "The aerial photo server for this area is not answering right now. Only a rough national "
    "photo is here."
)
NO_BETTER_NOTE = (
    "There is no detailed aerial photo of this place. Only a rough national photo is here."
)


class StepFailed(Exception):
    """A step could not finish; the message is shown to the person."""


class NotMine(Exception):
    """Another worker took this project over (this one was too slow). Stop quietly."""


class Worker:
    def __init__(
        self,
        sessions: sessionmaker,
        storage: LocalStorage,
        sources: list[PhotoSource],
        waits: tuple[float, ...] = WAITS_S,
        today: Callable[[], date] = date.today,
        height_sources: list[HeightSource] | None = None,
        elevation: Callable[[float, float], float | None] = official_elevation,
        rough: PhotoSource | None = None,
    ) -> None:
        self.sessions = sessions
        self.storage = storage
        self.sources = sources
        self.waits = waits
        self.today = today  # a photo's age counts in its rating
        self.height_sources = height_sources  # None: the heights step is left out
        self.elevation = elevation
        self.rough = rough  # the last choice: only asked when no other source has a photo

    # --- the loop -----------------------------------------------------------------------

    def run(self, once: bool = False, should_stop: Callable[[], bool] = lambda: False) -> None:
        while not should_stop():
            worked = self.work_one()
            if once:
                return
            if not worked:
                time.sleep(IDLE_SLEEP_S)

    def work_one(self) -> bool:
        """Claim and prepare one project. False when nothing is waiting."""
        with self.sessions() as s:
            project_id = claim_next_location(s)
            if project_id is None:
                s.rollback()
                return False
            attempt = s.get(Location, project_id).prep_attempts
            s.commit()
        log.info("preparing project %s (attempt %s)", project_id, attempt)
        try:
            self.prepare(project_id, attempt)
        except NotMine:
            log.info("project %s was taken over by another worker", project_id)
        except StepFailed as error:
            self._finish(project_id, attempt, "failed", str(error))
        except Exception:
            log.exception("preparing project %s failed", project_id)
            self._finish(
                project_id,
                attempt,
                "failed",
                "Something went wrong while preparing this project. Try again.",
            )
        return True

    # --- one project --------------------------------------------------------------------

    def prepare(self, project_id: uuid.UUID, attempt: int) -> None:
        with self.sessions() as s:
            location = s.get(Location, project_id)
            done_before, note = location.prep_step, location.prep_error
        start = STEPS.index(done_before) if done_before in STEPS else 0
        for i in range(start, len(STEPS)):
            step = STEPS[i]
            with self.sessions() as s:
                self._mine(s, project_id, attempt).prep_step = step
                s.execute(
                    update(Location)
                    .where(Location.project_id == project_id)
                    .values(prep_changed_at=func.now())
                )
                s.commit()
            if step == "photos":
                note = self._photos(project_id, attempt, next_step=STEPS[i + 1])
            elif step == "heights" and self.height_sources is not None:
                note = self._heights(project_id, attempt, next_step=STEPS[i + 1])
            elif step == "drawing":
                self._drawing(project_id, attempt)
        self._finish(project_id, attempt, "ready", note)
        with self.sessions() as s:
            project = s.get(Project, project_id)
            if project is None or not switched_on(s.get(Company, project.company_id)):
                return
        try:
            done = confirm_alone(self.sessions, self.storage, project_id, self.today)
        except Exception:  # the project is ready; it only waits for a person
            log.exception("project %s could not be confirmed automatically", project_id)
            done = False
        if not done:
            with self.sessions() as s:
                project = s.get(Project, project_id)
                if project is not None:
                    self._ask_for_a_person(s, project)
                    s.commit()

    @staticmethod
    def _ask_for_a_person(s: Session, project: Project) -> None:
        if project.status != "confirmed":
            tell_needs_review(s, project)

    def _photos(self, project_id: uuid.UUID, attempt: int, next_step: str) -> str | None:
        with self.sessions() as s:
            location = s.get(Location, project_id)
            lon, lat, building = location.lon, location.lat, location.building
            had_note = location.prep_error
        grid = grid_for(lon, lat, building)

        # A step that was cut off may have left files; start clean.
        folder = f"{project_id}/photos"
        self.storage.delete(folder)

        collected = collect(
            lon,
            lat,
            grid,
            self.sources,
            self.waits,
            on_progress=lambda: self._heartbeat(project_id, attempt),
            building=building,
            today=self.today(),
        )
        note = collected.note()
        if not collected.photos and self.rough is not None:
            no_better = not collected.down
            last = collect_rough(
                lon,
                lat,
                grid,
                self.rough,
                self.waits,
                on_progress=lambda: self._heartbeat(project_id, attempt),
                building=building,
                today=self.today(),
                no_better=no_better,
            )
            collected.photos = last.photos
            collected.down += last.down
            note = NO_BETTER_NOTE if no_better else ROUGH_NOTE
            if not collected.photos:
                note = None
        if not collected.photos and collected.down:
            # Never report a source that is down as "no photo here".
            raise StepFailed("The photo sources could not be reached right now. Try again later.")

        for photo in collected.photos:
            self.storage.put(f"{folder}/{photo.image_id}/working-1.png", photo.png)

        best = collected.best()  # None: there is no photo at all
        with self.sessions() as s:
            self._mine(s, project_id, attempt)
            for n, photo in enumerate(collected.photos):
                dated = ROUGH not in photo.rating.reasons
                s.add(
                    Image(
                        id=photo.image_id,
                        project_id=project_id,
                        source_kind="photo",
                        file_name=f"{photo.found.label or photo.source.name}.png",
                        storage_key=f"{folder}/{photo.image_id}",
                        sha256=photo.sha256,
                        width_px=grid.width_px,
                        height_px=grid.height_px,
                        quality=png_quality(photo.png),
                        origin="address",
                        selected=n == best,
                        rating=photo.rating.as_json(),
                        m_per_px=grid.m_per_px,
                        source_m_per_px=photo.source_m_per_px,
                        provider=photo.source.name,
                        attribution=photo.source.attribution,
                        captured_from=photo.found.captured_from if dated else None,
                        captured_to=photo.found.captured_to if dated else None,
                    )
                )
            note = note or had_note
            location = s.get(Location, project_id)
            location.prep_step, location.prep_error = next_step, note
            s.commit()
        return note

    def _heights(self, project_id: uuid.UUID, attempt: int, next_step: str) -> str | None:
        with self.sessions() as s:
            location = s.get(Location, project_id)
            lon, lat, building = location.lon, location.lat, location.building
            had_note = location.prep_error
        grid = grid_for(lon, lat, building)
        found = find_roof(
            lon,
            lat,
            grid,
            building,
            self.height_sources,
            self.waits,
            on_progress=lambda: self._heartbeat(project_id, attempt),
            today=self.today(),
            elevation=self.elevation,
        )
        if not found.roof and found.down:
            # Never report a source that is down as "no heights here". The photos stay.
            raise StepFailed(
                "The photos are ready, but the roof heights could not be read right now. "
                "Try again later, or enter the pitches yourself."
            )
        note = " ".join(n for n in (had_note, found.note()) if n) or None
        with self.sessions() as s:
            location = self._mine(s, project_id, attempt)
            location.heights = found.as_json()
            if found.roof and location.heights["faces"]:
                right = found.roof.outline is None
                self._realign(s, project_id, location.heights["faces"], grid, right)
            location.prep_step, location.prep_error = next_step, note
            s.commit()
        return note

    def _realign(
        self, s: Session, project_id: uuid.UUID, faces: list[dict], grid: Grid, right: bool
    ) -> None:
        """Lay the photos on the roof faces: they have more lines than the map outline, which
        may also have been wrong (`right` is False then)."""
        rings = [
            np.column_stack(grid.metres_to_pixel(*np.array(face["corners"], dtype=float).T))
            for face in simplify(faces)
        ]
        for image in s.execute(select(Image).where(Image.project_id == project_id)).scalars():
            data = np.frombuffer(self.storage.get(working_key(image)), np.uint8)
            gray = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
            source = image.source_m_per_px or image.m_per_px
            image.rating = realign(image.rating or {}, gray, rings, image.m_per_px, source, right)

    def _drawing(self, project_id: uuid.UUID, attempt: int) -> None:
        """Store the automatic drawing, unless a person was faster.

        Looking and storing happen under the project's lock, which every save takes too:
        a person's save comes either before (then nothing is drawn) or after (then it
        answers that the drawing has changed). It can never be overwritten."""
        with self.sessions() as s:
            # The project first, like every request: two locks in one order never block
            # each other for good.
            project = s.execute(
                select(Project).where(Project.id == project_id).with_for_update()
            ).scalar_one_or_none()
            if project is None:
                raise NotMine
            location = self._mine(s, project_id, attempt)
            image = selected_image(s, project_id)
            if image is None:
                return  # drawn when a person chooses a photo
            data = automatic_drawing(location, image)
            if data is None:
                return
            location.draft = data
            saved = s.get(Outline, project_id, with_for_update=True, populate_existing=True)
            if saved.revision == 0 and not saved.data:
                result = measure_on(
                    OutlineShape.model_validate(data), image, location, self.storage
                )
                s.flush()
                save_outline(s, project_id, 0, data, result.model_dump(mode="json"))
                project.updated_at = func.now()
            s.commit()

    # --- helpers ------------------------------------------------------------------------

    def _mine(self, s: Session, project_id: uuid.UUID, attempt: int) -> Location:
        """The location row, locked, if this worker still holds the project."""
        location = s.execute(
            select(Location).where(Location.project_id == project_id).with_for_update()
        ).scalar_one_or_none()
        if (
            location is None
            or location.prep_status != "running"
            or location.prep_attempts != attempt
        ):
            s.rollback()
            raise NotMine
        return location

    def _heartbeat(self, project_id: uuid.UUID, attempt: int) -> None:
        with self.sessions() as s:
            self._mine(s, project_id, attempt).prep_changed_at = func.now()
            s.commit()

    def _finish(self, project_id: uuid.UUID, attempt: int, status: str, note: str | None) -> None:
        with self.sessions() as s:
            try:
                location = self._mine(s, project_id, attempt)
            except NotMine:
                return
            location.prep_status = status
            location.prep_error = note
            if status == "ready":
                location.prep_step = ""
            location.prep_changed_at = func.now()
            project = s.get(Project, project_id)
            if status == "failed":
                tell(
                    s, project.company_id, "project.failed",
                    project_id=str(project_id), reason=note,
                )  # fmt: skip
            elif not switched_on(s.get(Company, project.company_id)):
                self._ask_for_a_person(s, project)
            s.commit()
        log.info("project %s is %s", project_id, status)


def side_jobs(jobs: list[Callable[[], bool]], stop: threading.Event) -> None:
    """Small jobs, such as emails. They have their own thread: collecting the heights of one
    roof takes minutes, and a link to sign in cannot wait that long."""
    while not stop.is_set():
        worked = False
        for job in jobs:
            try:
                worked = job() or worked
            except Exception:
                # Such as a database that is down for a moment. The job is still there.
                log.exception("a side job failed")
        if not worked:
            stop.wait(IDLE_SLEEP_S)


def load_sources(path: str) -> list:
    """A list of sources given as "module:name" (used by tests)."""
    module, _, name = path.partition(":")
    return getattr(importlib.import_module(module), name)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m app.worker", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--once", action="store_true", help="prepare at most one project")
    parser.add_argument("--sources", help='other photo sources, as "module:name"; no heights')
    args = parser.parse_args(argv)
    settings = get_settings()
    set_up_logs(settings.ENVIRONMENT == "production")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    worker = Worker(
        sessionmaker(get_engine(), expire_on_commit=False),
        LocalStorage(settings.STORAGE_DIR),
        load_sources(args.sources) if args.sources else photo_sources(),
        height_sources=None if args.sources else height_sources(settings.STORAGE_DIR),
        rough=None if args.sources else ROUGH_PHOTOS,
    )
    log.info("worker started with %d photo sources", len(worker.sources))
    send = sender_from(settings)
    jobs = [Mailer(worker.sessions, send, settings).work_one] if send else []
    jobs.append(WebsiteChecks(worker.sessions, Outside()).work_one)
    webhooks = WebhookSender(worker.sessions, Outside()).work_one
    if args.once:
        for job in jobs:
            while job():
                pass
        worker.run(once=True)
        while webhooks():
            pass
        return
    stop = threading.Event()
    checks = HealthChecks(
        worker.sessions,
        all_checks(
            settings,
            worker.storage,
            [*worker.sources, ROUGH_PHOTOS],
            worker.height_sources or [],
            CensusGeocoder(),
            Overture(index_path(settings.STORAGE_DIR)),
        ),
    )
    if settings.METRICS_ADDRESS:
        serve(settings.METRICS_ADDRESS, worker.sessions, worker.storage)
    # Software of others can be slow to answer: it must not hold up the emails.
    keeper = DataKeeper(worker.sessions, worker.storage)
    for work in (jobs, [webhooks], [keeper.work_one], [] if args.sources else [checks.work_one]):
        threading.Thread(target=side_jobs, args=(work, stop), daemon=True).start()
    try:
        worker.run()
    except KeyboardInterrupt:
        log.info("worker stopped")
    finally:
        stop.set()


if __name__ == "__main__":
    main()
