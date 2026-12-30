"""What the words on a drawing say: scale, pitch and dimensions."""

import re
from dataclasses import dataclass

IN, FT = 0.0254, 0.3048

_DASHES = str.maketrans({"\u2019": "'", "\u2032": "'", "\u201d": '"', "\u2033": '"',
                         "\u2013": "-", "\u2014": "-", "\u00a0": " ", "\u2212": "-"})  # fmt: skip
_NUMBER = r"(?:\d+\s+\d+\s*/\s*\d+|\d+\s*/\s*\d+|\d+(?:\.\d+)?|\.\d+)"
_FEET = rf"(\d+(?:\.\d+)?)\s*(?:'|ft\b|feet\b)(?:\s*-?\s*({_NUMBER})\s*(?:\"|''|in\b))?"
_SCALE_FEET = re.compile(
    rf"({_NUMBER})\s*(?:\"|''|in\b|inch(?:es)?\b)\s*=\s*{_FEET}", re.IGNORECASE
)
_SCALE_RATIO = re.compile(r"(?<![\d:/.])1\s*:\s*(\d{1,4})(?![\d:/.])")
_PITCH = re.compile(
    r"(?<![\d/:.\-])(\d{1,2}(?:\.\d+)?)\s*\"?\s*(?:/|:|\bin\b|\bon\b)\s*12\b\"?(?!\s*[/:\-.]\s*\d)",
    re.IGNORECASE,
)
_DIM_FEET = re.compile(rf"^\s*{_FEET}\s*$", re.IGNORECASE)
_DIM_INCH = re.compile(rf"^\s*({_NUMBER})\s*\"\s*$")
_DIM_METRE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(mm|cm|m)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class WrittenScale:
    ratio: float  # metres in reality per metre on paper
    words: str


def number(text: str) -> float:
    whole = 0.0
    for part in re.sub(r"\s*/\s*", "/", text.strip()).split():
        top, _, bottom = part.partition("/")
        whole += float(top) / float(bottom) if bottom and float(bottom) else float(top)
    return whole


def plain(text: str) -> str:
    return " ".join(text.translate(_DASHES).split())


def scale_in(text: str) -> WrittenScale | None:
    text = plain(text)
    found = _SCALE_FEET.search(text)
    if found:
        paper = number(found[1]) * IN
        real = float(found[2]) * FT + (number(found[3]) * IN if found[3] else 0)
        if paper > 0 and 1 <= real / paper <= 5000:
            return WrittenScale(real / paper, found[0].strip())
    found = _SCALE_RATIO.search(text)
    # "1:12" alone may be a slope. A ratio counts when it is called a scale or is large.
    if (
        found
        and int(found[1]) >= 5
        and (re.search(r"\bscale\b", text, re.IGNORECASE) or int(found[1]) >= 20)
    ):
        return WrittenScale(float(found[1]), found[0].strip())
    return None


def pitch_in(text: str) -> float | None:
    found = _PITCH.search(plain(text))
    if not found or "=" in text:
        return None
    value = float(found[1])
    return value if 0 <= value <= 24 else None


def length_in(text: str) -> float | None:
    """Metres, when the words are a dimension and nothing else."""
    text = plain(text)
    if found := _DIM_FEET.match(text):
        return float(found[1]) * FT + (number(found[2]) * IN if found[2] else 0)
    if found := _DIM_INCH.match(text):
        return number(found[1]) * IN
    if found := _DIM_METRE.match(text):
        return (
            float(found[1].replace(",", ".")) * {"mm": 0.001, "cm": 0.01, "m": 1}[found[2].lower()]
        )
    return None
