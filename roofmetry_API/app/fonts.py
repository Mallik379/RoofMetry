"""The letters of every PDF: Liberation Sans, as wide as Helvetica, under the SIL Open Font
License (`app/font_files/LICENSE`). It knows Latin letters with all their accents, Greek and Cyrillic."""

import unicodedata
from pathlib import Path

from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.pdfbase.ttfonts import TTFont

NORMAL, BOLD = "LiberationSans", "LiberationSans-Bold"
FOLDER = Path(__file__).parent / "font_files"
_fonts = [
    TTFont(NORMAL, FOLDER / "LiberationSans-Regular.ttf"),
    TTFont(BOLD, FOLDER / "LiberationSans-Bold.ttf"),
]
for _font in _fonts:
    registerFont(_font)
KNOWN = frozenset.intersection(*(frozenset(f.face.charToGlyph) for f in _fonts))


def plain(text: str) -> str:
    """The text in letters the PDF can show. An accent it does not know is left out, a letter
    it does not know becomes "?"."""
    out = []
    for letter in unicodedata.normalize("NFC", text):
        if letter.isspace():
            out.append(" ")
        elif unicodedata.category(letter) in ("Cc", "Cf"):
            continue  # hidden signs
        elif ord(letter) in KNOWN:
            out.append(letter)
        elif unicodedata.category(letter) != "Mn":
            base = unicodedata.normalize("NFKD", letter)
            out.append("".join(x for x in base if ord(x) in KNOWN) or "?")
    return "".join(out)
