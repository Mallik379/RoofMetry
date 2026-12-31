"""Several buildings in one job (API-23). Each building is an ordinary project."""

import logging
import re
import uuid
from dataclasses import replace
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import DataError, IntegrityError

from app.audit import log as log_action
from app.deps import CurrentUser, Db, current_company_id, get_storage
from app.errors import ApiError
from app.making_reports import confirmed_roof, facts_of, new_report, save_report
from app.models import BuildingGroup, Location, Measurement, Outline, Project, Report
from app.projects import create_project, get_project
from app.reports.group import Building, group_pdf, line_of
from app.routes.address import (
    Finder,
    Picked,
    Place,
    find_spots,
    location_for,
    not_stored,
    readable,
)
from app.storage import LocalStorage
from app.webhooks import tell_if_finished

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/groups", tags=["several buildings"])

Storage = Annotated[LocalStorage, Depends(get_storage)]
CompanyId = Annotated[uuid.UUID, Depends(current_company_id)]
MOST = 100
Label = Annotated[str, AfterValidator(readable), Field(min_length=1, max_length=80)]


class BuildingIn(BaseModel):
    """Picked on the photo (`building_id`, or `x` and `y`), or a project made from an upload
    before (`project_id`)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    label: Label
    project_id: uuid.UUID | None = None
    building_id: str | None = Field(default=None, max_length=200)
    x: float | None = None
    y: float | None = None
    place: Place | None = None  # when it was picked near another address than the group's

    @model_validator(mode="after")
    def _one_way(self) -> "BuildingIn":
        click = self.x is not None and self.y is not None
        if sum((self.project_id is not None, self.building_id is not None, click)) != 1:
            raise ValueError("send one of project_id, building_id, or x and y")
        return self


class GroupIn(BaseModel):
    name: Annotated[str, AfterValidator(readable)] = Field(min_length=1, max_length=200)
    address: str = Field(default="", max_length=500)
    customer: str = Field(default="", max_length=200)
    display_units: Literal["ft", "m"] = "ft"
    place: Place | None = None  # needed when a building is picked on the photo
    buildings: list[BuildingIn] = Field(min_length=2, max_length=MOST)


class MoreBuildings(BaseModel):
    display_units: Literal["ft", "m"] = "ft"
    place: Place | None = None
    buildings: list[BuildingIn] = Field(min_length=1, max_length=MOST)


class BuildingState(BaseModel):
    project_id: uuid.UUID
    label: str
    # preparing, failed (photos or heights did not come), open (needs work), changed
    # (after it was confirmed), confirmed
    state: Literal["preparing", "failed", "open", "changed", "confirmed"]
    note: str | None
    area_m2: float | None  # of the confirmed roof
    draft_area_m2: float | None = None  # of a drawing that is not confirmed
    left_to_do: int = 0  # what must be settled before it can be confirmed
    # The sections as polygons in pixels, for a small picture. Empty before it is drawn.
    shape: list[list[tuple[float, float]]] = []


class GroupReport(BaseModel):
    id: uuid.UUID
    version: int
    size_bytes: int
    created_at: datetime


class GroupSummary(BaseModel):
    id: uuid.UUID
    name: str
    address: str
    customer: str
    created_at: datetime
    buildings: int
    confirmed: int


class GroupOut(GroupSummary):
    area_m2: float  # of all confirmed buildings
    area_with_waste_m2: float
    waste_pct: float | None  # None when the confirmed buildings differ
    display_units: str
    items: list[BuildingState]
    reports: list[GroupReport]


def get_group(db: Db, company_id: uuid.UUID, group_id: uuid.UUID, lock=False) -> BuildingGroup:
    question = select(BuildingGroup).where(
        BuildingGroup.id == group_id, BuildingGroup.company_id == company_id
    )
    group = db.execute(question.with_for_update() if lock else question).scalar_one_or_none()
    if group is None:
        raise ApiError(404, "group_not_found", "This job does not exist.")
    return group


def _states(db: Db, group_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[BuildingState]]:
    newest = (
        select(Measurement)
        .where(Measurement.project_id == Project.id)
        .order_by(Measurement.version.desc())
        .limit(1)
        .lateral()
    )
    rows = db.execute(
        select(
            Project.group_id,
            Project.id,
            Project.group_label,
            Outline.revision,
            Location.prep_status,
            Location.prep_error,
            newest.c.outline_revision,
            newest.c.area_m2,
        )
        .join(Outline, Outline.project_id == Project.id)
        .outerjoin(Location, Location.project_id == Project.id)
        .outerjoin(newest, newest.c.project_id == Project.id)
        .where(Project.group_id.in_(group_ids))
        .order_by(Project.created_at, Project.group_label)
    ).all()
    out: dict[uuid.UUID, list[BuildingState]] = {g: [] for g in group_ids}
    for group_id, project_id, label, revision, prep, error, confirmed, area in rows:
        if confirmed is not None and confirmed == revision:
            state = "confirmed"
        elif confirmed is not None:
            state = "changed"
        elif prep in ("queued", "running"):
            state = "preparing"
        elif prep == "failed":
            state = "failed"
        else:
            state = "open"
        out[group_id].append(
            BuildingState(
                project_id=project_id,
                label=label,
                state=state,
                note=error,
                area_m2=area if state == "confirmed" else None,
            )
        )
    for items in out.values():
        items.sort(key=lambda b: _natural(b.label))
    return out


def _natural(label: str) -> list:
    """Building 2 comes before Building 10."""
    parts = re.split(r"(\d+)", label.casefold())
    return [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in parts]


def _summary(group: BuildingGroup, items: list[BuildingState]) -> dict:
    return {
        "id": group.id,
        "name": group.name,
        "address": group.address,
        "customer": group.customer_name,
        "created_at": group.created_at,
        "buildings": len(items),
        "confirmed": sum(b.state == "confirmed" for b in items),
    }


def _detail(db: Db, group: BuildingGroup) -> GroupOut:
    items = _states(db, [group.id])[group.id]
    drawn = {
        row.id: row
        for row in db.execute(
            select(Project.id, Project.display_units, Outline.data, Outline.result)
            .join(Outline, Outline.project_id == Project.id)
            .where(Project.group_id == group.id)
        )
    }
    with_waste, wastes = 0.0, set()
    for item in items:
        row = drawn[item.project_id]
        totals = row.result.get("totals") or {}
        item.shape = _shape(row.data)
        if item.state == "confirmed":  # then the working result is the confirmed one
            with_waste += totals.get("area_with_waste_m2") or 0
            wastes.add(totals.get("waste_pct"))
        else:
            item.draft_area_m2 = totals.get("area_m2")
            issues = row.result.get("issues") or []
            item.left_to_do = sum(i.get("level") == "blocker" for i in issues)
    reports = db.execute(
        select(Report).where(Report.group_id == group.id).order_by(Report.version.desc())
    ).scalars()
    return GroupOut(
        **_summary(group, items),
        area_m2=round(sum(b.area_m2 or 0 for b in items), 2),
        area_with_waste_m2=round(with_waste, 2),
        waste_pct=wastes.pop() if len(wastes) == 1 else None,
        display_units=drawn[items[0].project_id].display_units if items else "ft",
        items=items,
        reports=[GroupReport.model_validate(r, from_attributes=True) for r in reports],
    )


def _shape(outline: dict) -> list[list[tuple[float, float]]]:
    corners = outline.get("corners") or {}
    return [
        [(round(corners[c]["x"], 1), round(corners[c]["y"], 1)) for c in s["corners"]]
        for s in outline.get("sections") or []
    ]


def _add(
    db: Db, company_id: uuid.UUID, group: BuildingGroup, body: GroupIn | MoreBuildings, finder
) -> None:
    labels = [b.label for b in body.buildings]
    known = set(
        db.execute(select(Project.group_label).where(Project.group_id == group.id)).scalars()
    )
    twice = {x for x in labels if labels.count(x) > 1} | (known & set(labels))
    if twice:
        words = ", ".join(sorted(twice)[:3])
        raise ApiError(409, "label_twice", f"Two buildings have the same name: {words}.")
    if len(known) + len(labels) > MOST:
        raise ApiError(409, "too_many_buildings", f"A job can have at most {MOST} buildings.")

    # Every building is looked up before anything is stored. One request per place.
    by_place: dict[tuple, tuple[Place, list[int]]] = {}
    for i, b in enumerate(body.buildings):
        if b.project_id is not None:
            continue
        place = b.place or body.place
        if place is None:
            raise ApiError(422, "no_place", f"Say near which address {b.label} was picked.")
        by_place.setdefault((place.lon, place.lat), (place, []))[1].append(i)
    spots = {}
    for place, members in by_place.values():
        picked = [
            Picked(
                building_id=body.buildings[i].building_id,
                x=body.buildings[i].x,
                y=body.buildings[i].y,
            )
            for i in members
        ]
        for i, spot in zip(members, find_spots(finder, place, picked), strict=True):
            spots[i] = place, spot
    ids = [s.building.id for _, s in spots.values() if s.building]
    if len(ids) != len(set(ids)):
        raise ApiError(409, "building_twice", "One building was picked twice.")

    try:
        for i, b in enumerate(body.buildings):
            if b.project_id is not None:
                project = get_project(db, company_id, b.project_id, for_update=True)
                if project.group_id is not None:
                    raise ApiError(409, "in_a_group", f"{b.label} is part of a job already.")
                project.group_id, project.group_label = group.id, b.label
                db.flush()
                continue
            place, spot = spots[i]
            project = create_project(
                db,
                company_id,
                f"{group.name[:115]} - {b.label}",
                address=place.label,
                display_units=body.display_units,
                customer_name=group.customer_name,
                group_id=group.id,
                group_label=b.label,
            )
            db.add(location_for(project.id, place, spot, finder))
            db.flush()
    except (IntegrityError, DataError):
        db.rollback()  # the database's own message quotes the row, and with it the address
        raise not_stored() from None


@router.post("", status_code=201, summary="Start a job with several buildings")
def create_group(body: GroupIn, db: Db, company_id: CompanyId, finder: Finder) -> GroupOut:
    address = body.address.strip() or (body.place.label if body.place else "")
    group = BuildingGroup(
        company_id=company_id, name=body.name, address=address, customer_name=body.customer.strip()
    )
    db.add(group)
    db.flush()
    _add(db, company_id, group, body, finder)
    db.commit()
    db.refresh(group)
    return _detail(db, group)


@router.get("", summary="All jobs with several buildings, newest first")
def list_groups(db: Db, company_id: CompanyId) -> list[GroupSummary]:
    groups = list(
        db.execute(
            select(BuildingGroup)
            .where(BuildingGroup.company_id == company_id)
            .order_by(BuildingGroup.created_at.desc())
        ).scalars()
    )
    states = _states(db, [g.id for g in groups]) if groups else {}
    return [GroupSummary(**_summary(g, states[g.id])) for g in groups]


@router.get("/{group_id}", summary="One job with the state of each building")
def read_group(group_id: uuid.UUID, db: Db, company_id: CompanyId) -> GroupOut:
    return _detail(db, get_group(db, company_id, group_id))


@router.post("/{group_id}/buildings", status_code=201, summary="Add buildings to a job")
def add_buildings(
    group_id: uuid.UUID, body: MoreBuildings, db: Db, company_id: CompanyId, finder: Finder
) -> GroupOut:
    group = get_group(db, company_id, group_id, lock=True)
    _add(db, company_id, group, body, finder)
    db.commit()
    return _detail(db, group)


@router.delete(
    "/{group_id}/buildings/{project_id}",
    summary="Take a building out of a job; its project stays",
)
def take_out(group_id: uuid.UUID, project_id: uuid.UUID, db: Db, company_id: CompanyId) -> GroupOut:
    group = get_group(db, company_id, group_id, lock=True)
    project = get_project(db, company_id, project_id, for_update=True)
    if project.group_id != group.id:
        raise ApiError(404, "project_not_found", "This building is not part of the job.")
    project.group_id, project.group_label = None, ""
    if project.status != "confirmed":  # perhaps it was the last open one
        tell_if_finished(db, company_id, group.id)
    db.commit()
    return _detail(db, group)


@router.delete("/{group_id}", status_code=204, summary="Delete a job with all its buildings")
def delete_group(
    group_id: uuid.UUID, db: Db, storage: Storage, company_id: CompanyId, user: CurrentUser
) -> None:
    group = get_group(db, company_id, group_id, lock=True)
    folders = [
        str(i) for i in db.execute(select(Project.id).where(Project.group_id == group.id)).scalars()
    ]
    log_action(db, user, "group_deleted", group.name, group_id=group.id, buildings=len(folders))
    db.execute(delete(BuildingGroup).where(BuildingGroup.id == group.id))
    db.commit()
    # As for one project: the files go after the rows.
    for folder in [*folders, f"groups/{group_id}"]:
        try:
            storage.delete(folder)
        except OSError:
            log.exception("could not delete the files in %s", folder)


WHY = {
    "preparing": "its photos and heights are still being prepared",
    "failed": "its photos could not be prepared",
    "open": "its roof is not confirmed yet",
    "changed": "its roof was changed after it was confirmed",
}


@router.post("/{group_id}/reports", status_code=201, summary="One PDF for all confirmed buildings")
def make_group_report(
    group_id: uuid.UUID, db: Db, storage: Storage, company_id: CompanyId, user: CurrentUser
) -> GroupReport:
    group = get_group(db, company_id, group_id, lock=True)
    now = db.execute(select(func.now())).scalar_one()
    last = db.execute(
        select(func.max(Report.version)).where(Report.group_id == group.id)
    ).scalar_one()
    version = (last or 0) + 1
    buildings, lines, missing, first = [], [], [], None
    for item in _states(db, [group.id])[group.id]:
        if item.state != "confirmed":
            missing.append((item.label, WHY[item.state]))
            continue

        def load(project_id=item.project_id):
            project = db.get(Project, project_id)
            return facts_of(db, storage, project, confirmed_roof(db, project_id), version, now)

        try:
            facts = load()
        except FileNotFoundError:
            missing.append((item.label, "its picture is missing"))
            continue
        first = first or facts
        lines.append(line_of(item.label, facts))
        buildings.append(Building(item.label, load))
    if first is None:
        raise ApiError(409, "nothing_confirmed", "Confirm at least one building first.")
    whole = replace(
        first, address=group.address or group.name, customer=group.customer_name, version=version
    )
    data = group_pdf(whole, lines, missing, buildings)
    report = new_report(storage, f"groups/{group.id}", data, "roof", version, group_id=group.id)
    db.add(report)
    log_action(
        db, user, "report_made", group.name, group_id=group.id, version=version,
        buildings=len(lines), missing=len(missing),
    )  # fmt: skip
    save_report(db, storage, report)
    return GroupReport.model_validate(report, from_attributes=True)
