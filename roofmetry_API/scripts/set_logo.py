"""Puts a logo on the reports of a company, until the app has its own page for it (UI-16).

    uv run python scripts/set_logo.py --test            a drawing that says TEST LOGO
    uv run python scripts/set_logo.py my-logo.png       your own logo
    uv run python scripts/set_logo.py --remove          the company name in words again

With more than one company, name it: --company "Alder Roofing".
"""

import argparse
import io
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import make_engine
from app.models import Company
from app.settings import get_settings
from app.storage import LocalStorage
from app.uploads import UploadRefused, clean_logo


def test_logo() -> bytes:
    """A plain roof that nobody can take for the logo of a real company."""
    image = Image.new("RGBA", (1040, 320), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    dark, light = (31, 78, 121, 255), (91, 155, 213, 255)
    draw.polygon([(20, 230), (170, 70), (320, 230), (282, 230), (170, 112), (58, 230)], fill=dark)
    draw.polygon([(190, 90), (250, 40), (400, 230), (362, 230), (247, 90), (215, 118)], fill=light)
    draw.rectangle((20, 250, 400, 266), fill=dark)
    draw.text((430, 82), "TEST LOGO", fill=dark, font=ImageFont.load_default(96))
    draw.text((434, 200), "Replace with your own", fill=light, font=ImageFont.load_default(50))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def set_logo(session: Session, storage: LocalStorage, company: Company, data: bytes | None) -> None:
    """Stores the logo, or removes it. Reports made before keep the logo they have."""
    before = company.logo_key
    key = None
    if data is not None:
        key = f"companies/{company.id}/logo-{uuid.uuid4()}.png"
        storage.put(key, clean_logo(data))
    company.logo_key = key
    session.commit()
    if before:
        storage.delete(before)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("file", nargs="?", type=Path, help="a PNG, JPEG or WebP picture")
    what.add_argument("--test", action="store_true")
    what.add_argument("--remove", action="store_true")
    parser.add_argument("--company", help="the name, when there is more than one")
    args = parser.parse_args(argv)
    with Session(make_engine()) as session:
        found = list(session.execute(select(Company)).scalars())
        if args.company:
            found = [c for c in found if c.name == args.company]
        if len(found) != 1:
            print(f"{len(found)} companies fit. Name one with --company.")
            return 1
        try:
            data = None if args.remove else test_logo() if args.test else args.file.read_bytes()
            set_logo(session, LocalStorage(get_settings().STORAGE_DIR), found[0], data)
        except (OSError, UploadRefused) as error:
            print(f"The logo was not changed: {error}")
            return 1
        print(f"Done for {found[0].name}. Make a new report to see it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
