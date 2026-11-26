"""
Day 3, step 4: front desk. "Now" is Thu 26 Nov 2026, 10:00 (see conftest.py).
The front desk user (6) and manager Mia (7) work at Alpha; Max (8) at Bravo.
Alpha Tennis 1 costs ₱500/hour on weekdays.
"""
from datetime import date, datetime

import pytest

from app import create_app, credits, frontdesk
from app.booking import BookingError
from conftest import NOW, add_booking, add_coupon, add_credit, count, user

THU, FRI = "2026-11-26", "2026-11-27"
ADMIN, ANA, BEN, CARA, WALK_IN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 4, 5, 6, 7, 8


def at(hour, minute=0):
    return datetime(2026, 11, 26, hour, minute)


def checked_in(db, booking_id):
    return db.execute("SELECT checked_in_at, checked_in_by FROM bookings WHERE id = ?",
                      (booking_id,)).fetchone()


# --- Check-in window ----------------------------------------------------------------

def test_check_in_opens_30_minutes_before_the_start(db):
    b = add_booking(db, ANA, 1, THU, 11, 12)
    with pytest.raises(BookingError, match="Check-in opens at 10:30 AM"):
        frontdesk.check_in(db, b, user(db, DESK), at(10, 29))
    frontdesk.check_in(db, b, user(db, DESK), at(10, 30))
    assert tuple(checked_in(db, b)) == ("2026-11-26 10:30:00", DESK)


def test_check_in_during_the_game_but_not_after(db):
    playing = add_booking(db, ANA, 1, THU, 9, 11)
    frontdesk.check_in(db, playing, user(db, DESK), NOW)          # late, but still on court
    finished = add_booking(db, BEN, 2, THU, 8, 10)
    with pytest.raises(BookingError, match="already ended"):
        frontdesk.check_in(db, finished, user(db, DESK), NOW)


def test_cannot_check_in_twice(db):
    b = add_booking(db, ANA, 1, THU, 10, 11)
    frontdesk.check_in(db, b, user(db, DESK), NOW)
    with pytest.raises(BookingError, match="already checked in"):
        frontdesk.check_in(db, b, user(db, DESK), NOW)


def test_undo_check_in_until_the_end(db):
    b = add_booking(db, ANA, 1, THU, 10, 11)
    with pytest.raises(BookingError, match="isn't checked in"):
        frontdesk.undo_check_in(db, b, user(db, DESK), NOW)
    frontdesk.check_in(db, b, user(db, DESK), NOW)
    frontdesk.undo_check_in(db, b, user(db, DESK), at(10, 45))
    assert tuple(checked_in(db, b)) == (None, None)
    frontdesk.check_in(db, b, user(db, DESK), at(10, 50))
    with pytest.raises(BookingError, match="check-in stays"):
        frontdesk.undo_check_in(db, b, user(db, DESK), at(11, 0))


def test_cancelled_booking_cannot_be_checked_in(db):
    b = add_booking(db, ANA, 1, THU, 10, 11, status="cancelled")
    with pytest.raises(BookingError, match="is cancelled"):
        frontdesk.check_in(db, b, user(db, DESK), NOW)


@pytest.mark.parametrize("actor, message", [
    (MGR_BRAVO, "your own location"),
    (ANA, "Only front desk staff"),
])
def test_who_can_check_in(db, actor, message):
    b = add_booking(db, ANA, 1, THU, 10, 11)
    with pytest.raises(BookingError, match=message):
        frontdesk.check_in(db, b, user(db, actor), NOW)
    frontdesk.check_in(db, b, user(db, ADMIN), NOW)                 # admin: any location


# --- Today's list ------------------------------------------------------------------

def test_todays_list_shows_who_to_expect_and_what_can_be_done(db):
    add_booking(db, ANA, 1, THU, 14, 15)                                   # later today
    add_booking(db, BEN, 2, THU, 10, 11)                                   # now
    add_booking(db, ANA, 2, THU, 16, 17, status="cancelled")               # hidden
    add_booking(db, ANA, 4, THU, 10, 11)                                   # Bravo: hidden
    add_booking(db, ANA, 1, FRI, 10, 11)                                   # tomorrow: hidden
    db.execute("UPDATE users SET phone = '09170000001' WHERE id = ?", (BEN,))
    db.commit()
    rows = frontdesk.todays_bookings(db, 1, NOW)
    assert [(r["start_hour"], r["customer_name"]) for r in rows] == [(10, "Ben"), (14, "Ana")]
    assert rows[0]["customer_phone"] == "09170000001"
    assert (rows[0]["can_check_in"], rows[1]["can_check_in"]) == (True, False)


# --- Walk-ins ----------------------------------------------------------------------------

def test_walk_in_without_account_pays_cash_and_is_checked_in(db):
    b, breakdown = frontdesk.book_walk_in(db, user(db, DESK), 1, 10, 1, at(10, 5),
                                          walk_in_name="Juan Cruz", walk_in_phone="0917 555 0001")
    row = db.execute("SELECT * FROM bookings WHERE id = ?", (b,)).fetchone()
    assert (row["user_id"], row["created_by"], row["walk_in_name"], row["walk_in_phone"]) \
        == (WALK_IN, DESK, "Juan Cruz", "09175550001")
    assert row["checked_in_by"] == DESK                     # already at the counter
    pay = db.execute("SELECT * FROM payments WHERE booking_id = ?", (b,)).fetchone()
    assert (pay["payment_method_id"], pay["received_by"], pay["amount_cents"], pay["reference_no"]) \
        == (None, DESK, 50000, f"CASH-{b:08d}")
    assert breakdown["cash_cents"] == 50000


def test_walk_in_for_later_today_is_not_checked_in_yet(db):
    b, _ = frontdesk.book_walk_in(db, user(db, DESK), 1, 15, 1, NOW, walk_in_name="Juan")
    assert checked_in(db, b)["checked_in_at"] is None


def test_walk_in_needs_a_name_and_a_valid_phone(db):
    with pytest.raises(BookingError, match="name"):
        frontdesk.book_walk_in(db, user(db, DESK), 1, 15, 1, NOW, walk_in_name="  ")
    with pytest.raises(BookingError, match="11-digit"):
        frontdesk.book_walk_in(db, user(db, DESK), 1, 15, 1, NOW, walk_in_name="Juan",
                               walk_in_phone="123")
    assert count(db, "bookings") == 0


def test_walk_ins_are_always_for_today_and_not_for_finished_hours(db):
    # book_walk_in has no date input: the date always comes from `now`.
    b, _ = frontdesk.book_walk_in(db, user(db, DESK), 1, 15, 1, NOW, walk_in_name="Juan")
    assert db.execute("SELECT booking_date FROM bookings WHERE id = ?", (b,)).fetchone()[0] == THU
    with pytest.raises(BookingError, match="already started or passed"):
        frontdesk.book_walk_in(db, user(db, DESK), 1, 9, 1, NOW, walk_in_name="Juan")   # 9–10 is over


def test_walk_in_with_account_uses_credits_then_cash(db):
    add_credit(db, ANA, 30000)
    b, breakdown = frontdesk.book_walk_in(db, user(db, DESK), 1, 11, 1, NOW, customer=user(db, ANA))
    assert (breakdown["credits_used_cents"], breakdown["cash_cents"]) == (30000, 20000)
    assert db.execute("SELECT amount_cents, received_by FROM payments").fetchone()[:] == (20000, DESK)
    assert credits.balance(db, ANA) == 0
    row = db.execute("SELECT user_id, walk_in_name FROM bookings WHERE id = ?", (b,)).fetchone()
    assert tuple(row) == (ANA, None)


def test_walk_in_with_account_fully_covered_by_credits_needs_no_cash(db):
    add_credit(db, ANA, 100000)
    _, breakdown = frontdesk.book_walk_in(db, user(db, DESK), 1, 11, 1, NOW, customer=user(db, ANA))
    assert breakdown["cash_cents"] == 0
    assert count(db, "payments") == 0


def test_walk_in_with_account_skips_the_customer_limits(db):
    add_booking(db, ANA, 2, FRI, 8, 9)
    add_booking(db, ANA, 4, FRI, 10, 11)                    # Ana already has 2 upcoming
    frontdesk.book_walk_in(db, user(db, DESK), 1, 11, 1, NOW, customer=user(db, ANA))


def test_coupons_only_for_walk_ins_with_an_account(db):
    add_coupon(db, "SAVE", "percent", 10)
    _, breakdown = frontdesk.book_walk_in(db, user(db, DESK), 1, 11, 1, NOW,
                                          customer=user(db, ANA), coupon_code="SAVE")
    assert breakdown["cash_cents"] == 45000
    with pytest.raises(BookingError, match="walk-ins without an account"):
        frontdesk.book_walk_in(db, user(db, DESK), 1, 12, 1, NOW, walk_in_name="Juan",
                               coupon_code="SAVE")


def test_unverified_account_must_use_the_shared_walk_in(db):
    with pytest.raises(BookingError, match="verify"):
        frontdesk.book_walk_in(db, user(db, DESK), 1, 11, 1, NOW, customer=user(db, CARA))


def test_walk_in_only_at_your_own_location(db):
    with pytest.raises(BookingError, match="your own location"):
        frontdesk.book_walk_in(db, user(db, DESK), 4, 11, 1, NOW, walk_in_name="Juan")   # Bravo
    assert count(db, "bookings") == 0


def test_walk_in_cannot_double_book(db):
    add_booking(db, BEN, 1, THU, 11, 12)
    with pytest.raises(BookingError, match="already booked"):
        frontdesk.book_walk_in(db, user(db, DESK), 1, 11, 1, NOW, walk_in_name="Juan")


# --- Closing finished bookings --------------------------------------------------------------

def test_finished_bookings_become_completed_or_no_show(db):
    played = add_booking(db, ANA, 1, THU, 6, 8)
    db.execute("UPDATE bookings SET checked_in_at = ?, checked_in_by = ? WHERE id = ?",
               ("2026-11-26 06:00:00", DESK, played))
    db.commit()
    missed = add_booking(db, BEN, 2, THU, 7, 9)
    playing = add_booking(db, ANA, 2, THU, 9, 11)           # not over yet
    gone = add_booking(db, BEN, 1, THU, 8, 9, status="cancelled")

    assert frontdesk.close_finished_bookings(db, NOW) == {"completed": 1, "no_show": 1}
    status = {r["id"]: r["status"] for r in db.execute("SELECT id, status FROM bookings")}
    assert (status[played], status[missed], status[playing], status[gone]) \
        == ("completed", "no_show", "confirmed", "cancelled")
    assert frontdesk.close_finished_bookings(db, NOW) == {"completed": 0, "no_show": 0}


def test_a_booking_ending_at_midnight_closes_the_next_day(db):
    late = add_booking(db, ANA, 1, THU, 22, 24)             # (if a location ever opened that late)
    assert frontdesk.close_finished_bookings(db, datetime(2026, 11, 26, 23, 59)) == \
        {"completed": 0, "no_show": 0}
    frontdesk.close_finished_bookings(db, datetime(2026, 11, 27, 0, 0))
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (late,)).fetchone()[0] == "no_show"


def test_any_page_request_closes_finished_bookings(db, db_path):
    """The request hook in __init__.py runs close_finished_bookings with the real clock."""
    old = add_booking(db, ANA, 1, "2020-01-01", 8, 9)       # long finished, still "confirmed"
    app = create_app()
    app.config["DATABASE"] = str(db_path)
    app.test_client().get("/login")
    assert db.execute("SELECT status FROM bookings WHERE id = ?", (old,)).fetchone()[0] == "no_show"
