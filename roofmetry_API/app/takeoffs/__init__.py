"""Products beside the roof: gutters, fascia, siding and commercial roofs (API-20 to 22).

    calculate(product, roof, options) -> TakeoffResult

Every product is worked out from one confirmed roof, so all of them use the same borders.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from app.takeoffs.commercial import CommercialOptions, commercial_takeoff
from app.takeoffs.common import Options, Roof, TakeoffIssue, TakeoffResult
from app.takeoffs.fascia import FasciaOptions, fascia_takeoff
from app.takeoffs.gutters import GutterOptions, gutter_takeoff
from app.takeoffs.siding import SidingOptions, siding_takeoff

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Product:
    title: str  # on the report
    options: type[Options]
    work: Callable[[Roof, Options], TakeoffResult]


PRODUCTS = {
    "gutter": Product("Gutter report", GutterOptions, gutter_takeoff),
    "fascia": Product("Fascia report", FasciaOptions, fascia_takeoff),
    "commercial": Product("Commercial roof report", CommercialOptions, commercial_takeoff),
    "siding": Product("Siding report", SidingOptions, siding_takeoff),
}


def calculate(product: str, roof: Roof, options: Options) -> TakeoffResult:
    try:
        return PRODUCTS[product].work(roof, options)
    except Exception:  # odd geometry: confirming the roof must still work
        log.exception("the takeoff %s failed", product)
        message = "This could not be calculated for the shape of this roof."
        issue = TakeoffIssue(level="blocker", code="cannot_calculate", message=message)
        return TakeoffResult(issues=[issue])


__all__ = ["PRODUCTS", "Product", "Roof", "TakeoffResult", "calculate"]
