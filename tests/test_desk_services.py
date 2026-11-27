"""
Day 6 step 1: the service functions added for the front desk pages.

"Now" is Thu 26 Nov 2026, 10:00 (conftest.py). Alpha (location 1): Tennis 1
(court 1, ₱500/hour weekdays), Pickleball 1 (court 2, ₱400). Bravo: court 4.
Front desk (6) and manager Mia (7) work at Alpha, manager Max (8) at Bravo.
Ana (2) is ana@t.example; Cara (4) isn't verified; 5 is the shared walk-in account.

Refund figures, all on a ₱500 booking (cancellations.py):
  Fri 2 PM  (28 hours away)  for the customer 100% = ₱500, business 100%
  Thu 4 PM  (6 hours away)   for the customer  50% = ₱250, business 100%
  Thu 10 AM (under way)      for the customer: not allowed, business 100%
"""
from datetime import date, datetime

import pytest

from app import booking, cancellations, frontdesk
from app.errors import BookingError
from conftest import NOW, add_booking, add_coupon, add_credit, user

THU, FRI = "2026-11-26", "2026-11-27"
ADMIN, ANA, BEN, CARA, WALK_IN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 4, 5, 6, 7, 8


def slot(grid, court_id, hour):
    row = next(r for r in grid["courts"] if r["court"]["id"] == court_id)
    return next(s["status"] for s in row["slots"] if s["hour"] == hour)


# --- The walk-in grid: the hour under way can still be sold ---------------------------------

@pytest.mark.parametrize("now, online, counter", [
    (datetime(2026, 11, 26, 10, 0), "unavailable", "free"),     # 10-11 just started
    (datetime(2026, 11, 26, 10, 59), "unavailable", "free"),
    (datetime(2026, 11, 26, 11, 0), "unavailable", "unavailable"),   # 10-11 is over
])
def test_the_counter_grid_offers_the_hour_under_way(db, now, online, counter):
    day = now.date()
    assert slot(booking.day_availability(db, 1, day, now), 1, 10) == online
    assert slot(booking.day_availability(db, 1, day, now, at_counter=True), 1, 10) == counter


def test_the_counter_grid_matches_what_book_walk_in_allows(db):
    """Every hour the counter grid calls free can really be booked at the counter."""
    grid = booking.day_availability(db, 1, NOW.date(), NOW, at_counter=True)
    free = [h["hour"] for h in grid["courts"][0]["slots"] if h["status"] == "free"]
    assert free[0] == 10 and free[-1] == 21
    for hour in (9, 10):
        if hour in free:
            frontdesk.book_walk_in(db, user(db, DESK), 1, hour, 1, NOW, walk_in_name="Juan")
        else:
            with pytest.raises(BookingError, match="already started or passed"):
                frontdesk.book_walk_in(db, user(db, DESK), 1, hour, 1, NOW, walk_in_name="Juan")


# --- Finding a booking ----------------------------------------------------------------------

@pytest.fixture
def some_bookings(db):
    db.execute("UPDATE users SET phone = '09170000002' WHERE id = ?", (ANA,))
    db.commit()
    ids = {
        "ana_fri": add_booking(db, ANA, 1, FRI, 14, 15),
        "ana_now": add_booking(db, ANA, 2, THU, 10, 11),                 # under way: still shown
        "ana_done": add_booking(db, ANA, 1, THU, 8, 9),                  # ended: hidden
        "ana_cancelled": add_booking(db, ANA, 1, FRI, 16, 17, status="cancelled"),
        "ana_bravo": add_booking(db, ANA, 4, FRI, 14, 15),               # other location
        "ben_fri": add_booking(db, BEN, 1, FRI, 8, 9),
    }
    ids["juan"] = frontdesk.book_walk_in(db, user(db, DESK), 2, 15, 1, NOW,
                                         walk_in_name="Juan %_Cruz", walk_in_phone="09175550001")[0]
    return ids


def found(db, text, actor=DESK):
    return [r["id"] for r in frontdesk.find_bookings(db, user(db, actor), text, NOW)]


def test_find_by_name_email_or_phone_soonest_first(db, some_bookings):
    b = some_bookings
    expected = [b["ana_now"], b["ana_fri"]]            # Thu 10 AM, then Fri 2 PM
    assert found(db, "ana") == expected                # part of the name, any case
    assert found(db, "ANA@t.example") == expected
    assert found(db, "0917 000 0002") == expected
    assert found(db, "+63 917 000 0002") == expected


def test_find_by_booking_number(db, some_bookings):
    ben = some_bookings["ben_fri"]
    assert found(db, str(ben)) == [ben]
    assert found(db, f"#{ben}") == [ben]


def test_find_walk_ins_by_the_name_typed_at_the_counter(db, some_bookings):
    assert found(db, "juan") == [some_bookings["juan"]]
    assert found(db, "09175550001") == [some_bookings["juan"]]


def test_wildcards_typed_in_the_box_match_themselves(db, some_bookings):
    """% and _ are wildcards in SQL LIKE; typed in the box, they mean the characters."""
    assert found(db, "%") == [some_bookings["juan"]]       # only Juan's name has a %
    assert found(db, "%_") == [some_bookings["juan"]]
    assert found(db, "_") == [some_bookings["juan"]]


def test_find_leaves_out_ended_cancelled_and_other_locations(db, some_bookings):
    b = some_bookings
    assert found(db, "ana", actor=MGR_BRAVO) == [b["ana_bravo"]]
    assert found(db, str(b["ana_bravo"])) == []                    # Bravo's, asked at Alpha
    assert found(db, str(b["ana_done"])) == []
    assert found(db, str(b["ana_cancelled"])) == []


def test_find_needs_something_typed_and_staff(db):
    with pytest.raises(BookingError, match="Type a booking number"):
        frontdesk.find_bookings(db, user(db, DESK), "  ", NOW)
    with pytest.raises(BookingError, match="Only front desk staff"):
        frontdesk.find_bookings(db, user(db, ANA), "ana", NOW)


def test_find_shows_at_most_the_limit(db, monkeypatch):
    monkeypatch.setattr(frontdesk, "MATCHES_SHOWN", 2)
    for hour in (12, 13, 14):
        add_booking(db, ANA, 1, FRI, hour, hour + 1)
    assert len(found(db, "ana")) == 2


# --- One booking for the desk ----------------------------------------------------------------

def test_booking_for_desk_only_at_your_own_location(db, some_bookings):
    juan = some_bookings["juan"]
    row = frontdesk.booking_for_desk(db, user(db, DESK), juan)
    assert (row["customer_name"], row["customer_phone"], row["owner_role"]) == \
        ("Juan %_Cruz", "09175550001", "walk_in")
    assert frontdesk.booking_for_desk(db, user(db, MGR_ALPHA), juan) is not None
    assert frontdesk.booking_for_desk(db, user(db, MGR_BRAVO), juan) is None
    assert frontdesk.booking_for_desk(db, user(db, ANA), juan) is None
    assert frontdesk.booking_for_desk(db, user(db, ADMIN), juan) is not None
    assert frontdesk.booking_for_desk(db, user(db, DESK), 9999) is None


# --- Finding a customer's account for a walk-in ---------------------------------------------------

def test_find_customer_by_email_or_phone(db):
    db.execute("UPDATE users SET phone = '09170000002' WHERE id = ?", (ANA,))
    db.commit()
    assert frontdesk.find_customer(db, " Ana@T.example ")["id"] == ANA
    assert frontdesk.find_customer(db, "0917-000-0002")["id"] == ANA


@pytest.mark.parametrize("typed, message", [
    ("", "Enter the customer's email"),
    ("nobody@t.example", "No customer account"),
    ("desk@t.example", "No customer account"),        # staff aren't customers
    ("walkin@t.example", "No customer account"),      # nor is the shared walk-in account
])
def test_find_customer_refuses(db, typed, message):
    with pytest.raises(BookingError, match=message):
        frontdesk.find_customer(db, typed)


def test_a_turned_off_account_is_not_found(db):
    db.execute("UPDATE users SET is_active = 0 WHERE id = ?", (ANA,))
    db.commit()
    with pytest.raises(BookingError, match="No customer account"):
        frontdesk.find_customer(db, "ana@t.example")


# --- The walk-in price shown before taking cash --------------------------------------------------

def test_walk_in_summary_for_the_shared_account(db):
    s = frontdesk.walk_in_summary(db, user(db, DESK), 1, 15, 2, NOW)
    b = s["breakdown"]
    assert (s["court"]["name"], b["total_cents"], b["credits_used_cents"], b["charge_cents"]) == \
        ("Tennis 1", 100000, 0, 100000)                 # 2 × ₱500, all cash
    assert s["coupon_error"] is None


def test_walk_in_summary_with_an_account_uses_credit_and_coupon(db):
    add_credit(db, ANA, 30000)
    add_coupon(db, "SAVE", "percent", 10)
    s = frontdesk.walk_in_summary(db, user(db, DESK), 1, 15, 1, NOW, customer=user(db, ANA),
                                  coupon_code="SAVE")
    b = s["breakdown"]
    # ₱500 − 10% = ₱450 total; ₱300 credit; ₱150 cash
    assert (b["total_cents"], b["credits_used_cents"], b["charge_cents"]) == (45000, 30000, 15000)


def test_walk_in_summary_agrees_with_the_booking(db):
    """The cash shown is the cash book_walk_in records (same checks, same price)."""
    add_credit(db, ANA, 30000)
    shown = frontdesk.walk_in_summary(db, user(db, DESK), 1, 15, 1, NOW, customer=user(db, ANA))
    _, booked = frontdesk.book_walk_in(db, user(db, DESK), 1, 15, 1, NOW, customer=user(db, ANA),
                                       expected_total_cents=shown["breakdown"]["total_cents"])
    assert booked["cash_cents"] == shown["breakdown"]["charge_cents"] == 20000


def test_a_bad_coupon_is_explained_not_fatal(db):
    s = frontdesk.walk_in_summary(db, user(db, DESK), 1, 15, 1, NOW, customer=user(db, ANA),
                                  coupon_code="NOPE")
    assert s["coupon_error"] and s["breakdown"]["total_cents"] == 50000


@pytest.mark.parametrize("actor, customer, court, message", [
    (MGR_BRAVO, None, 1, "your own location"),
    (DESK, CARA, 1, "verify"),
    (DESK, None, 3, "isn't available"),                  # Tennis 2 is turned off
])
def test_walk_in_summary_refuses_what_booking_would(db, actor, customer, court, message):
    with pytest.raises(BookingError, match=message):
        frontdesk.walk_in_summary(db, user(db, actor), court, 15, 1, NOW,
                                  customer=user(db, customer) if customer else None)


# --- Staff cancel options --------------------------------------------------------------------

def refunds(db, booking_id, actor=DESK):
    options = cancellations.staff_options(db, booking_id, user(db, actor), NOW)
    return {source: o["refund"]["refund_cents"] if "refund" in o else o["error"][:30]
            for source, o in options.items()}


def test_staff_options_follow_the_refund_rules(db):
    fri = add_booking(db, ANA, 1, FRI, 14, 15)
    later = add_booking(db, ANA, 1, THU, 16, 17)
    now_on = add_booking(db, ANA, 2, THU, 10, 11)
    assert refunds(db, fri) == {"staff_for_customer": 50000, "business": 50000}
    assert refunds(db, later) == {"staff_for_customer": 25000, "business": 50000}
    assert refunds(db, now_on) == {"staff_for_customer": "This booking has already start",
                                   "business": 50000}


def test_staff_options_refuse_other_locations(db):
    bravo = add_booking(db, ANA, 4, FRI, 14, 15)
    assert set(refunds(db, bravo).values()) == {"You can only cancel bookings a"}


def test_a_walk_in_without_an_account_is_refunded_in_cash(db):
    juan, _ = frontdesk.book_walk_in(db, user(db, DESK), 1, 15, 1, NOW, walk_in_name="Juan")
    options = cancellations.staff_options(db, juan, user(db, DESK), NOW)
    assert options["business"]["refund"]["refund_type"] == "cash"
