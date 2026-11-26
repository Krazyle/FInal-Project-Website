"""
Day 3, step 3: cancellations and refunds.
"Now" is Thu 26 Nov 2026, 10:00 (see conftest.py).
Most tests use Alpha's Tennis 1 at ₱500/hour.
"""
from datetime import date

import pytest

from app import booking, cancellations, credits
from app.booking import BookingError
from conftest import NOW, add_booking, add_coupon, add_credit, count, user

THU, FRI = date(2026, 11, 26), date(2026, 11, 27)
ADMIN, ANA, BEN, WALK_IN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 5, 6, 7, 8
FOR_CUSTOMER, BUSINESS = "staff_for_customer", "business"


def book(db, user_id, day=FRI, start=18, hours=2, court=1, coupon=None):
    """A real booking through create_booking."""
    booking_id, _ = booking.create_booking(db, user(db, user_id), court, day, start, hours, NOW,
                                           coupon_code=coupon)
    return booking_id


def late_booking(db):
    """Ana, tonight 8–10 PM: 10 hours away, so the customer rule gives 50%."""
    return book(db, ANA, day=THU, start=20)


def cancel(db, booking_id, actor_id, reason=None, source=None, percent=None):
    return cancellations.cancel_booking(db, booking_id, user(db, actor_id), NOW, reason=reason,
                                        source=source, refund_percent=percent)


def saved(db, booking_id):
    return tuple(db.execute(
        "SELECT status, cancelled_by, cancel_reason, cancel_source, refund_percent "
        "FROM bookings WHERE id = ?", (booking_id,)).fetchone())


def refund_rows(db):
    return [tuple(r) for r in db.execute(
        "SELECT user_id, amount_cents, note, created_by FROM credit_transactions "
        "WHERE reason = 'cancellation_refund'")]


# --- Customers cancelling --------------------------------------------------------

def test_customer_cancels_more_than_24_hours_ahead_gets_100_percent(db):
    b = book(db, ANA)                                   # Fri 6 PM: 32 hours away
    refund = cancel(db, b, ANA)
    assert (refund["percent"], refund["refund_cents"], refund["refund_type"]) == (100, 100000, "credit")
    assert saved(db, b) == ("cancelled", ANA, None, "customer", 100)
    assert refund_rows(db) == [(ANA, 100000, "100% refund", ANA)]
    assert credits.balance(db, ANA) == 100000


def test_exactly_24_hours_ahead_still_gets_100_percent(db):
    b = book(db, ANA, start=10, hours=1)                # Fri 10 AM: exactly 24 hours away
    assert cancel(db, b, ANA)["percent"] == 100


def test_customer_cancels_less_than_24_hours_ahead_gets_50_percent(db):
    refund = cancel(db, late_booking(db), ANA)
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
    b = late_booking(db)
    preview = cancellations.refund_preview(db, b, user(db, ANA), NOW)
    assert (preview["percent"], preview["refund_cents"]) == (50, 50000)
    assert saved(db, b)[0] == "confirmed"
    assert cancel(db, b, ANA)["refund_cents"] == preview["refund_cents"]


def test_customer_cannot_cancel_after_the_start(db):
    b = add_booking(db, ANA, 1, THU.isoformat(), 9, 11)  # in progress
    with pytest.raises(BookingError, match="already started"):
        cancel(db, b, ANA)


def test_customer_cannot_cancel_someone_elses_booking(db):
    b = book(db, ANA)
    with pytest.raises(BookingError, match="only cancel your own"):
        cancel(db, b, BEN)
    assert saved(db, b)[0] == "confirmed"


def test_customer_cannot_choose_their_refund(db):
    with pytest.raises(BookingError, match="Only managers and admins"):
        cancel(db, late_booking(db), ANA, percent=100)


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


# --- Staff: must say why, and give a reason ---------------------------------------

def test_staff_must_choose_why_they_are_cancelling(db):
    with pytest.raises(BookingError, match="for the customer or for a business reason"):
        cancel(db, book(db, ANA), DESK, reason="x")


def test_staff_must_give_a_reason(db):
    b = book(db, ANA)
    with pytest.raises(BookingError, match="give a reason"):
        cancel(db, b, DESK, source=BUSINESS)
    assert saved(db, b)[0] == "confirmed"               # nothing changed


# --- Front desk: option A (the reason decides the refund) ---------------------------

def test_front_desk_for_the_customer_follows_the_customer_rule(db):
    late = cancel(db, late_booking(db), DESK, reason="Customer called", source=FOR_CUSTOMER)
    early = cancel(db, book(db, ANA), DESK, reason="Customer called", source=FOR_CUSTOMER)
    assert (late["percent"], early["percent"]) == (50, 100)   # same as cancelling online
    assert refund_rows(db)[0] == (ANA, 50000, "50% refund (cancelled by staff for the customer)", DESK)


def test_front_desk_business_reason_is_100_percent(db):
    b = late_booking(db)
    refund = cancel(db, b, DESK, reason="Court maintenance", source=BUSINESS)
    assert (refund["percent"], refund["refund_cents"]) == (100, 100000)
    assert saved(db, b) == ("cancelled", DESK, "Court maintenance", "business", 100)


def test_front_desk_cannot_set_the_refund(db):
    with pytest.raises(BookingError, match="Only managers and admins"):
        cancel(db, late_booking(db), DESK, reason="x", source=FOR_CUSTOMER, percent=100)


def test_for_the_customer_only_before_the_start(db):
    b = add_booking(db, ANA, 1, THU.isoformat(), 9, 11)  # in progress
    with pytest.raises(BookingError, match="already started"):
        cancel(db, b, DESK, reason="Customer called", source=FOR_CUSTOMER)
    assert cancel(db, b, DESK, reason="Heavy rain", source=BUSINESS)["percent"] == 100


def test_front_desk_cancels_online_and_counter_bookings_at_their_location(db):
    online = book(db, ANA)
    assert cancel(db, online, DESK, reason="Customer called", source=FOR_CUSTOMER)["percent"] == 100
    counter = add_booking(db, ANA, 2, THU.isoformat(), 12, 13, created_by=DESK)
    assert cancel(db, counter, DESK, reason="Entered by mistake", source=BUSINESS)["refund_type"] == "credit"


def test_staff_only_at_their_own_location(db):
    bravo = book(db, ANA, court=4, start=8, hours=1)
    for staff in (DESK, MGR_ALPHA):
        with pytest.raises(BookingError, match="your own location"):
            cancel(db, bravo, staff, reason="x", source=BUSINESS)


# --- Managers and admins: any percentage -------------------------------------------

def test_manager_uses_the_rule_unless_they_set_a_percentage(db):
    refund = cancel(db, late_booking(db), MGR_ALPHA, reason="Customer asked", source=FOR_CUSTOMER)
    assert (refund["percent"], refund["overridden"]) == (50, False)


def test_manager_sets_a_higher_refund_than_the_rule(db):
    b = late_booking(db)
    refund = cancel(db, b, MGR_ALPHA, reason="Goodwill: family emergency",
                    source=FOR_CUSTOMER, percent=100)
    assert (refund["percent"], refund["rule_percent"], refund["refund_cents"]) == (100, 50, 100000)
    assert saved(db, b)[4] == 100
    assert refund_rows(db) == [(ANA, 100000, "100% refund (cancelled by staff for the customer), "
                                             "set by the manager (rule: 50%)", MGR_ALPHA)]


def test_manager_sets_a_lower_refund_on_a_business_cancellation(db):
    refund = cancel(db, book(db, ANA), MGR_ALPHA, reason="Partial outage", source=BUSINESS, percent=30)
    assert (refund["percent"], refund["refund_cents"]) == (30, 30000)


def test_zero_percent_saves_the_cancellation_but_no_credit(db):
    b = book(db, ANA)
    cancel(db, b, ADMIN, reason="Rule breach", source=BUSINESS, percent=0)
    assert saved(db, b)[3:] == ("business", 0)
    assert refund_rows(db) == []


@pytest.mark.parametrize("bad", [101, -1, 50.5, "75", True])
def test_refund_must_be_a_whole_percentage(db, bad):
    with pytest.raises(BookingError, match="whole percentage from 0 to 100"):
        cancel(db, book(db, ANA), MGR_ALPHA, reason="x", source=BUSINESS, percent=bad)


def test_manager_can_cancel_a_game_in_progress(db):
    b = add_booking(db, ANA, 1, THU.isoformat(), 9, 11)  # started 9 AM, ends 11 AM
    assert cancel(db, b, MGR_ALPHA, reason="Heavy rain", source=BUSINESS)["refund_cents"] == 50000


def test_nobody_can_cancel_after_the_end(db):
    b = add_booking(db, ANA, 1, THU.isoformat(), 7, 9)
    with pytest.raises(BookingError, match="already ended"):
        cancel(db, b, MGR_ALPHA, reason="x", source=BUSINESS)


def test_admin_can_cancel_anywhere(db):
    b = book(db, ANA, court=4)                          # Bravo
    assert cancel(db, b, ADMIN, reason="Private event", source=BUSINESS)["percent"] == 100


# --- Shared walk-in account: cash back, no credit ------------------------------------

def test_shared_walk_in_booking_gets_cash_back(db):
    b = add_booking(db, WALK_IN, 1, THU.isoformat(), 12, 13, created_by=DESK)
    refund = cancel(db, b, DESK, reason="Entered by mistake", source=BUSINESS)
    assert (refund["refund_type"], refund["refund_cents"]) == ("cash", 50000)
    cash = db.execute("SELECT booking_id, amount_cents, refunded_by FROM cash_refunds").fetchone()
    assert tuple(cash) == (b, 50000, DESK)
    assert count(db, "credit_transactions") == 0        # no credit to an account nobody owns


def test_walk_in_for_the_customer_gets_the_customer_rule_in_cash(db):
    b = add_booking(db, WALK_IN, 1, THU.isoformat(), 12, 13, created_by=DESK)   # 2 hours away
    refund = cancel(db, b, DESK, reason="Changed their mind", source=FOR_CUSTOMER)
    assert (refund["refund_type"], refund["percent"], refund["refund_cents"]) == ("cash", 50, 25000)


# --- The database backs the rules up -------------------------------------------------

def test_database_rejects_customer_source_when_staff_clicked(db):
    import sqlite3
    b = book(db, ANA)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        db.execute("UPDATE bookings SET status='cancelled', cancelled_at='x', cancelled_by=?, "
                   "cancel_reason='r', cancel_source='customer', refund_percent=100 WHERE id=?",
                   (DESK, b))
