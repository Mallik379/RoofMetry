"""A second look at the borders by an AI service (API-37). It only suggests: no route here
writes to the drawing."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit import log as log_action
from app.deps import CurrentUser, Db, get_storage
from app.errors import ApiError
from app.measuring import selected_image, working_key
from app.models import AiCheck, AuditEntry, Company, Outline
from app.projects import get_project
from app.second_look import AiService, ServiceDown
from app.second_look.looking import WrongShape, cost_micro_usd, prepare, read_answer
from app.settings import get_settings
from app.storage import LocalStorage

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects/{project_id}/second-looks", tags=["second look"])

Storage = Annotated[LocalStorage, Depends(get_storage)]
DAY = timedelta(days=1)
# Longer than any answer takes. After that the server was stopped in between.
STILL_ASKING = timedelta(minutes=5)


def _service(request: Request) -> AiService | None:
    return request.app.state.ai_service


Service = Annotated[AiService | None, Depends(_service)]


class PointOut(BaseModel):
    x: float
    y: float


class LineOut(BaseModel):
    a: PointOut
    b: PointOut


class Doubt(BaseModel):
    edge_key: str
    reason: str
    line: LineOut | None = Field(description="In pixels of the working image, a and b as the edge")
    decision: Literal["used", "kept"] | None


class SecondLook(BaseModel):
    id: uuid.UUID
    revision: int = Field(description="The drawing it was about")
    service: str
    asked_at: datetime
    borders: list[Doubt]


class SecondLooks(BaseModel):
    service: str | None = Field(description="Who gets the photo. null: switched off")
    left_today: int
    looks: list[SecondLook]


class Ask(BaseModel):
    revision: int = Field(ge=0)


class Decision(BaseModel):
    edge_key: str = Field(max_length=200)
    decision: Literal["used", "kept"]


TITLES = {"claude": "Claude", "openai": "OpenAI", "gemini": "Gemini"}


def _out(row: AiCheck) -> SecondLook:
    return SecondLook(
        id=row.id,
        revision=row.revision,
        service=TITLES[row.service],
        asked_at=row.created_at,
        borders=[
            Doubt(**b, decision=row.decisions.get(b["edge_key"], {}).get("decision"))
            for b in row.answer or []
        ],
    )


def _asked_today(db: Session, company_id: uuid.UUID) -> tuple[int, datetime | None]:
    """How many in the last 24 hours, and the first of them. Counted in the log of actions:
    it stays when a project is deleted."""
    return db.execute(
        select(func.count(), func.min(AuditEntry.created_at)).where(
            AuditEntry.company_id == company_id,
            AuditEntry.action == "second_look_asked",
            AuditEntry.created_at > func.now() - DAY,
        )
    ).one()


@router.get("", summary="The second looks at this drawing, and whether one can be asked for")
def looks(project_id: uuid.UUID, db: Db, user: CurrentUser, service: Service) -> SecondLooks:
    project = get_project(db, user.company_id, project_id)
    rows = db.execute(
        select(AiCheck)
        .where(AiCheck.project_id == project.id, AiCheck.status == "answered")
        .order_by(AiCheck.created_at.desc())
    ).scalars()
    asked, _ = _asked_today(db, user.company_id)
    return SecondLooks(
        service=service.title if service else None,
        left_today=max(0, get_settings().AI_LOOKS_PER_DAY - asked) if service else 0,
        looks=[_out(r) for r in rows],
    )


@router.post("", status_code=201, summary="Ask the AI service for a second look")
def ask(
    project_id: uuid.UUID, body: Ask, db: Db, storage: Storage, user: CurrentUser, service: Service
) -> SecondLook:
    """The roof on the photo and the borders go to the service, without a name or an address.
    It can take a minute. The drawing stays as it is."""
    project = get_project(db, user.company_id, project_id, for_update=True)
    if service is None:
        raise ApiError(409, "not_set_up", "The second look is not switched on.")
    saved = db.execute(select(Outline).where(Outline.project_id == project.id)).scalar_one()
    if saved.revision != body.revision:
        raise ApiError(
            409,
            "revision_conflict",
            "The drawing was changed after this version, maybe in another tab. Reload it, "
            "then ask again.",
        )
    image, edges = selected_image(db, project.id), (saved.result or {}).get("edges") or []
    if image is None or not edges:
        raise ApiError(409, "nothing_drawn", "Draw the roof first.")
    if image.source_kind != "photo":
        # A plan has the address and the names of people printed on it.
        raise ApiError(409, "not_a_photo", "A second look works only on photos, not on plans.")

    # One company takes turns here, so many clicks at once do not pass the limit.
    db.execute(
        select(Company.id).where(Company.id == user.company_id).with_for_update(key_share=True)
    )
    if db.execute(
        select(AiCheck.id).where(
            AiCheck.project_id == project.id,
            AiCheck.status == "asking",
            AiCheck.created_at > func.now() - STILL_ASKING,
        )
    ).first():
        raise ApiError(409, "still_looking", "A second look at this roof is already running.")
    limit = get_settings().AI_LOOKS_PER_DAY
    asked, first = _asked_today(db, user.company_id)
    if asked >= limit:
        wait = int((first + DAY - datetime.now(UTC)).total_seconds()) + 1 if first else 86_400
        raise ApiError(
            429,
            "daily_limit",
            f"Your company can ask for {limit} second looks a day. Try again later.",
            {"retry_after_s": max(1, wait)},
        )
    sent = prepare(storage.get(working_key(image)), edges)
    row = AiCheck(
        project_id=project.id,
        revision=saved.revision,
        service=service.name,
        model=service.model,
        asked_by=user.id,
    )
    db.add(row)
    log_action(
        db, user, "second_look_asked", project.name, project_id=project.id, service=service.title
    )
    db.commit()  # no lock and no connection is held while the service thinks

    try:
        reply = service.look(sent.question)
    except ServiceDown as error:
        log.warning("%s gave no second look: %s", service.name, error)
        _finish(db, row, status="failed")
        raise ApiError(
            503, "second_look_down", f"{service.title} does not answer right now. Try again later."
        ) from None
    except Exception:
        _finish(db, row, status="failed")
        raise
    spent = {
        "input_tokens": reply.input_tokens,
        "output_tokens": reply.output_tokens,
        "cost_micro_usd": cost_micro_usd(
            service.model, reply.input_tokens, reply.output_tokens, get_settings().ai_prices
        ),
    }
    try:
        if reply.text is None:
            raise WrongShape("no answer")
        doubts = read_answer(reply.text, sent, service.grid)
    except WrongShape as error:
        log.warning("an answer of %s was thrown away: %s", service.name, error)
        _finish(db, row, status="thrown_away", **spent)
        raise ApiError(
            502,
            "no_usable_answer",
            f"{service.title} gave no answer that can be used. Your drawing is as it was.",
        ) from None
    if not _finish(db, row, status="answered", answer=doubts, **spent):
        raise ApiError(404, "project_not_found", "This project does not exist.")
    db.refresh(row)
    return _out(row)


def _finish(db: Session, row: AiCheck, **values: Any) -> bool:
    """False when the project was deleted in the meantime."""
    done = db.execute(
        update(AiCheck)
        .where(AiCheck.id == row.id)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return done.rowcount == 1


@router.put("/{look_id}/decision", summary="Note what the person did with one suggestion")
def decide(
    project_id: uuid.UUID, look_id: uuid.UUID, body: Decision, db: Db, user: CurrentUser
) -> SecondLook:
    """Only a note. To use a line, the person's own drawing is saved with it as always."""
    project = get_project(db, user.company_id, project_id)
    row = db.execute(
        select(AiCheck)
        .where(
            AiCheck.id == look_id, AiCheck.project_id == project.id, AiCheck.status == "answered"
        )
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise ApiError(404, "second_look_not_found", "This second look does not exist.")
    doubt = next((b for b in row.answer or [] if b["edge_key"] == body.edge_key), None)
    if doubt is None:
        raise ApiError(404, "border_not_found", "The second look says nothing about this border.")
    if body.decision == "used" and doubt["line"] is None:
        raise ApiError(409, "no_suggestion", "There is no suggested line for this border.")
    row.decisions = row.decisions | {
        body.edge_key: {
            "decision": body.decision,
            "by": str(user.id),
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    }
    db.commit()
    return _out(row)
