"""Are these heights metres or feet? (API-13)

Heights in feet read as metres would make every pitch 3.28 times too steep. A file that
names its height unit is believed. Otherwise the ground height is compared with the
official elevation of the place. When neither settles it, the heights are not used.
"""

FOOT_M = 0.3048
MAX_OFF_M = 5.0  # the ground beside a house may be this far from the official elevation
CLEARLY_BETTER = 3.0  # the right unit must fit this many times better than the other


def metres_per_unit(ground: float, official_m: float) -> float | None:
    """1.0 or 0.3048, or None when it cannot be told (such as close to sea level)."""
    off = {1.0: abs(ground - official_m), FOOT_M: abs(ground * FOOT_M - official_m)}
    best, other = sorted(off, key=off.get)
    if off[best] > MAX_OFF_M or off[other] < CLEARLY_BETTER * max(off[best], 0.3):
        return None
    return best
