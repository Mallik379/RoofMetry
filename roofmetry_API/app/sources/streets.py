"""Comparing street names that are written differently, such as "East Short Street" and
"E SHORT ST"."""

import re

DIRECTIONS = {
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
}  # fmt: skip

# The usual postal short forms (USPS Publication 28), with common variants.
_TYPES = {
    "ALLEY": "ALY", "AVENUE": "AVE", "AV": "AVE", "BEND": "BND", "BOULEVARD": "BLVD",
    "BRANCH": "BR", "BRIDGE": "BRG", "BYPASS": "BYP", "CIRCLE": "CIR", "CIRCLES": "CIRS",
    "COMMONS": "CMNS", "COURT": "CT", "COURTS": "CTS", "COVE": "CV", "CREEK": "CRK",
    "CRESCENT": "CRES", "CROSSING": "XING", "DRIVE": "DR", "ESTATES": "ESTS",
    "EXPRESSWAY": "EXPY", "EXTENSION": "EXT", "FERRY": "FRY", "FORK": "FRK", "FORT": "FT",
    "FREEWAY": "FWY", "GARDENS": "GDNS", "GLEN": "GLN", "GREEN": "GRN", "GROVE": "GRV",
    "HEIGHTS": "HTS", "HIGHWAY": "HWY", "HILL": "HL", "HILLS": "HLS", "HOLLOW": "HOLW",
    "ISLAND": "IS", "JUNCTION": "JCT", "KNOLL": "KNL", "LAKE": "LK", "LANDING": "LNDG",
    "LANE": "LN", "MANOR": "MNR", "MEADOWS": "MDWS", "MILL": "ML", "MOUNT": "MT",
    "MOUNTAIN": "MTN", "PARKWAY": "PKWY", "PIKE": "PIKE", "PLACE": "PL", "PLAZA": "PLZ",
    "POINT": "PT", "RIDGE": "RDG", "ROAD": "RD", "ROUTE": "RTE", "RT": "RTE",
    "SAINT": "ST", "SPRING": "SPG", "SPRINGS": "SPGS", "SQUARE": "SQ", "STATION": "STA",
    "STREET": "ST", "TERRACE": "TER", "TRACE": "TRCE", "TRAIL": "TRL", "TURNPIKE": "TPKE",
    "VALLEY": "VLY", "VIEW": "VW", "VILLAGE": "VLG", "VISTA": "VIS",
}  # fmt: skip
_SHORT = DIRECTIONS | _TYPES


def street_key(street: str | None) -> str:
    """The same key for every way of writing one street."""
    words = re.sub(r"[^\w\s]", "", (street or "").replace("-", " ").upper()).split()
    return " ".join(_SHORT.get(w, w) for w in words)


def number_key(number: str | None) -> str:
    return re.sub(r"\s", "", number or "").upper().lstrip("0")
