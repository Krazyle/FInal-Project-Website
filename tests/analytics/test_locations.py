"""
Locations (app/analytics/locations.py): the admin's comparison table.

locations.py rebuilds its figures from common.py instead of calling the other
topic files (the layer rule), so the key test here is AGREEMENT: every
location's row must equal what revenue, utilization, losses and customers
report for that location.
"""
from datetime import date

import pytest

from app.analytics import customers, locations, losses, revenue, utilization
from app.analytics.periods import get_period
from conftest import add_booking

MTD = get_period("mtd", date(2026, 11, 26))
ANA, BEN, CARA, WALK_IN, DESK = 2, 3, 4, 5, 6


@pytest.fixture
def data(db):
    # Alpha: a mix of everything
    add_booking(db, ANA, 1, "2026-11-02", 18, 20, "completed", total=100000)
    add_booking(db, BEN, 1, "2026-11-03", 18, 19, "no_show")
    add_booking(db, CARA, 2, "2026-11-04", 18, 19, "cancelled", refund_percent=50)
    add_booking(db, WALK_IN, 2, "2026-11-05", 18, 19, "completed", total=40000, created_by=DESK)
    add_booking(db, ANA, 2, "2026-11-28", 18, 19, "confirmed")                 # after the period
    # Bravo: less revenue, but busier per court (it has one court)
    add_booking(db, BEN, 4, "2026-11-06", 7, 10, "completed", total=135000)
    add_booking(db, ANA, 4, "2026-11-07", 7, 10, "completed", total=135000)
    add_booking(db, CARA, 4, "2026-11-08", 7, 8, "cancelled", total=45000, refund_percent=100)
    return db


def test_every_row_agrees_with_the_other_topic_files(data):
    for row in locations.compare(data, MTD):
        loc = row["location_id"]
        r, u = revenue.summary(data, MTD, loc), utilization.summary(data, MTD, loc)
        l, c = losses.summary(data, MTD, loc), customers.summary(data, MTD, loc)
        assert row["revenue_cents"] == r["revenue_cents"]
        assert row["played_bookings"] == r["played_bookings"]
        assert row["avg_booking_cents"] == r["avg_booking_cents"]
        assert row["occupancy_rate"] == u["occupancy_rate"]
        assert row["cancellation_rate"] == l["cancellation_rate"]
        assert row["no_show_rate"] == l["no_show_rate"]
        assert row["active_customers"] == c["active_customers"]


def test_rows_add_up_to_the_business(data):
    rows = locations.compare(data, MTD)
    assert sum(r["revenue_cents"] for r in rows) == revenue.summary(data, MTD)["revenue_cents"]
    assert sum(r["revenue_share"] for r in rows) == pytest.approx(1.0)


def test_order_and_ranks(data):
    rows = locations.compare(data, MTD)
    assert [r["name"] for r in rows] == ["Bravo", "Alpha"]            # ₱2,700 vs ₱2,150
    by_name = {r["name"]: r for r in rows}
    assert by_name["Bravo"]["rank_revenue_cents"] == 1
    assert by_name["Bravo"]["rank_occupancy_rate"] == 1               # 1 court, 6 h booked
    assert by_name["Alpha"]["rank_no_show_rate"] == 2                 # Alpha had a no-show: worse
    assert by_name["Bravo"]["rank_no_show_rate"] == 1
