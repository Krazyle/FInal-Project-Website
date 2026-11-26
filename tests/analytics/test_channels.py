"""
Channels (app/analytics/channels.py). Period: month to date, 1–26 Nov 2026.

  booking            date    channel           status         total   paid with
  Ana                 2 Nov  online            completed      ₱500    ₱200 credits + ₱300 GCash
  Ana                 3 Nov  counter (own)     completed      ₱500    ₱500 cash
  walk-in (shared)    4 Nov  walk-in           completed      ₱400    ₱400 cash
  Ben                 5 Nov  online            cancelled 50%  ₱1,000  ₱1,000 card (₱500 kept)

  Revenue: online ₱1,000 (500 + 500 kept), counter ₱500, walk-in ₱400 = ₱1,900
  Paid: GCash ₱300, card ₱1,000, cash ₱900, credits ₱200 = ₱2,400 (all four totals)
"""
from datetime import date

import pytest

from app.analytics import channels, revenue
from app.analytics.periods import get_period
from conftest import TS, add_booking

MTD = get_period("mtd", date(2026, 11, 26))
ANA, BEN, WALK_IN, DESK = 2, 3, 5, 6


def pay(db, booking_id, amount, method_id=None, cash_by=None):
    db.execute("""INSERT INTO payments (booking_id, payment_method_id, received_by, amount_cents,
                      reference_no, paid_at) VALUES (?, ?, ?, ?, ?, ?)""",
               (booking_id, method_id, cash_by, amount, f"REF-{booking_id}", TS))


@pytest.fixture
def data(db):
    db.execute("INSERT INTO payment_methods (id, user_id, provider, display_label, created_at) "
               "VALUES (2, 3, 'card', 'Visa •••• 4242', ?)", (TS,))
    online = add_booking(db, ANA, 1, "2026-11-02", 18, 19, "completed")
    counter = add_booking(db, ANA, 2, "2026-11-03", 18, 19, "completed", created_by=DESK)
    walk_in = add_booking(db, WALK_IN, 1, "2026-11-04", 18, 19, "completed", total=40000, created_by=DESK)
    cancelled = add_booking(db, BEN, 1, "2026-11-05", 18, 20, "cancelled", total=100000, refund_percent=50)
    db.execute("INSERT INTO credit_transactions (user_id, amount_cents, reason, booking_id, created_at) "
               "VALUES (?, -20000, 'booking_payment', ?, ?)", (ANA, online, TS))
    pay(db, online, 30000, method_id=1)
    pay(db, counter, 50000, cash_by=DESK)
    pay(db, walk_in, 40000, cash_by=DESK)
    pay(db, cancelled, 100000, method_id=2)
    db.commit()
    return db


def test_revenue_by_channel_adds_up_to_total_revenue(data):
    rows = channels.by_channel(data, MTD)
    assert [(r["channel"], r["bookings"], r["revenue_cents"]) for r in rows] == [
        ("online", 2, 100000), ("counter_account", 1, 50000), ("walk_in", 1, 40000)]
    assert sum(r["revenue_cents"] for r in rows) == revenue.summary(data, MTD)["revenue_cents"] == 190000
    assert rows[0]["revenue_share"] == pytest.approx(100000 / 190000)


def test_payment_mix_adds_up_to_what_was_paid(data):
    mix = channels.payment_mix(data, MTD)
    assert {m["method"]: m["amount_cents"] for m in mix["methods"]} == {
        "gcash": 30000, "maya": 0, "card": 100000, "cash": 90000, "credits": 20000}
    paid = data.execute("SELECT SUM(total_cents) FROM bookings WHERE booking_date BETWEEN '2026-11-01' "
                        "AND '2026-11-26'").fetchone()[0]
    assert mix["total_paid_cents"] == paid == 240000


def test_one_location(data):
    rows = channels.by_channel(data, MTD, location_id=1)       # all four bookings are at Alpha (courts 1, 2)
    assert sum(r["bookings"] for r in rows) == 4
    assert channels.by_channel(data, MTD, location_id=2)[0]["revenue_share"] is None   # Bravo: nothing
