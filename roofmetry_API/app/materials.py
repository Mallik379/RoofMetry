"""How much one unit of a material covers. Every company can set its own values."""

from pydantic import BaseModel, ConfigDict, Field


class MaterialSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bundles_per_square: float = Field(default=3, gt=0, le=20)
    underlayment_sqft_per_roll: float = Field(default=1000, gt=0, le=20_000)
    cap_ft_per_bundle: float = Field(default=31, gt=0, le=1000)
    starter_ft_per_bundle: float = Field(default=105, gt=0, le=1000)
    ice_water_ft_per_roll: float = Field(default=66.7, gt=0, le=1000)
    drip_edge_ft_per_piece: float = Field(default=10, gt=0, le=100)
