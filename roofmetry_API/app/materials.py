"""Materials for a roof: how much one unit covers, which every company can set for itself, and
how many units a roof needs."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from app.engine import Result


class MaterialSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bundles_per_square: float = Field(default=3, gt=0, le=20)
    underlayment_sqft_per_roll: float = Field(default=1000, gt=0, le=20_000)
    cap_ft_per_bundle: float = Field(default=31, gt=0, le=1000)
    starter_ft_per_bundle: float = Field(default=105, gt=0, le=1000)
    ice_water_ft_per_roll: float = Field(default=66.7, gt=0, le=1000)
    drip_edge_ft_per_piece: float = Field(default=10, gt=0, le=100)


# --- how much to order --------------------------------------------------------------------

M_PER_FT = 0.3048
SQFT = M_PER_FT**2
LOW_PITCH = 4  # under this, underlayment is laid double


@dataclass(frozen=True)
class Material:
    key: str
    name: str
    unit: str
    amounts: tuple[int, ...]  # whole units, one per waste level


def _whole(amount: float) -> int:
    """Rounded up. A hair above a whole number is a rounding error, not another unit."""
    return math.ceil(amount - 1e-6)


def materials(
    result: Result, levels: Sequence[float], settings: MaterialSettings
) -> list[Material]:
    """An estimate for ordering. Waste changes what covers area; it does not change lengths."""
    area = (result.totals.area_m2 or 0) / SQFT
    low = sum(
        s.area_m2 or 0 for s in result.sections if s.pitch12 is not None and s.pitch12 < LOW_PITCH
    )
    low /= SQFT

    def feet(*types: str) -> float:
        known = (result.totals.lengths.get(t) for t in types)
        return sum(k.length_m for k in known if k) / M_PER_FT

    def by_area(square_feet: float, per_unit: float) -> tuple[int, ...]:
        return tuple(_whole(square_feet * (1 + level / 100) / per_unit) for level in levels)

    def by_length(length: float, per_unit: float) -> tuple[int, ...]:
        return (_whole(length / per_unit),) * len(levels)

    roll = settings.underlayment_sqft_per_roll
    rows = [
        ("shingles", "Shingles", "bundles", by_area(area, 100 / settings.bundles_per_square)),
        ("underlayment", "Underlayment", "rolls", by_area(area, roll)),
    ]
    if low > 0:
        double = by_area(area + low, roll)
        name = f"Underlayment, double under {LOW_PITCH}:12"
        rows.append(("underlayment_double", name, "rolls", double))
    border = feet("eave", "rake")
    rows += [
        (
            "cap",
            "Hip and ridge cap",
            "bundles",
            by_length(feet("ridge", "hip"), settings.cap_ft_per_bundle),
        ),
        ("starter", "Starter strip", "bundles", by_length(border, settings.starter_ft_per_bundle)),
        (
            "ice_water",
            "Ice and water barrier",
            "rolls",
            by_length(feet("eave", "valley"), settings.ice_water_ft_per_roll),
        ),
        ("drip_edge", "Drip edge", "pieces", by_length(border, settings.drip_edge_ft_per_piece)),
    ]
    return [Material(*row) for row in rows]
