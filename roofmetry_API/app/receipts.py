"""Receipts for what companies pay the platform: a running number and a PDF."""

import io
from dataclasses import dataclass
from datetime import date

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy.orm import Session

from app.fonts import BOLD, NORMAL, plain
from app.models import Payment, receipt_numbers
from app.reports.roof import SOFT, day

# How many digits after the point. All others have two.
NO_DECIMALS = {
    "BIF",
    "CLP",
    "DJF",
    "GNF",
    "ISK",
    "JPY",
    "KMF",
    "KRW",
    "MGA",
    "PYG",
    "RWF",
    "UGX",
    "VND",
    "VUV",
    "XAF",
    "XOF",
    "XPF",
}
THREE_DECIMALS = {"BHD", "IQD", "JOD", "KWD", "OMR", "TND"}


def money(currency: str, amount_minor: int) -> str:
    places = 0 if currency in NO_DECIMALS else 3 if currency in THREE_DECIMALS else 2
    whole, rest = divmod(abs(amount_minor), 10**places)
    sign = "-" if amount_minor < 0 else ""
    return f"{currency} {sign}{whole:,}" + (f".{rest:0{places}d}" if places else "")


def give_number(db: Session, payment: Payment) -> None:
    """When the money has arrived. A payment keeps its number for ever."""
    if payment.receipt_no is None:
        payment.receipt_no = db.execute(receipt_numbers.next_value()).scalar_one()


INK = HexColor("#1b1d1a")


@dataclass(frozen=True)
class Receipt:
    product_name: str
    seller: str  # lines separated by |
    buyer: str
    number: int
    paid_on: date
    what: str
    currency: str
    amount_minor: int
    provider: str
    provider_ref: str
    refunded: bool = False


def receipt_pdf(r: Receipt) -> bytes:
    out = io.BytesIO()
    page = Canvas(out, pagesize=A4, invariant=1)
    page.setTitle(plain(f"Receipt {r.number}"))
    width, height = A4
    left, right, y = 56, width - 56, height - 80

    def line(text: str, x=left, size=11, font=NORMAL, colour=INK, side="left"):
        page.setFont(font, size)
        page.setFillColor(colour)
        (page.drawRightString if side == "right" else page.drawString)(x, y, plain(text))

    line(r.product_name, size=20, font=BOLD)
    line(f"Receipt {r.number}", x=right, size=14, font=BOLD, side="right")
    for part in (p.strip() for p in r.seller.split("|")):
        if part:
            y -= 16
            line(part, colour=SOFT)
    y -= 44
    line("Paid by", colour=SOFT)
    line("Paid on", x=right, colour=SOFT, side="right")
    y -= 18
    line(day(r.paid_on), x=right, side="right")
    for part in simpleSplit(plain(r.buyer), BOLD, 12, 330):
        line(part, size=12, font=BOLD)
        y -= 16
    y -= 30
    page.setStrokeColor(HexColor("#bfc7d1"))
    page.line(left, y + 18, right, y + 18)
    line(r.what)
    line(money(r.currency, r.amount_minor), x=right, side="right")
    y -= 14
    page.line(left, y, right, y)
    y -= 24
    line("Total", font=BOLD, size=13)
    line(money(r.currency, r.amount_minor), x=right, font=BOLD, size=13, side="right")
    if r.refunded:
        y -= 26
        line("This payment was refunded.", font=BOLD, colour=HexColor("#a03000"))
    y -= 40
    line(f"Paid through {r.provider.title()}, reference {r.provider_ref}", size=9, colour=SOFT)
    page.save()
    return out.getvalue()
