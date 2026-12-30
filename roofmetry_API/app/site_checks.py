"""Numbers a person measured on site, beside what the app calculated (API-19).

A key says which number: `edge:<edge key>`, `pitch:<section id>`, `area:<section id>`,
`total_area`, `total:<edge type>`, or `count:<word>` for something the app does not count,
such as `count:skylights`. A check never changes the drawing or a result.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.engine import Outline, Result
from app.models import CheckedValue, Measurement

COUNT = re.compile(r"count:[a-z][a-z _-]{1,38}")


class UnknownKey(Exception):
    pass


@dataclass(frozen=True)
class Calculated:
    value: float | None
    unit: str
    label: str


def calculated(key: str, outline: Outline, result: Result) -> Calculated:
    """What the app says for this number, its unit, and its name for people."""
    kind, _, rest = key.partition(":")
    if kind == "edge":
        for edge in result.edges:
            if edge.key == rest:
                name = (edge.type or "edge").replace("_", " ").capitalize()
                names = {s.id: s.label or s.id for s in outline.sections}
                of = " and ".join(names[s] for s in edge.sections if s in names)
                return Calculated(edge.length_m, "m", f"{name} of {of}")
    elif kind in ("pitch", "area"):
        for s in result.sections:
            if s.id == rest:
                name = s.label or s.id
                if kind == "pitch":
                    return Calculated(s.pitch12, "pitch12", f"Pitch of {name}")
                return Calculated(s.area_m2, "m2", f"Area of {name}")
    elif key == "total_area":
        return Calculated(result.totals.area_m2, "m2", "Total roof area")
    elif kind == "total" and rest in result.totals.lengths:
        total = result.totals.lengths[rest].length_m
        return Calculated(total, "m", f"All of type {rest.replace('_', ' ')}")
    elif COUNT.fullmatch(key):
        return Calculated(None, "count", rest.capitalize())
    raise UnknownKey(key)


def newest_checks(db: Session, project_id: uuid.UUID) -> list[CheckedValue]:
    """The newest value for every key, also from before the roof was confirmed again."""
    return list(
        db.execute(
            select(CheckedValue)
            .join(Measurement, Measurement.id == CheckedValue.measurement_id)
            .where(Measurement.project_id == project_id)
            .ext(distinct_on(CheckedValue.key))
            .order_by(CheckedValue.key, CheckedValue.id.desc())
        ).scalars()
    )


def checked_edges(db: Session, project_id: uuid.UUID) -> dict[str, float]:
    """Metres per edge key, for the check of the drawing."""
    return {
        c.key.removeprefix("edge:"): c.value
        for c in newest_checks(db, project_id)
        if c.key.startswith("edge:")
    }


@dataclass(frozen=True)
class SiteCheck:
    """One line of the report."""

    label: str
    unit: str
    calculated: float | None
    measured: float
    note: str
    when: datetime


def for_report(db: Session, project_id: uuid.UUID, outline: Outline, result: Result):
    lines = []
    for c in newest_checks(db, project_id):
        try:
            now = calculated(c.key, outline, result)
        except UnknownKey:
            continue  # this border is not part of the roof any more
        lines.append(SiteCheck(now.label, c.unit, now.value, c.value, c.note, c.created_at))
    return tuple(sorted(lines, key=lambda x: (x.unit, x.label)))
