import datetime as dt

from copeland_ledger import sections


def test_anchor_day_none_below_minimum():
    assert sections.anchor_day([dt.date(2026, 9, 27)]) is None


def test_anchor_day_stable_cycle():
    dates = [dt.date(2026, m, 6) for m in range(5, 11)]
    assert sections.anchor_day(dates) == 6


def test_anchor_day_drifting_cycle_uses_median():
    dates = [dt.date(2026, m, d) for m, d in [(4, 25), (5, 27), (6, 25), (7, 24), (8, 27), (9, 27)]]
    assert sections.anchor_day(dates) == 26
