import datetime as dt
from collections.abc import Sequence


def anchor_day(assertion_dates: Sequence[dt.date]) -> int | None:
    """Estimate the statement-cycle anchor day of month from assertion history.

    Returns the median day of month of the last six ascending-sorted
    assertion dates, or None when the history holds fewer than three dates.
    """
    if len(assertion_dates) < 3:
        return None
    days = sorted(d.day for d in assertion_dates)[-6:]
    mid = len(days) // 2
    if len(days) % 2 == 1:
        return days[mid]
    return (days[mid - 1] + days[mid]) // 2
