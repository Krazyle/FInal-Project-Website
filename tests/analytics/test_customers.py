"""
Customers (app/analytics/customers.py) on hand-made bookings.
Period: month to date, 1–26 Nov 2026. Alpha = location 1, Bravo = 2.

  who      date    where   status          total   notes
  Ana      20 Oct  Alpha   completed       ₱500    earlier history: Ana is returning
  Ana       2 Nov  Alpha   completed       ₱1,000  booked online 1 day ahead
  Ana      10 Nov  Alpha   completed       ₱500    booked online the same day (6 h ahead)
  Ben       5 Oct  Bravo   completed       ₱450    earlier history: Ben is returning...
  Ben      21 Nov  Bravo   completed       ₱450    booked online 12 days ahead
  Ben      22 Nov  Alpha   completed       ₱500    at the counter; ...but NEW at Alpha
  Cara     12 Nov  Alpha   no-show         ₱500    first ever: NEW; booked 7 days ahead
  Cara     13 Nov  Alpha   cancelled 50%   ₱1,000  kept ₱500 counts as her spend
  walk-in  15 Nov  Alpha   completed       ₱400    shared account: not a customer

  All locations: active 3 (Ana, Ben, Cara), new 1 (Cara), returning 2,
  repeat 2 (Ana, Ben), spend Ana ₱1,500, Cara ₱1,000, Ben ₱950 -> ₱3,450,
  average ₱1,150. Shared walk-in revenue ₱400. Total revenue ₱3,850.
"""
from datetime import date

import pytest

from app.analytics import customers, revenue
from app.analytics.periods import get_period
from conftest import add_booking

TODAY = date(2026, 11, 26)
MTD = get_period("mtd", TODAY)
ANA, BEN, CARA, WALK_IN, DESK = 2, 3, 4, 5, 6


@pytest.fixture
def data(db):
    add_booking(db, ANA, 1, "2026-10-20", 18, 19, "completed")
    add_booking(db, ANA, 1, "2026-11-02", 18, 20, "completed", total=100000,
                created_at="2026-11-01 18:00:00")
    add_booking(db, ANA, 1, "2026-11-10", 18, 19, "completed", created_at="2026-11-10 12:00:00")
    add_booking(db, BEN, 4, "2026-10-05", 18, 19, "completed", total=45000)
    add_booking(db, BEN, 4, "2026-11-21", 18, 19, "completed", total=45000,
                created_at="2026-11-09 18:00:00")
    add_booking(db, BEN, 1, "2026-11-22", 18, 19, "completed", created_by=DESK,
                created_at="2026-11-22 17:55:00")
    add_booking(db, CARA, 2, "2026-11-12", 18, 19, "no_show", created_at="2026-11-05 18:00:00")
    add_booking(db, CARA, 2, "2026-11-13", 18, 20, "cancelled", total=100000, refund_percent=50)
    add_booking(db, WALK_IN, 2, "2026-11-15", 18, 19, "completed", total=40000, created_by=DESK)
    return db


def test_summary_for_the_whole_business(data):
    s = customers.summary(data, MTD)
    assert {k: s[k] for k in ("active_customers", "new_customers", "returning_customers",
                              "repeat_customers")} == {"active_customers": 3, "new_customers": 1,
                                                       "returning_customers": 2, "repeat_customers": 2}
    assert s["repeat_rate"] == pytest.approx(2 / 3)
    assert (s["avg_spend_cents"], s["account_revenue_cents"], s["walk_in_revenue_cents"]) \
        == (115000, 345000, 40000)


def test_new_means_new_to_this_location_on_a_managers_dashboard(data):
    s = customers.summary(data, MTD, location_id=1)       # Alpha
    assert (s["active_customers"], s["new_customers"], s["returning_customers"]) == (3, 2, 1)
    # Ben has played before (at Bravo), but 22 Nov was his first time at Alpha.


def test_shared_walk_in_is_never_a_customer(data):
    names = [c["name"] for c in customers.top_spenders(data, MTD)]
    assert "Walk-in customer" not in names


def test_parts_add_up_to_total_revenue(data):
    """Reconciliation: customer accounts + shared walk-in account = revenue."""
    s = customers.summary(data, MTD)
    assert s["account_revenue_cents"] + s["walk_in_revenue_cents"] == \
        revenue.summary(data, MTD)["revenue_cents"] == 385000


def test_top_spenders(data):
    top = customers.top_spenders(data, MTD)
    assert [(c["name"], c["spend_cents"], c["played_bookings"]) for c in top] == [
        ("Ana", 150000, 2), ("Cara", 100000, 1), ("Ben", 95000, 2)]
    assert customers.top_spenders(data, MTD, limit=1)[0]["name"] == "Ana"
    assert top[0]["last_played"] == "2026-11-10"


def test_lead_time_counts_online_bookings_only(data):
    lt = customers.lead_time(data, MTD)
    # Online: 1 day (Ana), 0.25 day (Ana), 12 days (Ben), 7 days (Cara).
    # Left out: Ben's counter booking, the shared walk-in, Cara's cancelled one.
    assert lt["bookings"] == 4
    assert [b["bookings"] for b in lt["buckets"]] == [1, 1, 1, 1]
    assert (lt["average_days"], lt["median_days"]) == (5.1, 4.0)


def test_compare_with_the_previous_period(data):
    c = customers.compare(data, MTD)                     # 6–31 Oct: only Ana played
    assert (c["active_customers"]["current"], c["active_customers"]["previous"]) == (3, 1)
    assert c["active_customers"]["change_pct"] == 200.0
    assert "change_points" in c["repeat_rate"]


def test_report_matches_the_single_section_functions(data):
    r = customers.report(data, MTD)
    assert r["summary"] == customers.compare(data, MTD)
    assert r["top_spenders"] == customers.top_spenders(data, MTD)
    assert r["lead_time"] == customers.lead_time(data, MTD)


def test_empty_period(db):
    s = customers.summary(db, MTD)
    assert (s["active_customers"], s["avg_spend_cents"], s["repeat_rate"]) == (0, 0, None)
    assert customers.lead_time(db, MTD)["median_days"] is None
