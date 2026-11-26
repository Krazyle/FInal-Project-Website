"""
Losses (app/analytics/losses.py) on hand-made bookings at Alpha.
Period: month to date, 1–26 Nov 2026. Every booking starts at 6 PM.

  id  date    status      cause                   cancelled at        notice   refund  total
  L1   2 Nov  completed
  L2   3 Nov  no-show
  L3   4 Nov  cancelled   customer                1 Nov 6 PM          3 days   100%    ₱500
  L4   5 Nov  cancelled   customer                5 Nov 10 AM (late)  8 h      50%     ₱1,000
  L5   6 Nov  cancelled   staff for the customer  6 Nov 8 AM (late)   10 h     100%*   ₱500
  L6   7 Nov  cancelled   business "Heavy rain"   7 Nov 5 PM          1 h      100%    ₱500
  L7   8 Nov  cancelled   business "Heavy rain"   10 Oct 6 PM         29 days  100%    ₱500
  L8   9 Nov  completed
  L9  20 Nov  completed
  (* a manager raised L5 from the 50% rule to 100%: "late" uses times, not the %)

  scheduled 9, cancelled 5 (rate 5/9): customer 2, for the customer 1, business 2
  late 2 of the 3 customer-side cancellations; refunded ₱2,500, kept ₱500
  no-shows 1 of 4 played (25%), 1 hour
"""
from datetime import date

import pytest

from app.analytics import losses
from app.analytics.periods import get_period
from conftest import add_booking

MTD = get_period("mtd", date(2026, 11, 26))
ANA, BEN, DESK, MGR = 2, 3, 6, 7


@pytest.fixture
def data(db):
    add_booking(db, ANA, 1, "2026-11-02", 18, 19, "completed")
    add_booking(db, BEN, 1, "2026-11-03", 18, 19, "no_show")
    add_booking(db, ANA, 1, "2026-11-04", 18, 19, "cancelled", cancelled_at="2026-11-01 18:00:00")
    add_booking(db, BEN, 1, "2026-11-05", 18, 20, "cancelled", total=100000, refund_percent=50,
                cancelled_at="2026-11-05 10:00:00")
    add_booking(db, ANA, 1, "2026-11-06", 18, 19, "cancelled", cancelled_at="2026-11-06 08:00:00",
                cancelled_by=MGR, cancel_source="staff_for_customer", cancel_reason="Family emergency")
    add_booking(db, BEN, 1, "2026-11-07", 18, 19, "cancelled", cancelled_at="2026-11-07 17:00:00",
                cancelled_by=DESK, cancel_source="business", cancel_reason="Heavy rain")
    add_booking(db, ANA, 1, "2026-11-08", 18, 19, "cancelled", cancelled_at="2026-10-10 18:00:00",
                cancelled_by=MGR, cancel_source="business", cancel_reason="Heavy rain")
    add_booking(db, BEN, 1, "2026-11-09", 18, 19, "completed")
    add_booking(db, ANA, 2, "2026-11-20", 18, 19, "completed")
    return db


def test_summary(data):
    s = losses.summary(data, MTD)
    assert (s["scheduled_bookings"], s["cancelled_bookings"]) == (9, 5)
    assert s["cancellation_rate"] == pytest.approx(5 / 9)
    assert (s["customer_cancellations"], s["staff_for_customer_cancellations"],
            s["business_cancellations"]) == (2, 1, 2)
    assert (s["late_cancellations"], s["late_cancellation_rate"]) == (2, pytest.approx(2 / 3))
    assert (s["refunded_cents"], s["kept_from_cancellations_cents"]) == (250000, 50000)
    assert (s["no_shows"], s["no_show_rate"], s["no_show_hours"]) == (1, 0.25, 1)


def test_by_source(data):
    assert [(r["source"], r["cancellations"], r["refunded_cents"], r["avg_refund_percent"])
            for r in losses.by_source(data, MTD)] == [
        ("customer", 2, 100000, 75.0),
        ("staff_for_customer", 1, 50000, 100.0),
        ("business", 2, 100000, 100.0),
    ]


def test_business_reasons(data):
    assert losses.business_reasons(data, MTD) == [
        {"reason": "Heavy rain", "cancellations": 2, "refunded_cents": 100000}]


def test_notice_buckets(data):
    assert [(b["label"], b["cancellations"]) for b in losses.notice(data, MTD)] == [
        ("Under 24 hours", 3), ("1–2 days", 0), ("3–7 days", 1), ("8+ days", 1)]


def test_over_time_by_week(data):
    weeks = {w["bucket"]: w for w in losses.over_time(data, MTD, group="week")}
    first = weeks["2026-11-02"]                      # 2–8 Nov: L1–L7
    assert (first["scheduled_bookings"], first["cancelled_bookings"], first["no_shows"]) == (7, 5, 1)
    assert first["no_show_rate"] == 0.5              # 1 of the 2 played that week
    assert weeks["2026-11-23"]["cancellation_rate"] is None


def test_one_location(data):
    assert losses.summary(data, MTD, location_id=2)["scheduled_bookings"] == 0


def test_empty_period(db):
    s = losses.summary(db, MTD)
    assert (s["cancelled_bookings"], s["cancellation_rate"], s["no_show_rate"]) == (0, None, None)
