import calendar
import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from beancount.core import data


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


@dataclass
class Period:
    """A statement period: entries plus the dates that bound it.

    start is the first day of the period, or None for a closed group whose
    opening assertion is not in the input list. closing is the date of the
    balance assertion that closes the period, or None for an open group.
    """

    start: dt.date | None
    entries: list[data.Transaction]
    closing: dt.date | None


def split_by_period(
    entries: Sequence[data.Transaction],
    last_assertion: dt.date,
    boundaries: list[dt.date],
) -> list[Period]:
    """Split entries into statement periods at the given boundaries.

    Entries dated before last_assertion form the single closed period it
    closes. Entries dated on or after it form open groups: an entry starts
    (or joins) a group at the last predicted boundary not after its date;
    an entry strictly past the last predicted boundary stays in the current
    open group starting at last_assertion. Periods are returned in date
    order, empty ones dropped, entries kept in input order.
    """
    closed: list[data.Transaction] = []
    open_entries: list[tuple[dt.date, data.Transaction]] = []
    for entry in entries:
        if entry.date < last_assertion:
            closed.append(entry)
        else:
            open_entries.append((entry.date, entry))

    def open_start(d: dt.date) -> dt.date:
        last_boundary = None
        for boundary in boundaries:
            if boundary <= d:
                last_boundary = boundary
            else:
                break
        if last_boundary is None:
            return last_assertion
        if last_boundary == boundaries[-1] and d > last_boundary:
            return last_assertion
        return last_boundary

    groups: dict[dt.date, list[data.Transaction]] = {}
    order: list[dt.date] = []
    for date, entry in open_entries:
        start = open_start(date)
        if start not in groups:
            groups[start] = []
            order.append(start)
        groups[start].append(entry)

    periods: list[Period] = []
    if closed:
        periods.append(Period(start=None, entries=closed, closing=last_assertion))
    for start in sorted(order):
        periods.append(Period(start=start, entries=groups[start], closing=None))
    return periods
