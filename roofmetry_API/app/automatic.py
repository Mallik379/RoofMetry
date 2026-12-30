"""Confirming a roof without a person (API-27). Off, unless a company switches it on.

Every limit stands here. A roof that misses only one of them waits for a person, with the
reason. Nothing is refused for good, and nothing that is not known counts as good."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.audit import log_automatic
from app.confirming import store_measurement
from app.engine import Outline as OutlineShape
from app.errors import ApiError
from app.measuring import measure_on, selected_image
from app.models import Company, Image, Location, Outline, Project
from app.photos import ROUGH
from app.settings import get_settings
from app.site_checks import checked_edges
from app.storage import LocalStorage

log = logging.getLogger(__name__)

MOST_TREES = 0.05  # of the roof
OLDEST_HEIGHTS_YEARS = 6
MOST_YEARS_APART = 2  # photo and heights
YEAR = 365.25
# Told in other words by the limits here.
NO_WARNING = {"photo_newer_than_heights", "heights_newer_than_photo", "building_not_aligned"}


@dataclass(frozen=True)
class Reason:
    code: str
    message: str


def reasons_to_wait(
    outline: dict[str, Any],
    result: dict[str, Any],
    draft: dict[str, Any] | None,
    image: Image | None,
    location: Location | None,
    today: date,
) -> list[Reason]:
    """Why a person has to look at this roof. Empty: nothing speaks against it."""
    out: list[Reason] = []

    def add(code: str, message: str) -> None:
        out.append(Reason(code, message))

    heights = (location.heights if location else None) or {}
    if not heights.get("faces"):
        add("no_heights", "There are no roof heights for this building.")
    elif any(s.get("pitch_source") != "heights" for s in outline.get("sections", [])):
        add("pitch_not_from_heights", "Not every pitch comes from the roof heights.")
    if not draft or outline != draft:
        add("not_automatic", "Somebody changed the drawing, or there is no automatic one.")

    rating = (image.rating if image else None) or {}
    quality = result.get("photo_quality") or {}
    bad = ROUGH in rating.get("reasons", []) or quality.get("level", "poor") == "poor"
    if image is None or not rating.get("usable") or bad:
        add("photo_not_usable", "The photo is not good enough.")
    elif "not_aligned" in rating.get("reasons", []) or rating.get("match") is None:
        add("not_aligned", "The building could not be lined up with the photo.")

    edges, issues = result.get("edges", []), result.get("issues", [])
    if not edges or any(e.get("unclear") for e in edges):
        add("unclear_border", "Some borders cannot be seen clearly.")
    told = {"draft_unchecked", "unclear_edge"}
    for issue in issues:
        if issue["level"] == "blocker" and issue["code"] not in told:
            add("blocker", issue["message"])
        elif issue["level"] == "warning" and issue["code"] not in NO_WARNING | told:
            add("warning", issue["message"])

    trees = rating.get("trees")
    if trees is None:
        add("trees_unknown", "It is not known how much of the roof is under trees.")
    elif trees > MOST_TREES:
        add("trees", f"{trees:.0%} of the roof is under trees.")

    flown = _days(heights.get("captured_from"), heights.get("captured_to"))
    taken = _days(image.captured_from, image.captured_to) if image else None
    if heights.get("faces"):
        if flown is None or (today - flown[0]).days > OLDEST_HEIGHTS_YEARS * YEAR:
            add("old_heights", f"The roof heights are more than {OLDEST_HEIGHTS_YEARS} years old.")
        # From the first day of one to the last day of the other: surely not more apart.
        if flown is None or taken is None:
            add("too_far_apart", "The dates of the photo and the heights are not known.")
        elif max((taken[1] - flown[0]).days, (flown[1] - taken[0]).days) > MOST_YEARS_APART * YEAR:
            years = MOST_YEARS_APART
            add("too_far_apart", f"Photo and heights are more than {years} years apart.")
    return out


def _days(first, last) -> tuple[date, date] | None:
    if not first or not last:
        return None
    return tuple(d if isinstance(d, date) else date.fromisoformat(d) for d in (first, last))


def switched_on(company: Company) -> bool:
    """The company wants it, and this server allows it at all."""
    return company.auto_confirm and get_settings().AUTO_RESULTS_ALLOWED


def why_waiting(
    db: Session, project: Project, location: Location | None, outline: Outline | None
) -> list[Reason]:
    """For the page of a project: only while an automatic result could have been given."""
    if location is None or location.prep_status != "ready" or project.status != "draft":
        return []
    if (outline and outline.data != location.draft) or not switched_on(
        db.get(Company, project.company_id)
    ):
        return []
    data, result = (outline.data, outline.result) if outline else ({}, {})
    image = selected_image(db, project.id)
    return reasons_to_wait(data, result, location.draft, image, location, date.today())


def confirm_alone(
    sessions: sessionmaker,
    storage: LocalStorage,
    project_id: uuid.UUID,
    today: Callable[[], date] = date.today,
) -> bool:
    """The worker's last look at a prepared project. True when it was confirmed."""
    with sessions() as db:
        project = db.execute(
            select(Project).where(Project.id == project_id).with_for_update()
        ).scalar_one_or_none()
        if project is None or project.status != "draft":
            return False
        if not switched_on(db.get(Company, project.company_id)):
            return False
        location = db.get(Location, project_id)
        saved = db.get(Outline, project_id, with_for_update=True, populate_existing=True)
        # Revision 1 is the drawing of the worker itself. Later ones had a person near.
        if location is None or location.prep_status != "ready" or saved.revision != 1:
            return False
        image = selected_image(db, project_id)
        outline = OutlineShape.model_validate(saved.data)
        result = measure_on(outline, image, location, storage, checked_edges(db, project_id))
        reasons = reasons_to_wait(
            saved.data, result.model_dump(mode="json"), location.draft, image, location, today()
        )
        if reasons:
            log.info("project %s waits: %s", project_id, ", ".join(r.code for r in reasons))
            return False
        try:
            row = store_measurement(db, project, saved, outline, result, image, location, None)
        except ApiError as error:  # such as too few credits: a person will be told so
            log.info("project %s waits: %s", project_id, error.code)
            db.rollback()
            return False
        log_automatic(
            db,
            project.company_id,
            "automatic",
            "measurement_confirmed",
            project.name,
            project_id=project.id,
            version=row.version,
        )
        db.commit()
    log.info("project %s was confirmed without a person", project_id)
    return True
