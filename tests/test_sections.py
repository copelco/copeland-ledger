import datetime as dt
from decimal import Decimal

from beancount.core import data

from copeland_ledger import sections


def test_anchor_day_none_below_minimum():
    assert sections.anchor_day([dt.date(2026, 9, 27)]) is None


def test_anchor_day_stable_cycle():
    dates = [dt.date(2026, m, 6) for m in range(5, 11)]
    assert sections.anchor_day(dates) == 6


def test_anchor_day_drifting_cycle_uses_median():
    dates = [dt.date(2026, m, d) for m, d in [(4, 25), (5, 27), (6, 25), (7, 24), (8, 27), (9, 27)]]
    assert sections.anchor_day(dates) == 26


def test_predict_boundaries_basic():
    result = sections.predict_boundaries(dt.date(2026, 10, 6), 6, dt.date(2026, 12, 28))
    assert result == [dt.date(2026, 11, 6), dt.date(2026, 12, 6)]


def test_predict_boundaries_clamps_to_month_length():
    result = sections.predict_boundaries(dt.date(2026, 12, 31), 31, dt.date(2027, 3, 31))
    assert result == [dt.date(2027, 1, 31), dt.date(2027, 2, 28), dt.date(2027, 3, 31)]


def test_predict_boundaries_crosses_year():
    result = sections.predict_boundaries(dt.date(2026, 12, 6), 6, dt.date(2027, 1, 15))
    assert result == [dt.date(2027, 1, 6)]


# --- split_by_period ---


def txn(date, amount):
    posting = data.Posting(
        account="Assets:Test:Checking",
        units=data.Amount(Decimal(str(amount)), "USD"),
        cost=None,
        price=None,
        flag=None,
        meta={},
    )
    return data.Transaction(
        meta={},
        date=date,
        flag="*",
        payee="",
        narration="",
        tags=frozenset(),
        links=frozenset(),
        postings=[posting],
    )


def test_split_open_groups():
    entries = [txn(dt.date(2026, d, 6), 1) for d in (10, 11, 12)]
    periods = sections.split_by_period(
        entries, dt.date(2026, 10, 6), [dt.date(2026, 11, 6), dt.date(2026, 12, 6)]
    )
    assert [p.start for p in periods] == [
        dt.date(2026, 10, 6),
        dt.date(2026, 11, 6),
        dt.date(2026, 12, 6),
    ]
    assert all(p.closing is None for p in periods)


def test_split_entry_on_last_assertion_is_open():
    entries = [txn(dt.date(2026, 10, 6), 1)]
    periods = sections.split_by_period(entries, dt.date(2026, 10, 6), [dt.date(2026, 11, 6)])
    assert len(periods) == 1
    assert periods[0].start == dt.date(2026, 10, 6)
    assert periods[0].closing is None


def test_split_entry_before_last_assertion_is_closed():
    entries = [txn(dt.date(2026, 10, 5), 1)]
    periods = sections.split_by_period(entries, dt.date(2026, 10, 6), [dt.date(2026, 11, 6)])
    assert len(periods) == 1
    assert periods[0].closing == dt.date(2026, 10, 6)
    assert periods[0].start is None


def test_split_end_of_month_entry():
    entries = [txn(dt.date(2026, 10, 31), 1)]
    periods = sections.split_by_period(entries, dt.date(2026, 9, 29), [dt.date(2026, 10, 29)])
    assert len(periods) == 1
    assert periods[0].start == dt.date(2026, 9, 29)
    assert periods[0].entries[0].date == dt.date(2026, 10, 31)
