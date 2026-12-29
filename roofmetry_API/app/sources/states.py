"""The free photo sources and where they are. Written from the services' own public pages
(checked December 2026); `scripts/check_sources.py` asks the real ones.
"""

from datetime import date

from app.sources.arcgis import ArcGISPhotos, Layer
from app.sources.new_jersey import NewJerseyPhotos

KY = "https://kyraster.ky.gov/arcgis/rest/services/ImageServices"
MO = "https://stateimagery.msdis.missouri.edu/arcgis/rest/services"
VT = "https://maps.vcgi.vermont.gov/arcgis/rest/services/EGC_services"
PB = "https://gis.pbcgov.org/image/rest/services"
FL = "https://ca.dep.state.fl.us/image/rest/services/FDOT_Yearly_Aerials"

NOT_STATED = "Not stated. Ask before selling reports"


def _years(first: int, last: int) -> dict:
    return {"captured_from": date(first, 1, 1), "captured_to": date(last, 12, 31)}


KENTUCKY = ArcGISPhotos(
    name="KyFromAbove",
    area="Kentucky",
    pixel_m=0.0762,
    licence="State open data",
    attribution="KyFromAbove, Commonwealth of Kentucky",
    bounds=(-89.6, 36.4, -81.9, 39.2),
    layers=(
        Layer(
            f"{KY}/Ky_KYAPED_Phase3_3IN/ImageServer",
            **_years(2022, 2024),
            crs="EPSG:3089",
            pixel=0.25,
            dated_names=True,
        ),
        # Around Louisville the names hold no year; the service says 2019 to 2022.
        Layer(
            f"{KY}/Ky_KYAPED_Phase2_6IN/ImageServer",
            **_years(2019, 2022),
            crs="EPSG:3089",
            pixel=0.5,
            dated_names=True,
        ),
    ),
)

NEW_JERSEY = NewJerseyPhotos(
    name="NJ Office of GIS",
    area="New Jersey",
    pixel_m=0.1524,
    licence="Free, also for paid products",
    attribution="NJ Office of Information Technology, Office of GIS",
    bounds=(-75.6, 38.8, -73.8, 41.4),
)

MISSOURI = ArcGISPhotos(
    name="Missouri MSDIS",
    area="Missouri",
    pixel_m=0.15,
    licence="CC BY 4.0",
    attribution="Missouri Spatial Data Information Service (MSDIS), CC BY 4.0",
    bounds=(-95.8, 35.9, -89.0, 40.7),
    layers=(
        # One photo per place: the north was flown in 2023 and the south in 2024. The
        # service does not say which one a tile is, so the dates span both years.
        Layer(
            f"{MO}/Missouri_6inch_Statewide_2023_2024_Dynamic/ImageServer",
            **_years(2023, 2024),
            crs="EPSG:26915",
            pixel=0.15,
        ),
    ),
)

VERMONT = ArcGISPhotos(
    name="Vermont VCGI",
    area="Vermont",
    pixel_m=0.15,
    licence="Public domain, with credit",
    attribution="Vermont Center for Geographic Information (VCGI)",
    bounds=(-73.5, 42.7, -71.4, 45.1),
    layers=(
        Layer(
            f"{VT}/IMG_VCGI_CLR2021_2025_SP_NOCACHE/ImageServer",
            **_years(2021, 2025),
            crs="EPSG:32145",
            pixel=0.15,
            dated_names=True,
        ),
    ),
)

PALM_BEACH = ArcGISPhotos(
    name="Palm Beach County",
    area="Palm Beach County, Florida",
    pixel_m=0.1524,
    licence=NOT_STATED,
    attribution="Palm Beach County, Florida",
    bounds=(-80.9, 26.3, -80.0, 27.0),
    layers=(
        # The missing "o" is how the county spells it.
        Layer(
            f"{PB}/Aerialphotgraphy_2026_WebMercator/ImageServer",
            **_years(2026, 2026),
            crs="EPSG:3857",
            pixel=0.1524003048006104,
            catalog=False,
        ),
        Layer(
            f"{PB}/Aerialphotography_2025_Webmercator/ImageServer",
            **_years(2025, 2025),
            crs="EPSG:3857",
            pixel=0.1524003048006104,
            catalog=False,
        ),
    ),
)

# One service per year (none for 2014), each with some of the counties. Projection and
# pixel size are asked from each service. A year's flights start the autumn before.
FLORIDA = ArcGISPhotos(
    name="Florida DEP / FDOT",
    area="Florida, by county",
    pixel_m=0.3,
    licence=NOT_STATED,
    attribution="Florida Department of Transportation and Department of Environmental Protection",
    bounds=(-87.7, 24.4, -79.9, 31.1),
    layers=tuple(
        Layer(
            f"{FL}/Aerial_Imagery_{year}/ImageServer",
            captured_from=date(year - 1, 10, 1),
            captured_to=date(year, 12, 31),
            catalog=None,
        )
        for year in range(2021, 2006, -1)
        if year != 2014
    ),
)
