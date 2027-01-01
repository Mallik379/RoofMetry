"""The free photo sources, one entry per state or county.

There is no free source at this detail for the whole country. To add a state with an
ArcGIS ImageServer: one entry here, one line in PHOTO_SOURCES and one test.
"""

from datetime import date

from app.settings import get_settings
from app.sources.arcgis import ImageServerSource, Layer, whole_years
from app.sources.base import PhotoSource
from app.sources.newjersey import NewJersey
from app.sources.tiles import TileSource

FEET_6IN = 0.1524
FEET_3IN = 0.0762
FEET_1FT = 0.3048

KENTUCKY = ImageServerSource(
    name="kyfromabove-ortho",
    area="Kentucky",
    pixel_m=FEET_3IN,
    licence="State open data",
    attribution="Commonwealth of Kentucky, KyFromAbove",
    bounds=(-89.6, 36.45, -81.9, 39.2),
    root="https://kyraster.ky.gov/arcgis/rest/services/ImageServices",
    layers=(
        # The two statewide rounds name each tile with its year.
        Layer("Ky_KYAPED_Phase3_3IN", "EPSG:3089", FEET_3IN, "KyFromAbove", infrared=True),
        Layer("Ky_KYAPED_Phase2_6IN", "EPSG:3089", FEET_6IN, "KyFromAbove", infrared=True),
        Layer("Ky_KYAPED_2014_1FT", "EPSG:3089", FEET_1FT, "KyFromAbove", whole_years(2014), True),
        Layer("Ky_KYAPED_2013_1FT", "EPSG:3089", FEET_1FT, "KyFromAbove", whole_years(2013), True),
        Layer("Ky_KYAPED_2012_1FT", "EPSG:3089", FEET_1FT, "KyFromAbove", whole_years(2012), True),
    ),
)

MISSOURI = ImageServerSource(
    name="missouri-msdis-ortho",
    area="Missouri",
    pixel_m=0.15,
    licence="CC BY 4.0",
    attribution="Missouri Spatial Data Information Service (MSDIS), CC BY 4.0",
    bounds=(-95.8, 35.95, -89.05, 40.65),
    root="https://stateimagery.msdis.missouri.edu/arcgis/rest/services",
    layers=(
        # North flown in 2023, south in 2024; the service does not say which a tile is.
        Layer(
            "Missouri_6inch_Statewide_2023_2024_Dynamic",
            "EPSG:26915",
            0.15,
            "Missouri",
            whole_years(2023, 2024),
            infrared=True,
        ),
    ),
)

VERMONT = ImageServerSource(
    name="vermont-vcgi-ortho",
    area="Vermont",
    pixel_m=0.15,
    licence="Public domain, with credit",
    attribution="Vermont Center for Geographic Information (VCGI)",
    bounds=(-73.5, 42.7, -71.4, 45.05),
    root="https://maps.vcgi.vermont.gov/arcgis/rest/services/EGC_services",
    layers=(
        Layer("IMG_VCGI_CLR2021_2025_SP_NOCACHE", "EPSG:32145", 0.30, "Vermont", infrared=True),
        Layer("IMG_VCGI_CLR2016_2020_SP_NOCACHE", "EPSG:32145", 0.30, "Vermont", infrared=True),
    ),
)


def _palm_beach(path: str, first: date, last: date) -> Layer:
    infrared = "2024" in path  # the only year published with its fourth band
    return Layer(path, "EPSG:3857", FEET_6IN, "Palm Beach County", (first, last), infrared)


PALM_BEACH = ImageServerSource(
    name="palm-beach-county-ortho",
    area="Palm Beach County, Florida",
    pixel_m=FEET_6IN,
    licence="Not stated. Ask the county before selling reports",
    attribution="Palm Beach County GIS",
    bounds=(-80.9, 26.3, -79.98, 26.99),
    root="https://gis.pbcgov.org/image/rest/services",
    layers=(
        # The county spells the 2026 layer this way. Its descriptions give the days.
        _palm_beach("Aerialphotgraphy_2026_WebMercator", date(2025, 12, 25), date(2026, 1, 27)),
        _palm_beach("Aerialphotography_2025_Webmercator", date(2025, 1, 4), date(2025, 1, 27)),
        *(
            _palm_beach(f"Aerialphotography_{name}", *whole_years(year))
            for year, name in (
                (2024, "2024_WebMercator"),
                (2023, "2023"),
                (2022, "2022_WebMercator"),
                (2021, "2021_WebMercator"),
                (2020, "2020_WebMercator"),
                (2019, "2019_WebMercator"),
                (2017, "2017_WebMercator"),
            )
        ),
    ),
)

# Written from the published descriptions of the services: the state's server was out of
# order while this was built (2026-12-29). Check it with scripts/check_photos.py.
FLORIDA = ImageServerSource(
    name="florida-fdot-ortho",
    area="Florida, some counties each year",
    pixel_m=FEET_6IN,
    licence="Not stated. Ask the state before selling reports",
    attribution="Florida Department of Transportation, Florida DEP",
    bounds=(-87.65, 24.4, -79.95, 31.05),
    root="https://ca.dep.state.fl.us/arcgis/rest/services/Imagery",
    layers=tuple(
        # A season runs from October to June.
        Layer(
            f"Aerial_Imagery_{year}",
            "EPSG:3857",
            FEET_1FT if year < 2017 else FEET_6IN,
            "Florida",
            (date(year - 1, 10, 1), date(year, 6, 30)),
        )
        for year in (2020, 2019, 2018, 2017, 2015, 2013, 2011, 2008)
    ),
)

# Off unless ALACHUA_PHOTOS is set: the county does not say whether its photo may be used in
# reports that are sold, and it has switched off the download of whole areas.
ALACHUA = TileSource(
    name="alachua-county-ortho",
    area="Alachua County, Florida",
    pixel_m=0.13,
    licence="Not stated. Only for tests until the county agrees",
    attribution="Alachua County Property Appraiser",
    bounds=(-82.68, 29.40, -82.03, 29.95),
    url="https://tiles.arcgis.com/tiles/cNo3jpluyt69V8Ek/arcgis/rest/services/Aerial_2020/MapServer",
    label="Alachua County 2020",
    # The day is not published. The trees are bare, and it was online on 12 August 2020.
    taken=(date(2019, 10, 1), date(2020, 8, 12)),
)

# Covers the whole country, but it is coarse and does not say when a photo was taken. So it
# is not in the list below. It is the last choice, when no source there has a photo or answers:
# it helps to pick the building, and is good enough for a rough estimate. Any other
# photo comes before it.
ROUGH_PHOTOS = ImageServerSource(
    name="usgs-naip-plus",
    area="the United States",
    pixel_m=0.30,  # in some states; 0.60 or coarser in others
    licence="Public domain",
    attribution="USGS The National Map",
    bounds=(-125.0, 24.4, -66.9, 49.5),
    root="https://imagery.nationalmap.gov/arcgis/rest/services",
    find_detail=True,
    # The years are never shown or stored.
    layers=(Layer("USGSNAIPPlus", "EPSG:3857", 0.30, "National", whole_years(2010, 2026)),),
)

PHOTO_SOURCES: list[PhotoSource] = [
    KENTUCKY,
    NewJersey(),
    MISSOURI,
    VERMONT,
    PALM_BEACH,
    FLORIDA,
]


def photo_sources() -> list[PhotoSource]:
    """The sources in use: the list above, and those that are switched on in the settings."""
    return [*PHOTO_SOURCES, *([ALACHUA] if get_settings().ALACHUA_PHOTOS else [])]
