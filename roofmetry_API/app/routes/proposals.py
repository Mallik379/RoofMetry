"""What was found in an uploaded drawing, as proposals for a person (API-24)."""

import json
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.deps import Db, current_company_id, get_storage
from app.drawings.find import propose
from app.drawings.process import CannotRead, read_drawing
from app.measuring import selected_image
from app.projects import get_project
from app.routes.projects import original_key
from app.storage import LocalStorage
from app.uploads import detect_kind

router = APIRouter(prefix="/api/projects/{project_id}/proposals", tags=["reading drawings"])

READER = "1"  # another one reads every drawing again


class Proposals(BaseModel):
    """`nothing` is a scan or a photo: set the scale with two known lengths."""

    status: Literal["found", "nothing", "failed"]
    code: str | None = None
    message: str | None = None
    corners: dict[str, dict[str, float]] = {}
    faces: list[dict[str, Any]] = []
    scale: dict[str, Any] | None = None
    dimensions: dict[str, int] = {"found": 0, "agree": 0}
    warnings: list[dict[str, str]] = []


@router.get("", summary="Faces, scale and pitches found in the drawing")
def read_proposals(
    project_id: uuid.UUID,
    db: Db,
    storage: Annotated[LocalStorage, Depends(get_storage)],
    company_id: Annotated[uuid.UUID, Depends(current_company_id)],
) -> Proposals:
    project = get_project(db, company_id, project_id)
    image = selected_image(db, project.id)
    if image is None or image.origin != "upload" or image.source_kind != "drawing":
        return Proposals(status="nothing")
    key = f"{image.storage_key}/proposals-{READER}-{image.page}.json"
    page, width, height = image.page, image.width_px, image.height_px
    original = original_key(image)
    db.rollback()  # reading takes seconds: keep no connection meanwhile
    try:
        return Proposals.model_validate(json.loads(storage.get(key)))
    except (FileNotFoundError, ValueError):
        pass
    data = storage.get(original)
    kind = detect_kind(data)
    if kind not in ("pdf", "dxf"):
        return Proposals(status="nothing")
    try:
        found = Proposals(**propose(read_drawing(data, kind, page), width, height))
    except CannotRead as error:
        found = Proposals(status="failed", code=error.code, message=error.message)
        if error.code in ("busy", "too_slow"):
            return found  # may work the next time
    storage.put(key, found.model_dump_json().encode())
    return found
