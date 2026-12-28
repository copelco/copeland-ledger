import calendar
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


def predict_boundaries(last_assertion: dt.date, anchor: int, max_date: dt.date) -> list[dt.date]:
    """Predict the next statement boundaries from an anchor day of month.

    Yields the anchor day (clamped to the month length) of each month after
    ``last_assertion``'s month, up to and including ``max_date``.
    """
    boundaries: list[dt.date] = []
    year, month = last_assertion.year, last_assertion.month
    while True:
        month += 1
        if month > 12:
            month, year = 1, year + 1
        days_in_month = calendar.monthrange(year, month)[1]
        boundary = dt.date(year, month, min(anchor, days_in_month))
        if boundary > max_date:
            break
        boundaries.append(boundary)
    return boundaries
