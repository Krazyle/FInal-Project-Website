"""
Day 3, step 2: creating a booking: coupons, then credits, then payment,
all or nothing. Test data is described in conftest.py.

Most tests book Alpha's Tennis 1 on Friday for 2 hours: ₱500 × 2 = ₱1,000.
"""
import threading
import time
from datetime import date

import pytest

from app import booking, credits, payments
from app.booking import BookingError, CouponError
from app.db import connect, write_transaction
from conftest import NOW, add_booking, add_coupon, add_credit, count, user

FRI, MON = date(2026, 11, 27), date(2026, 11, 30)
ANA, BEN, WALK_IN = 2, 3, 5


def book(db, user_id, coupon=None, method=None, court=1, day=FRI, start=18, hours=2):
    return booking.create_booking(db, user(db, user_id), court, day, start, hours, NOW,
                                  coupon_code=coupon, payment_method_id=method)


def nothing_saved(db):
    return count(db, "bookings") == count(db, "payments") == count(db, "credit_transactions") == 0


# --- The basic booking ----------------------------------------------------------

def test_booking_is_saved_and_charged_to_default_method(db):
    booking_id, b = book(db, ANA)
    row = db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    assert (row["user_id"], row["court_id"], row["booking_date"], row["start_hour"], row["end_hour"]) \
        == (ANA, 1, "2026-11-27", 18, 20)
    assert (row["status"], row["created_by"], row["total_cents"]) == ("confirmed", ANA, 100000)
    pay = db.execute("SELECT * FROM payments WHERE booking_id = ?", (booking_id,)).fetchone()
    assert (pay["payment_method_id"], pay["amount_cents"], pay["reference_no"]) \
        == (1, 100000, f"MOCK-{booking_id:08d}")
    assert b["payment_method"]["display_label"] == "GCash •••• 4567"


def test_price_is_saved_as_it_was_at_booking_time(db):
    booking_id, _ = book(db, ANA, day=MON, hours=1)
    row = db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    assert (row["hourly_rate_cents"], row["multiplier"], row["subtotal_cents"]) == (50000, 0.8, 40000)


def test_price_breakdown_preview_writes_nothing(db):
    court = booking.get_court(db, 1)
    b = booking.price_breakdown(db, user(db, ANA), court, FRI, 2, NOW)
    assert (b["subtotal_cents"], b["total_cents"], b["charge_cents"]) == (100000, 100000, 100000)
    assert nothing_saved(db)


# --- Coupons ---------------------------------------------------------------------

def test_percent_coupon_with_cap(db):
    add_coupon(db, "TWENTY", "percent", 20, max_discount_cents=15000)
    _, b = book(db, ANA, coupon="TWENTY")
    assert (b["discount_cents"], b["total_cents"]) == (15000, 85000)   # 20% = ₱200, capped at ₱150


def test_fixed_coupon_and_lowercase_code(db):
    coupon_id = add_coupon(db, "SAVE300", "fixed", 30000)
    booking_id, b = book(db, ANA, coupon="  save300 ")
    assert b["total_cents"] == 70000
    assert db.execute("SELECT coupon_id FROM bookings WHERE id = ?", (booking_id,)).fetchone()[0] == coupon_id


def test_coupon_bigger_than_price_makes_it_free(db):
    add_coupon(db, "FREE", "fixed", 200000)
    booking_id, b = book(db, BEN, coupon="FREE")       # Ben has no payment method: none needed
    assert (b["discount_cents"], b["total_cents"], b["charge_cents"]) == (100000, 0, 0)
    assert count(db, "payments") == 0


@pytest.mark.parametrize("limits, message", [
    ({"is_active": 0}, "no longer active"),
    ({"valid_until": "2026-11-25"}, "expired"),
    ({"valid_from": "2026-11-27"}, "can be used from 2026-11-27"),
    ({"location_id": 2}, "only works at Bravo"),
    ({"min_spend_cents": 150000}, "at least ₱1,500"),
    ({"eligible": [BEN]}, "isn't available for your account"),
])
def test_coupon_rules(db, limits, message):
    add_coupon(db, "CODE", **limits)
    with pytest.raises(CouponError, match=message):
        book(db, ANA, coupon="CODE")
    assert nothing_saved(db)


def test_unknown_coupon(db):
    with pytest.raises(CouponError, match="doesn't exist"):
        book(db, ANA, coupon="NOPE")


def test_min_spend_met_with_three_hours(db):
    add_coupon(db, "BIG", min_spend_cents=150000)
    _, b = book(db, ANA, coupon="BIG", hours=3)       # ₱1,500
    assert b["discount_cents"] == 15000


def test_total_use_limit_counts_only_uncancelled_bookings(db):
    coupon_id = add_coupon(db, "FIRST1", max_total_uses=1)
    add_booking(db, BEN, 4, "2026-11-28", 8, 9, status="cancelled", coupon_id=coupon_id)
    book(db, ANA, coupon="FIRST1")                     # the cancelled use was given back
    with pytest.raises(CouponError, match="fully used"):
        book(db, BEN, coupon="FIRST1", court=2)


def test_per_customer_limit(db):
    coupon_id = add_coupon(db, "ONCE", max_uses_per_customer=1)
    add_booking(db, ANA, 4, "2026-11-28", 8, 9, coupon_id=coupon_id)
    with pytest.raises(CouponError, match="as many times as it allows"):
        book(db, ANA, coupon="ONCE")
    add_credit(db, BEN, 100000)
    book(db, BEN, coupon="ONCE")                       # a different customer is fine


def test_shared_walk_in_account_cannot_use_coupons(db):
    add_coupon(db, "SAVE")
    with pytest.raises(CouponError, match="walk-ins"):
        booking.price_breakdown(db, user(db, WALK_IN), booking.get_court(db, 1), FRI, 1, NOW,
                                coupon_code="SAVE")


# --- Credits, then payment ------------------------------------------------------------

def test_credits_are_used_first_then_the_payment_method(db):
    add_credit(db, ANA, 30000)
    booking_id, b = book(db, ANA)
    assert (b["credits_used_cents"], b["charge_cents"]) == (30000, 70000)
    spent = db.execute("SELECT amount_cents, booking_id FROM credit_transactions "
                       "WHERE reason = 'booking_payment'").fetchone()
    assert tuple(spent) == (-30000, booking_id)
    assert db.execute("SELECT amount_cents FROM payments").fetchone()[0] == 70000
    assert credits.balance(db, ANA) == 0


def test_credits_covering_everything_means_no_charge(db):
    add_credit(db, BEN, 150000)
    _, b = book(db, BEN)                               # no payment method needed
    assert (b["credits_used_cents"], b["charge_cents"]) == (100000, 0)
    assert count(db, "payments") == 0
    assert credits.balance(db, BEN) == 50000


def test_coupon_applies_before_credits(db):
    add_coupon(db, "HALF", "percent", 50)
    add_credit(db, ANA, 80000)
    _, b = book(db, ANA, coupon="HALF")
    assert (b["total_cents"], b["credits_used_cents"], b["charge_cents"]) == (50000, 50000, 0)


def test_no_payment_method_means_no_booking(db):
    with pytest.raises(BookingError, match="Add a payment method to pay the remaining ₱1,000"):
        book(db, BEN)
    assert nothing_saved(db)


def test_chosen_method_must_belong_to_the_customer(db):
    add_credit(db, BEN, 10000)                         # not enough to cover it
    with pytest.raises(BookingError, match="payment method wasn't found"):
        book(db, BEN, method=1)                        # method 1 is Ana's
    assert count(db, "bookings") == 0


def test_removed_method_cannot_be_charged(db):
    payments.remove_method(db, ANA, 1)
    db.commit()
    with pytest.raises(BookingError, match="Add a payment method"):
        book(db, ANA)


def test_broken_rule_saves_nothing(db):
    add_booking(db, BEN, 1, FRI.isoformat(), 19, 20)
    add_credit(db, ANA, 30000)
    with pytest.raises(BookingError, match="already booked"):
        book(db, ANA)
    assert count(db, "bookings") == 1                  # only Ben's
    assert credits.balance(db, ANA) == 30000           # credit untouched


# --- All or nothing, and two people at once ---------------------------------------

def test_write_transaction_refuses_to_mix_in_unsaved_changes(db):
    db.execute("UPDATE users SET full_name = 'Changed' WHERE id = 2")   # not committed
    with pytest.raises(RuntimeError, match="Commit or roll back"):
        with write_transaction(db):
            pass


def test_two_people_booking_the_same_slot_at_once(db, db_path, monkeypatch):
    """
    Ana and Ben press "Book" for the same court and time at the same moment,
    in two separate requests (two threads, two database connections).
    Exactly one must succeed; the other gets a clear "already booked".
    A pause is added between the checks and the save, so without the
    write lock both requests would pass the "is it free?" check.
    """
    add_credit(db, BEN, 100000)
    real_breakdown = booking.price_breakdown

    def slow_breakdown(*args, **kwargs):
        time.sleep(0.3)
        return real_breakdown(*args, **kwargs)

    monkeypatch.setattr(booking, "price_breakdown", slow_breakdown)
    start = threading.Barrier(2)
    outcomes = {}

    def attempt(user_id):
        conn = connect(db_path)
        try:
            start.wait()
            booking.create_booking(conn, user(conn, user_id), 1, FRI, 18, 2, NOW)
            outcomes[user_id] = "booked"
        except BookingError as error:
            outcomes[user_id] = str(error)
        finally:
            conn.close()

    threads = [threading.Thread(target=attempt, args=(u,)) for u in (ANA, BEN)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(outcomes.values()) == ["That court is already booked for part of that time.",
                                         "booked"]
    assert count(db, "bookings") == 1
