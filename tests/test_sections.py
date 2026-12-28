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


def test_predict_boundaries_basic():
    result = sections.predict_boundaries(dt.date(2026, 10, 6), 6, dt.date(2026, 12, 28))
    assert result == [dt.date(2026, 11, 6), dt.date(2026, 12, 6)]


def test_predict_boundaries_clamps_to_month_length():
    result = sections.predict_boundaries(dt.date(2026, 12, 31), 31, dt.date(2027, 3, 31))
    assert result == [dt.date(2027, 1, 31), dt.date(2027, 2, 28), dt.date(2027, 3, 31)]


def test_predict_boundaries_crosses_year():
    result = sections.predict_boundaries(dt.date(2026, 12, 6), 6, dt.date(2027, 1, 15))
    assert result == [dt.date(2027, 1, 6)]
