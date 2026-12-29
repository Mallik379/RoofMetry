"""Reading an uploaded drawing or photo, and making the working image.

Plain functions: bytes in, a working PNG out, or an UploadRefused with a code and a
sentence a person can act on. Nothing is stored here.
"""

import hashlib
import io
import threading
import warnings
from dataclasses import dataclass

import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 40 * 1024 * 1024
MAX_PIXELS = 100_000_000
MIN_SHORT_SIDE = 400
MAX_LONG_SIDE = 6000
PDF_DPI = 200

# Pillow refuses images far beyond our own limit before decoding them.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

# PDFium is not safe to use from several threads at once.
_PDFIUM_LOCK = threading.Lock()
_PDFIUM_PASSWORD_ERROR = 4

KINDS = ("pdf", "png", "jpeg", "webp", "tiff")


class UploadRefused(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class WorkingImage:
    png: bytes
    width_px: int
    height_px: int
    page: int
    page_count: int


def detect_kind(data: bytes) -> str | None:
    """The file type from its first bytes. The file name is never trusted."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    return None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _refuse_unsupported() -> UploadRefused:
    return UploadRefused(
        415,
        "unsupported_file",
        "This file is not a PDF, PNG, JPEG, WebP or TIFF. Upload a drawing or a photo "
        "in one of these formats.",
    )


def _damaged() -> UploadRefused:
    return UploadRefused(
        422, "damaged_file", "This file is damaged and cannot be read. Try saving it again."
    )


def _no_page(page: int, page_count: int) -> UploadRefused:
    pages = "1 page" if page_count == 1 else f"{page_count} pages"
    return UploadRefused(
        422, "page_not_found", f"Page {page} does not exist. This file has {pages}."
    )


def _check_pixels(width: int, height: int) -> None:
    if width * height > MAX_PIXELS:
        raise UploadRefused(
            413,
            "too_many_pixels",
            f"This image has {width * height / 1e6:.0f} megapixels. The limit is "
            f"{MAX_PIXELS // 1_000_000}. Make it smaller and upload it again.",
        )


def _finish(image: Image.Image, page: int, page_count: int) -> WorkingImage:
    """Check the size, make it RGB, fit it within the longest side, save as PNG."""
    width, height = image.size
    if min(width, height) < MIN_SHORT_SIDE:
        raise UploadRefused(
            422,
            "image_too_small",
            f"This image is {width} × {height} pixels. The shorter side needs at least "
            f"{MIN_SHORT_SIDE} pixels to place corners accurately.",
        )
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    elif image.mode != "RGB":
        image = image.convert("RGB")
    longest = max(width, height)
    if longest > MAX_LONG_SIDE:
        factor = MAX_LONG_SIDE / longest
        size = (max(1, round(width * factor)), max(1, round(height * factor)))
        image = image.resize(size, Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=False)
    return WorkingImage(out.getvalue(), image.width, image.height, page, page_count)


def _from_picture(data: bytes, page: int) -> WorkingImage:
    try:
        with warnings.catch_warnings():
            # Pillow warns about very large images; _check_pixels refuses them itself.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
        with image:
            _check_pixels(*image.size)
            if page != 1:
                raise _no_page(page, 1)
            image.load()
            upright = ImageOps.exif_transpose(image)
            return _finish(upright, page=1, page_count=1)
    except UploadRefused:
        raise
    except Image.DecompressionBombError:
        raise UploadRefused(
            413, "too_many_pixels", "This image has too many pixels. Make it smaller."
        ) from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise _damaged() from None


def _from_pdf(data: bytes, page: int) -> WorkingImage:
    with _PDFIUM_LOCK:
        try:
            document = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            if getattr(error, "err_code", None) == _PDFIUM_PASSWORD_ERROR:
                raise UploadRefused(
                    422,
                    "locked_pdf",
                    "This PDF is locked with a password. Save it without the password "
                    "and upload it again.",
                ) from None
            raise _damaged() from None
        try:
            page_count = len(document)
            if page_count == 0:
                raise _damaged()
            if not 1 <= page <= page_count:
                raise _no_page(page, page_count)
            pdf_page = document[page - 1]
            width_pt, height_pt = pdf_page.get_size()
            scale = PDF_DPI / 72
            longest = max(width_pt, height_pt) * scale
            if longest > MAX_LONG_SIDE:
                scale *= MAX_LONG_SIDE / longest
            _check_pixels(round(width_pt * scale), round(height_pt * scale))
            try:
                picture = pdf_page.render(scale=scale).to_pil()
            except pdfium.PdfiumError:
                raise _damaged() from None
        finally:
            document.close()
    return _finish(picture, page=page, page_count=page_count)


def make_working_image(data: bytes, page: int = 1) -> tuple[str, WorkingImage]:
    """Check an upload and make its working image. Returns (kind, working image)."""
    if len(data) > MAX_BYTES:
        raise UploadRefused(
            413,
            "file_too_large",
            f"This file is larger than {MAX_BYTES // (1024 * 1024)} MB. Make it smaller "
            "and upload it again.",
        )
    if len(data) == 0:
        raise UploadRefused(422, "empty_file", "This file is empty. Choose another file.")
    kind = detect_kind(data)
    if kind is None:
        raise _refuse_unsupported()
    if page < 1:
        raise UploadRefused(422, "page_not_found", "Page numbers start at 1.")
    if kind == "pdf":
        return kind, _from_pdf(data, page)
    return kind, _from_picture(data, page)
