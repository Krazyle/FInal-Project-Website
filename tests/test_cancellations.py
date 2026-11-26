"""
Day 3, step 3: cancellations and refunds.
"Now" is Thu 26 Nov 2026, 10:00 (see conftest.py).
"""
from datetime import date

import pytest

from app import booking, cancellations, credits
from app.booking import BookingError
from conftest import NOW, add_booking, add_coupon, add_credit, count, user

THU, FRI = date(2026, 11, 26), date(2026, 11, 27)
ADMIN, ANA, BEN, WALK_IN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 5, 6, 7, 8


def book(db, user_id, day=FRI, start=18, hours=2, court=1, coupon=None):
    """A real booking through create_booking (₱500/hour on Alpha Tennis 1)."""
    booking_id, _ = booking.create_booking(db, user(db, user_id), court, day, start, hours, NOW,
                                           coupon_code=coupon)
    return booking_id


def cancel(db, booking_id, actor_id, reason=None):
    return cancellations.cancel_booking(db, booking_id, user(db, actor_id), NOW, reason=reason)


def status_of(db, booking_id):
    return db.execute("SELECT status, cancelled_by, cancel_reason FROM bookings WHERE id = ?",
                      (booking_id,)).fetchone()


def refund_rows(db):
    return [tuple(r) for r in db.execute(
        "SELECT user_id, amount_cents, note, created_by FROM credit_transactions "
        "WHERE reason = 'cancellation_refund'")]


# --- Customers cancelling --------------------------------------------------------

def test_customer_cancels_more_than_24_hours_ahead_gets_100_percent(db):
    b = book(db, ANA)                                   # Fri 6 PM: 32 hours away
    refund = cancel(db, b, ANA)
    assert (refund["percent"], refund["refund_cents"], refund["refund_type"]) == (100, 100000, "credit")
    assert tuple(status_of(db, b)) == ("cancelled", ANA, None)
    assert refund_rows(db) == [(ANA, 100000, "100% refund", ANA)]
    assert credits.balance(db, ANA) == 100000


def test_exactly_24_hours_ahead_still_gets_100_percent(db):
    b = book(db, ANA, start=10, hours=1)                # Fri 10 AM: exactly 24 hours away
    assert cancel(db, b, ANA)["percent"] == 100


def test_customer_cancels_less_than_24_hours_ahead_gets_50_percent(db):
    b = book(db, ANA, day=THU, start=20)                # tonight: 10 hours away
    refund = cancel(db, b, ANA)
    assert (refund["percent"], refund["refund_cents"]) == (50, 50000)
    assert credits.balance(db, ANA) == 50000


def test_refund_is_a_share_of_what_was_paid_after_the_coupon(db):
    add_coupon(db, "SAVE300", "fixed", 30000)
    b = book(db, ANA, day=THU, start=20, coupon="SAVE300")     # total ₱700
    assert cancel(db, b, ANA)["refund_cents"] == 35000          # 50% of ₱700


def test_refund_covers_the_part_paid_with_credits_too(db):
    add_credit(db, ANA, 30000)
    b = book(db, ANA)                                   # ₱300 credit + ₱700 GCash
    cancel(db, b, ANA)
    assert credits.balance(db, ANA) == 100000           # the full ₱1,000 comes back as credit


def test_preview_matches_and_changes_nothing(db):
    b = book(db, ANA, day=THU, start=20)
    preview = cancellations.refund_preview(db, b, user(db, ANA), NOW)
    assert (preview["percent"], preview["refund_cents"]) == (50, 50000)
    assert status_of(db, b)["status"] == "confirmed"
    assert cancel(db, b, ANA)["refund_cents"] == preview["refund_cents"]


def test_customer_cannot_cancel_after_the_start(db):
    b = add_booking(db, ANA, 1, THU.isoformat(), 9, 11)  # in progress
    with pytest.raises(BookingError, match="already started"):
        cancel(db, b, ANA)


def test_customer_cannot_cancel_someone_elses_booking(db):
    b = book(db, ANA)
    with pytest.raises(BookingError, match="only cancel your own"):
        cancel(db, b, BEN)
    assert status_of(db, b)["status"] == "confirmed"


@pytest.mark.parametrize("status", ["cancelled", "completed", "no_show"])
def test_only_confirmed_bookings_can_be_cancelled(db, status):
    b = add_booking(db, ANA, 1, FRI.isoformat(), 8, 9, status=status)
    with pytest.raises(BookingError, match="can't be cancelled"):
        cancel(db, b, ANA)


def test_cancelling_gives_the_coupon_use_back(db):
    add_coupon(db, "ONLY1", max_total_uses=1)
    b = book(db, ANA, coupon="ONLY1")
    cancel(db, b, ANA)
    add_credit(db, BEN, 100000)
    book(db, BEN, court=2, coupon="ONLY1")              # the use is free again


# --- Staff cancelling ----------------------------------------------------------------

def test_manager_cancel_is_always_100_percent_and_needs_a_reason(db):
    b = book(db, ANA, day=THU, start=20)                # under 24 hours: a customer would get 50%
    with pytest.raises(BookingError, match="give a reason"):
        cancel(db, b, MGR_ALPHA)
    assert status_of(db, b)["status"] == "confirmed"    # nothing changed
    refund = cancel(db, b, MGR_ALPHA, reason="Court maintenance")
    assert (refund["percent"], refund["refund_cents"]) == (100, 100000)
    assert tuple(status_of(db, b)) == ("cancelled", MGR_ALPHA, "Court maintenance")
    assert refund_rows(db) == [(ANA, 100000, "100% refund (cancelled by staff)", MGR_ALPHA)]


def test_manager_can_cancel_a_game_in_progress(db):
    b = add_booking(db, ANA, 1, THU.isoformat(), 9, 11)  # started 9 AM, ends 11 AM
    assert cancel(db, b, MGR_ALPHA, reason="Heavy rain")["refund_cents"] == 50000


def test_nobody_can_cancel_after_the_end(db):
    b = add_booking(db, ANA, 1, THU.isoformat(), 7, 9)
    with pytest.raises(BookingError, match="already ended"):
        cancel(db, b, MGR_ALPHA, reason="x")


def test_manager_only_at_their_own_location(db):
    b = book(db, ANA)                                   # Alpha
    with pytest.raises(BookingError, match="your own location"):
        cancel(db, b, MGR_BRAVO, reason="x")


def test_admin_can_cancel_anywhere(db):
    b = book(db, ANA, court=4)                          # Bravo
    assert cancel(db, b, ADMIN, reason="Private event")["percent"] == 100


def test_front_desk_cancels_online_and_counter_bookings_at_their_location(db):
    online = book(db, ANA)
    refund = cancel(db, online, DESK, reason="Customer called the front desk")
    assert (refund["percent"], refund["refund_type"]) == (100, "credit")
    counter = add_booking(db, ANA, 2, THU.isoformat(), 12, 13, created_by=DESK)
    assert cancel(db, counter, DESK, reason="Entered by mistake")["refund_type"] == "credit"


def test_front_desk_needs_a_reason_and_their_own_location(db):
    b = book(db, ANA)
    with pytest.raises(BookingError, match="give a reason"):
        cancel(db, b, DESK)
    bravo = book(db, ANA, court=4, start=8, hours=1)          # a booking at Bravo
    with pytest.raises(BookingError, match="your own location"):
        cancel(db, bravo, DESK, reason="x")


# --- Shared walk-in account: cash back, no credit ------------------------------------

def test_shared_walk_in_booking_gets_cash_back(db):
    b = add_booking(db, WALK_IN, 1, THU.isoformat(), 12, 13, created_by=DESK)
    refund = cancel(db, b, DESK, reason="Entered by mistake")
    assert (refund["refund_type"], refund["refund_cents"]) == ("cash", 50000)
    cash = db.execute("SELECT booking_id, amount_cents, refunded_by FROM cash_refunds").fetchone()
    assert tuple(cash) == (b, 50000, DESK)
    assert count(db, "credit_transactions") == 0        # no credit to an account nobody owns
