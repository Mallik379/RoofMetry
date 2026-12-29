"""When a laser point was measured (API-13).

Laser files hold one of two clocks: seconds since 1980 less one billion ("adjusted
standard time"), or only seconds since the last Sunday, which says nothing about the date.
"""

from datetime import UTC, date, datetime, timedelta

import numpy as np

GPS_START = datetime(1980, 1, 6, tzinfo=UTC)
WEEK_S = 604_800
FIRST_SURVEY = date(1999, 1, 1)


def flown(times: np.ndarray, today: date) -> tuple[date, date] | None:
    """First and last day of the flight over this place, or None when the times do not say."""
    times = np.asarray(times, dtype=float)
    times = times[np.isfinite(times)]
    if len(times) == 0 or np.mean((times >= 0) & (times <= WEEK_S)) > 0.5:
        return None
    low, high = np.percentile(times, [1, 99])  # a few points may have a broken time
    days = []
    for seconds in (low, high):
        seconds = float(seconds) if seconds > 1e9 else float(seconds) + 1e9
        if not 0 < seconds < 4e9:
            return None
        days.append((GPS_START + timedelta(seconds=seconds)).date())
    if days[0] < FIRST_SURVEY or days[1] > today:
        return None
    return days[0], days[1]
