"""Test files made in memory."""

import io

from PIL import Image
from pypdf import PdfWriter


def picture(fmt: str, size=(800, 600), mode="RGB", color=(40, 120, 200), **save) -> bytes:
    image = Image.new(mode, size, color)
    out = io.BytesIO()
    image.save(out, format=fmt, **save)
    return out.getvalue()


def marked_photo(size=(800, 600), orientation: int | None = None) -> bytes:
    """A JPEG with a red square in the top-left corner of its stored pixels."""
    image = Image.new("RGB", size, (255, 255, 255))
    image.paste((255, 0, 0), (0, 0, 100, 100))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation  # EXIF Orientation
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif.tobytes(), quality=95)
    return out.getvalue()


def pdf(pages: int = 1, size_pt=(612, 792), password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(*size_pt)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def pdf_with_page_sizes(*sizes_pt) -> bytes:
    writer = PdfWriter()
    for size in sizes_pt:
        writer.add_blank_page(*size)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
