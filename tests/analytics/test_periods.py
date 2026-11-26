"""Date ranges and their comparison periods (app/analytics/periods.py)."""
from datetime import date

import pytest

from app.analytics.periods import PeriodError, get_period

TODAY = date(2026, 11, 26)          # a Thursday


@pytest.mark.parametrize("key, start, days", [
    ("today", date(2026, 11, 26), 1),
    ("7d",    date(2026, 11, 20), 7),
    ("30d",   date(2026, 10, 28), 30),
    ("mtd",   date(2026, 11, 1), 26),
    ("qtd",   date(2026, 10, 1), 57),
    ("ytd",   date(2026, 1, 1), 330),
])
def test_ranges_end_today_and_include_it(key, start, days):
    p = get_period(key, TODAY)
    assert (p.start, p.end, p.days) == (start, TODAY, days)


@pytest.mark.parametrize("month, quarter_start", [(1, 1), (3, 1), (4, 4), (6, 4), (7, 7), (12, 10)])
def test_quarter_starts(month, quarter_start):
    assert get_period("qtd", date(2026, month, 15)).start == date(2026, quarter_start, 1)


def test_previous_period_has_the_same_length_and_ends_the_day_before():
    mtd = get_period("mtd", TODAY).previous()                  # 26 days before 1 Nov
    assert (mtd.start, mtd.end, mtd.days) == (date(2026, 10, 6), date(2026, 10, 31), 26)
    week = get_period("7d", TODAY).previous()
    assert (week.start, week.end) == (date(2026, 11, 13), date(2026, 11, 19))


def test_previous_period_crosses_a_year_end():
    p = get_period("ytd", date(2026, 1, 10)).previous()
    assert (p.start, p.end) == (date(2025, 12, 22), date(2025, 12, 31))


def test_custom_range():
    p = get_period("custom", TODAY, date(2026, 6, 1), date(2026, 10, 31))
    assert (p.days, p.label) == (153, "01 Jun 2026 – 31 Oct 2026")


@pytest.mark.parametrize("start, end, message", [
    (None, date(2026, 1, 1), "Choose a start and an end"),
    (date(2026, 2, 1), date(2026, 1, 1), "on or before"),
    (date(2023, 1, 1), date(2026, 1, 1), "two years or less"),
])
def test_bad_custom_ranges(start, end, message):
    with pytest.raises(PeriodError, match=message):
        get_period("custom", TODAY, start, end)


def test_unknown_choice():
    with pytest.raises(PeriodError):
        get_period("forever", TODAY)


def test_dates_lists_every_day():
    assert get_period("7d", TODAY).dates()[0] == date(2026, 11, 20)
    assert len(get_period("30d", TODAY).dates()) == 30
