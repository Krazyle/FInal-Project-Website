"""
Promotions (app/analytics/promotions.py). Period: month to date, 1–26 Nov 2026.

Coupons (booking dates):
  P0  Ana   20 Oct  Alpha  completed                      (Ana's history: she isn't new)
  P1  Cara   3 Nov  Alpha  completed  WELCOME  −₱100  ₱400  Cara's first ever -> new
  P2  Ana    4 Nov  Alpha  completed  WELCOME  −₱100  ₱400
  P3  Ben    5 Nov  Bravo  cancelled  WELCOME                (cancelled: not a use)
  P4  Ben    6 Nov  Alpha  completed  ALPHA20  −₱100  ₱400  Ben's first played -> new
  P5  Ana    7 Nov  Alpha  completed  (none)          ₱500
  WELCOME: 2 uses, ₱200 off, ₱800 revenue, 1 new.  ALPHA20: 1 use, ₱100, ₱400, 1 new.

Credits (dated when given or spent):
  30 Oct  Mia (Alpha manager)  +₱100 staff credit       (before the period)
  10 Nov  Mia                  +₱500 staff credit at Alpha
  12 Nov  admin                +₱200 staff credit, whole business
  15 Nov  admin                +₱300 staff credit at Bravo
  20 Nov  refund               +₱250 at Alpha
  21 Nov  spent on a booking   −₱300 at Alpha
  Unspent at the end of 26 Nov: 100 + 500 + 200 + 300 + 250 − 300 = ₱1,050
"""
from datetime import date, datetime

import pytest

from app import credits
from app.analytics import promotions
from app.analytics.periods import get_period
from conftest import add_booking, add_coupon, user

MTD = get_period("mtd", date(2026, 11, 26))
ADMIN, ANA, BEN, CARA, MGR = 1, 2, 3, 4, 7


@pytest.fixture
def coupons_data(db):
    welcome = add_coupon(db, "WELCOME", "fixed", 10000)
    alpha20 = add_coupon(db, "ALPHA20", "percent", 20, location_id=1)
    add_booking(db, ANA, 1, "2026-10-20", 18, 19, "completed")
    add_booking(db, CARA, 1, "2026-11-03", 18, 19, "completed", total=40000, discount=10000, coupon_id=welcome)
    add_booking(db, ANA, 1, "2026-11-04", 18, 19, "completed", total=40000, discount=10000, coupon_id=welcome)
    add_booking(db, BEN, 4, "2026-11-05", 18, 19, "cancelled", total=40000, discount=10000, coupon_id=welcome)
    add_booking(db, BEN, 2, "2026-11-06", 18, 19, "completed", total=40000, discount=10000, coupon_id=alpha20)
    add_booking(db, ANA, 1, "2026-11-07", 18, 19, "completed")
    return db


def test_coupon_performance(coupons_data):
    rows = promotions.coupons(coupons_data, MTD)
    assert [(r["code"], r["uses"], r["discount_cents"], r["revenue_cents"], r["new_customers"])
            for r in rows] == [("WELCOME", 2, 20000, 80000, 1), ("ALPHA20", 1, 10000, 40000, 1)]


def test_coupons_at_one_location(coupons_data):
    assert promotions.coupons(coupons_data, MTD, location_id=2) == []      # Bravo's was cancelled


def test_coupon_totals(coupons_data):
    t = promotions.coupon_totals(coupons_data, MTD)
    assert (t["coupon_bookings"], t["bookings"], t["coupon_share"], t["discount_cents"]) == (3, 4, 0.75, 30000)


@pytest.fixture
def credit_data(db):
    give = lambda who, amount, when, loc=None: credits.give_staff_credit(
        db, user(db, who), ANA, amount, "test", datetime.fromisoformat(when), location_id=loc)
    give(MGR, 10000, "2026-10-30 12:00")
    give(MGR, 50000, "2026-11-10 12:00")
    give(ADMIN, 20000, "2026-11-12 12:00")
    give(ADMIN, 30000, "2026-11-15 12:00", loc=2)
    b = add_booking(db, ANA, 1, "2026-11-25", 18, 19, "cancelled")
    credits.record(db, ANA, 25000, "cancellation_refund", datetime(2026, 11, 20, 9), booking_id=b, location_id=1)
    credits.record(db, ANA, -30000, "booking_payment", datetime(2026, 11, 21, 9), booking_id=b, location_id=1)
    db.commit()
    return db


def test_staff_credits_by_person_and_place(credit_data):
    rows = promotions.staff_credits(credit_data, MTD)
    assert [(r["staff_name"], r["location_name"], r["credits"], r["amount_cents"]) for r in rows] == [
        ("Mia", "Alpha", 1, 50000), ("Admin", "Bravo", 1, 30000), ("Admin", "Whole business", 1, 20000)]
    assert [r["staff_name"] for r in promotions.staff_credits(credit_data, MTD, location_id=1)] == ["Mia"]


def test_credit_flow_and_unspent_credit(credit_data):
    assert promotions.credit_flow(credit_data, MTD) == {
        "added_from_refunds_cents": 25000, "added_by_staff_cents": 100000,
        "spent_cents": 30000, "unspent_at_end_cents": 105000}


def test_unspent_credit_is_whole_business_only(credit_data):
    flow = promotions.credit_flow(credit_data, MTD, location_id=1)
    assert (flow["added_by_staff_cents"], flow["spent_cents"], flow["unspent_at_end_cents"]) == (50000, 30000, None)
