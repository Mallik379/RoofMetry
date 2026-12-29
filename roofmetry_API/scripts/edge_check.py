"""Print both edge-check measures for every edge of one project (API-7).

The limits in app/engine/edge_check.py are starting values that nobody has tested on
real photos. Run this on real projects to see where they should be:

    uv run python scripts/edge_check.py <project id>

It only reads; it changes nothing.
"""

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.engine import (
    edge_check,
    measure,
)
from app.models import Image, Outline, Project
from app.settings import get_settings
from app.storage import LocalStorage


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    try:
        project_id = uuid.UUID(sys.argv[1])
    except ValueError:
        print(f"Not a project id: {sys.argv[1]}")
        return 2

    with Session(get_engine()) as db:
        project = db.get(Project, project_id)
        if project is None:
            print("No project with this id.")
            return 1
        outline = db.get(Outline, project_id)
        image = db.execute(
            select(Image).where(Image.project_id == project_id, Image.selected)
        ).scalar_one_or_none()
    if image is None:
        print("This project has no image.")
        return 1

    storage = LocalStorage(get_settings().STORAGE_DIR)
    data = storage.get(f"{image.storage_key}/working-{image.page}.png")
    gray = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    result = measure(outline.data or {})
    half = edge_check.strip_half_width(result.scale.m_per_px, None)

    print(f"{project.name}  ({image.source_kind}, {gray.shape[1]} x {gray.shape[0]} px)")
    if image.source_kind != "photo":
        print("Note: drawings are never checked; the numbers below are for interest only.")
    print(
        f"Limits: shadow if median < {edge_check.SHADOW_MEDIAN}; no_clear_line if clear share "
        f"< {edge_check.CLEAR_SHARE:.0%} (step >= {edge_check.STEP_MIN}); "
        f"strip {half} px each side\n"
    )
    print(f"{'edge':<24}{'type':<14}{'px':>7}{'median':>8}{'clear':>8}  {'result':<14}review")
    for edge in result.edges:
        reading = edge_check.read_edge(gray, (edge.a.x, edge.a.y), (edge.b.x, edge.b.y), half)
        length = ((edge.b.x - edge.a.x) ** 2 + (edge.b.y - edge.a.y) ** 2) ** 0.5
        if reading is None:
            print(f"{edge.key:<24}{edge.type or '-':<14}{length:>7.0f}{'too short to check':>30}")
            continue
        print(
            f"{edge.key:<24}{edge.type or '-':<14}{length:>7.0f}{reading.median:>8.0f}"
            f"{reading.clear_share:>8.0%}  {reading.unclear or 'clear':<14}{edge.review or ''}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
