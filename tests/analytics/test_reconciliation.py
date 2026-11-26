"""
Reconciliation: does reported revenue match the money actually recorded?

Bookings here are made and cancelled through the REAL services (credits,
coupons, cash walk-ins, every kind of cancellation), then closed. Once
nothing is still "confirmed", this must hold exactly:

    revenue  =  payments + credits spent  −  credit refunds  −  cash refunds

i.e. everything customers paid (by any means), minus everything given back.
If the revenue rule in common.py and the refund maths in cancellations.py
ever disagree, even by one centavo, this test fails.
"""
from datetime import date, datetime

from app import booking, cancellations, credits, frontdesk, payments
from app.analytics import customers, losses, revenue
from app.analytics.periods import get_period
from conftest import NOW, add_coupon, user

FRI, SAT = date(2026, 11, 27), date(2026, 11, 28)
ADMIN, ANA, BEN, DESK = 1, 2, 3, 6


def money_in_minus_money_out(db):
    one = lambda sql: db.execute(sql).fetchone()[0] or 0
    payments = one("SELECT SUM(amount_cents) FROM payments")
    credits_spent = -one("SELECT SUM(amount_cents) FROM credit_transactions WHERE reason = 'booking_payment'")
    credit_refunds = one("SELECT SUM(amount_cents) FROM credit_transactions WHERE reason = 'cancellation_refund'")
    cash_refunds = one("SELECT SUM(amount_cents) FROM cash_refunds")
    return payments + credits_spent - credit_refunds - cash_refunds


def test_revenue_matches_the_money(db):
    add_coupon(db, "SAVE15", "percent", 15)
    payments.add_method(db, BEN, "gcash", "09170000003", NOW)
    db.commit()
    credits.give_staff_credit(db, user(db, ADMIN), BEN, 63333, "Odd amount on purpose", NOW)
    ana, ben = user(db, ANA), user(db, BEN)

    # Online bookings: plain, with a coupon, all credit, part credit
    b1, _ = booking.create_booking(db, ana, 1, FRI, 18, 2, NOW)
    b2, _ = booking.create_booking(db, ana, 2, SAT, 9, 3, NOW, coupon_code="SAVE15")
    booking.create_booking(db, ben, 4, FRI, 7, 1, NOW)                  # ₱450, all from credit
    b4, _ = booking.create_booking(db, ben, 4, SAT, 7, 3, NOW)          # ₱183.33 credit + GCash
    # Walk-ins paid in cash, with and without an account
    frontdesk.book_walk_in(db, user(db, DESK), 1, 11, 1, NOW, walk_in_name="Juan")
    w2, _ = frontdesk.book_walk_in(db, user(db, DESK), 2, 15, 1, NOW, walk_in_name="Maria")

    # Every kind of cancellation
    cancellations.cancel_booking(db, b4, ben, NOW)                                   # customer: 100%
    cancellations.cancel_booking(db, b1, user(db, DESK), datetime(2026, 11, 27, 9),
                                 reason="Called", source="staff_for_customer")       # 50%
    # b2 cost ₱1,402.50 (₱1,650 − 15%); 33% of it is ₱462.825, which must round
    # half up to ₱462.83 in BOTH the refund row and the revenue rule.
    cancellations.cancel_booking(db, b2, user(db, ADMIN), NOW,
                                 reason="Partial outage", source="business", refund_percent=33)
    cancellations.cancel_booking(db, w2, user(db, DESK), NOW, reason="Mistake",
                                 source="staff_for_customer")                        # cash, 50%

    frontdesk.close_finished_bookings(db, datetime(2026, 12, 1))       # nothing left "confirmed"
    assert db.execute("SELECT COUNT(*) FROM bookings WHERE status = 'confirmed'").fetchone()[0] == 0

    period = get_period("custom", date(2026, 12, 1), date(2026, 11, 1), date(2026, 11, 30))
    reported = revenue.summary(db, period)["revenue_cents"]
    assert reported == money_in_minus_money_out(db)
    assert reported > 0

    # losses.py's "refunded" must equal the refund rows actually written
    one = lambda sql: db.execute(sql).fetchone()[0] or 0
    refund_rows = (one("SELECT SUM(amount_cents) FROM credit_transactions WHERE reason = 'cancellation_refund'")
                   + one("SELECT SUM(amount_cents) FROM cash_refunds"))
    assert losses.summary(db, period)["refunded_cents"] == refund_rows

    # customers.py's two revenue parts must add up to revenue.py's total
    split = customers.summary(db, period)
    assert split["account_revenue_cents"] + split["walk_in_revenue_cents"] == reported
