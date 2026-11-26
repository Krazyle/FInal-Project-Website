"""
Revenue (app/analytics/revenue.py) on a small hand-made set of bookings,
so every expected number can be checked by hand.

"Today" is Thu 26 Nov 2026. Month to date = 1–26 Nov; it's compared with
6–31 Oct (the previous 26 days).

  id  court                  date    status              total   counts as
  b1  Alpha Tennis 1         2 Nov   completed (2h)      ₱1,000  ₱1,000
  b2  Alpha Tennis 1        10 Nov   no-show             ₱500    ₱500   (paid; court sat empty)
  b3  Alpha Tennis 1        12 Nov   cancelled, 50% back ₱1,000  ₱500   (kept half)
  b4  Alpha Tennis 1        13 Nov   cancelled, 100% back ₱500   ₱0
  b5  Alpha Tennis 1        27 Nov   confirmed           ₱500    ₱0     (not played yet)
  b6  Alpha Tennis 1        20 Oct   completed           ₱1,900  (previous period)
  b7  Alpha Pickleball 1    20 Nov   completed, coupon   ₱400    ₱400   (₱100 discount)
  b8  Bravo Pickleball 1    21 Nov   completed           ₱450    ₱450
                                                         MTD total ₱2,850
"""
from datetime import date

import pytest

from app.analytics import revenue
from app.analytics.periods import get_period
from conftest import add_booking, add_coupon

TODAY = date(2026, 11, 26)
ANA, BEN = 2, 3


@pytest.fixture
def data(db):
    coupon = add_coupon(db, "TEST100", "fixed", 10000)
    add_booking(db, ANA, 1, "2026-11-02", 18, 20, "completed", total=100000)
    add_booking(db, BEN, 1, "2026-11-10", 18, 19, "no_show", total=50000)
    add_booking(db, ANA, 1, "2026-11-12", 18, 20, "cancelled", total=100000, refund_percent=50)
    add_booking(db, BEN, 1, "2026-11-13", 18, 19, "cancelled", total=50000, refund_percent=100)
    add_booking(db, ANA, 1, "2026-11-27", 18, 19, "confirmed", total=50000)
    add_booking(db, BEN, 1, "2026-10-20", 18, 20, "completed", total=190000)
    add_booking(db, ANA, 2, "2026-11-20", 18, 19, "completed", total=40000, discount=10000,
                coupon_id=coupon)
    add_booking(db, BEN, 4, "2026-11-21", 18, 19, "completed", total=45000)
    return db


MTD = get_period("mtd", TODAY)


def test_summary_follows_the_revenue_rule(data):
    s = revenue.summary(data, MTD)
    assert s == {
        "revenue_cents": 285000,
        "played_bookings": 4,                 # b1, b2, b7, b8
        "hours_sold": 5,                      # 2 + 1 + 1 + 1
        "avg_booking_cents": 58750,           # (1000 + 500 + 400 + 450) / 4 pesos
        "discount_cents": 10000,
        "cancellation_kept_cents": 50000,     # half of b3
    }


def test_one_location_and_locations_add_up_to_the_total(data):
    alpha = revenue.summary(data, MTD, location_id=1)["revenue_cents"]
    bravo = revenue.summary(data, MTD, location_id=2)["revenue_cents"]
    assert (alpha, bravo) == (240000, 45000)
    assert alpha + bravo == revenue.summary(data, MTD)["revenue_cents"]      # reconciliation


def test_compare_with_previous_period(data):
    c = revenue.compare(data, MTD)
    assert c["revenue_cents"] == {"current": 285000, "previous": 190000, "change_pct": 50.0}
    assert c["discount_cents"]["change_pct"] is None          # nothing to compare with


def test_by_day_fills_empty_days(data):
    days = revenue.over_time(data, get_period("7d", TODAY), group="day")   # 20–26 Nov
    assert [d["bucket"] for d in days][:2] == ["2026-11-20", "2026-11-21"] and len(days) == 7
    assert (days[0]["pickleball_cents"], days[1]["pickleball_cents"]) == (40000, 45000)
    assert sum(d["revenue_cents"] for d in days[2:]) == 0


def test_by_week_starts_on_monday_and_adds_up(data):
    weeks = revenue.over_time(data, MTD, group="week")
    assert [(w["bucket"], w["revenue_cents"]) for w in weeks] == [
        ("2026-10-26", 0),            # the week holding Sunday 1 Nov
        ("2026-11-02", 100000),
        ("2026-11-09", 100000),       # b2 ₱500 + half of b3 ₱500
        ("2026-11-16", 85000),
        ("2026-11-23", 0),
    ]
    assert sum(w["revenue_cents"] for w in weeks) == 285000                # reconciliation


def test_by_month(data):
    months = revenue.over_time(data, get_period("qtd", TODAY), group="month")
    assert [(m["bucket"], m["revenue_cents"]) for m in months] == [
        ("2026-10-01", 190000), ("2026-11-01", 285000)]


def test_bad_grouping(data):
    with pytest.raises(ValueError):
        revenue.over_time(data, MTD, group="hour")


def test_by_court_lists_every_court_highest_first(data):
    courts = revenue.by_court(data, MTD)
    assert [(c["court_id"], c["revenue_cents"]) for c in courts] == [(1, 200000), (4, 45000),
                                                                      (2, 40000), (3, 0)]
    assert [c["court_id"] for c in revenue.by_court(data, MTD, location_id=2)] == [4]


def test_by_sport(data):
    assert revenue.by_sport(data, MTD) == {
        "tennis": {"revenue_cents": 200000, "played_bookings": 2},
        "pickleball": {"revenue_cents": 85000, "played_bookings": 2},
    }


def test_empty_period_is_all_zeros(db):
    s = revenue.summary(db, MTD)
    assert s["revenue_cents"] == s["avg_booking_cents"] == 0
