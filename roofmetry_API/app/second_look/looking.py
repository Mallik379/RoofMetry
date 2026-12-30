"""The picture that is sent, the check of the answer, and what it cost.

Nothing here writes to a drawing. A suggestion is stored beside it; only a person who saves
the drawing themselves changes it."""

import math
import re
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.second_look.base import Border, Question

LONGEST_PX = 1568  # no service makes a picture of this size smaller by itself
AROUND = 0.15  # of the roof's size, on each side
LEAST_AROUND_PX = 40
MAX_REASON = 500

# Dollars for a million tokens, sent and answered (December 2026).
PRICES = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "gpt-6.2-sol": (2.0, 10.0),
    "gemini-helium": (1.5, 7.5),
}


@dataclass(frozen=True)
class Sent:
    """The question, and how its places lead back to the working image."""

    question: Question
    keys: list[str]  # the border with number 1 is keys[0]
    left: int
    top: int
    scale: float  # pixels sent for one pixel of the working image


def prepare(png: bytes, edges: list[dict[str, Any]]) -> Sent:
    """Only the roof and a little around it, as a new JPEG: no file name, no place and no
    date go along. `edges` are those of the saved result."""
    picture = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    height, width = picture.shape[:2]
    xs = [e[end]["x"] for e in edges for end in "ab"]
    ys = [e[end]["y"] for e in edges for end in "ab"]
    around = max(LEAST_AROUND_PX, AROUND * max(max(xs) - min(xs), max(ys) - min(ys)))
    left = min(max(0, math.floor(min(xs) - around)), width - 1)
    top = min(max(0, math.floor(min(ys) - around)), height - 1)
    right = max(left + 1, min(width, math.ceil(max(xs) + around)))
    bottom = max(top + 1, min(height, math.ceil(max(ys) + around)))
    cut = picture[top:bottom, left:right]
    scale = min(1.0, LONGEST_PX / max(cut.shape[:2]))
    if scale < 1:
        size = (max(1, round(cut.shape[1] * scale)), max(1, round(cut.shape[0] * scale)))
        cut = cv2.resize(cut, size, interpolation=cv2.INTER_AREA)
    done, jpeg = cv2.imencode(".jpg", cut, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not done:
        raise ValueError("the picture could not be written")
    borders = [
        Border(
            number,
            e["type"],
            (e["a"]["x"] - left) * scale,
            (e["a"]["y"] - top) * scale,
            (e["b"]["x"] - left) * scale,
            (e["b"]["y"] - top) * scale,
        )
        for number, e in enumerate(edges, start=1)
    ]
    question = Question(jpeg.tobytes(), cut.shape[1], cut.shape[0], borders)
    return Sent(question, [e["key"] for e in edges], left, top, scale)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _Line(_Strict):
    ax: float
    ay: float
    bx: float
    by: float


class _Doubt(_Strict):
    number: int
    reason: str = Field(min_length=1, max_length=MAX_REASON)
    line: _Line | None


class _Answer(_Strict):
    borders: list[_Doubt]


class WrongShape(Exception):
    """The answer is not what was agreed. The text is for our log and quotes nothing."""


def read_answer(text: str, sent: Sent, grid: int | None = None) -> list[dict[str, Any]]:
    """The doubts, in places of the working image. One thing wrong, and all of it goes: an
    answer with a made-up border is not to be trusted about the others."""
    try:
        doubts = _Answer.model_validate_json(text).borders
    except ValidationError as error:
        raise WrongShape(error.errors()[0]["type"]) from None
    numbers = [d.number for d in doubts]
    if len(set(numbers)) != len(numbers):
        raise WrongShape("a border twice")
    q = sent.question
    found = []
    for doubt in doubts:
        if not 1 <= doubt.number <= len(sent.keys):
            raise WrongShape("a border that does not exist")
        reason = re.sub(r"[\s\x00-\x1f\x7f]+", " ", doubt.reason).strip()
        if not reason:
            raise WrongShape("no reason")
        line = None
        if doubt.line is not None:
            across, down = (q.width / grid, q.height / grid) if grid else (1, 1)
            a = (doubt.line.ax * across, doubt.line.ay * down)
            b = (doubt.line.bx * across, doubt.line.by * down)
            if not all(0 <= x <= q.width and 0 <= y <= q.height for x, y in (a, b)):
                raise WrongShape("a line outside the picture")
            if math.dist(a, b) < 2:
                raise WrongShape("a line without a length")
            own = q.borders[doubt.number - 1]
            start, end = (own.ax, own.ay), (own.bx, own.by)
            if math.dist(b, start) + math.dist(a, end) < math.dist(a, start) + math.dist(b, end):
                a, b = b, a  # so each end belongs to its own corner
            line = {
                name: {
                    "x": round(x / sent.scale + sent.left, 1),
                    "y": round(y / sent.scale + sent.top, 1),
                }
                for name, (x, y) in (("a", a), ("b", b))
            }
        found.append({"edge_key": sent.keys[doubt.number - 1], "reason": reason, "line": line})
    return found


def cost_micro_usd(
    model: str, input_tokens: int, output_tokens: int, prices: tuple[float, float] | None = None
) -> int | None:
    """In millionths of a dollar, because one look costs only a few cents. None when the
    price of the model is not known."""
    prices = prices or PRICES.get(model)
    if prices is None:
        return None
    return round(input_tokens * prices[0] + output_tokens * prices[1])
