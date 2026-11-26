"""
Day 4, step 6d: adding courts, names and prices (app/courts.py), and the
guard against the price changing during checkout (booking.check_expected_total).
"Now" is Thu 26 Nov 2026, 10:00. Alpha Tennis 1 (court 1) is ₱500 weekdays / ₱650 weekends.
"""
from datetime import date, datetime

import pytest

from app import booking, coupons, courts, frontdesk
from app.analytics import utilization
from app.analytics.periods import get_period
from app.errors import BookingError, CourtError
from conftest import NOW, count, user

ADMIN, ANA, DESK, MGR_ALPHA = 1, 2, 6, 7
FRI = date(2026, 11, 27)
LATER = datetime(2026, 11, 26, 10, 5)


def add(db, actor=ADMIN, name="Pickleball 2", location_id=1, sport="pickleball", **kw):
    return courts.add_court(db, user(db, actor), location_id, name, sport, kw.get("is_indoor", True),
                            kw.get("weekday", 45000), kw.get("weekend", 60000), NOW)


# --- Adding courts ---------------------------------------------------------------------

def test_admin_adds_a_court_that_can_be_booked_right_away(db):
    c = add(db)
    row = db.execute("SELECT * FROM courts WHERE id = ?", (c,)).fetchone()
    assert (row["name"], row["is_active"], row["created_at"]) == ("Pickleball 2", 1, "2026-11-26 10:00:00")
    _, b = booking.create_booking(db, user(db, ANA), c, FRI, 18, 1, NOW)
    assert b["total_cents"] == 45000
    assert courts.history(db, c)[0]["action"] == "created"


def test_a_new_court_only_counts_toward_utilization_from_when_it_was_added(db):
    c = add(db)
    today = get_period("today", date(2026, 11, 26))
    by_court = {r["court_id"]: r["open_hours"] for r in utilization.by_court(db, today, 1)}
    assert by_court[c] == 12                        # 10 AM – 10 PM, not the whole day


@pytest.mark.parametrize("actor", [MGR_ALPHA, DESK])
def test_only_the_admin_adds_courts(db, actor):
    with pytest.raises(CourtError, match="Only the admin"):
        add(db, actor)


@pytest.mark.parametrize("kw, message", [
    ({"name": " "}, "Give the court a name"),
    ({"sport": "badminton"}, "tennis or pickleball"),
    ({"weekday": 0}, "weekday rate must be a positive"),
    ({"weekend": 450.5}, "weekend rate must be a positive"),
    ({"location_id": 99}, "location doesn't exist"),
    ({"name": "Tennis 1"}, "already has a court called Tennis 1"),
])
def test_add_court_checks(db, kw, message):
    with pytest.raises(CourtError, match=message):
        add(db, **kw)
    assert count(db, "courts") == 4


def test_the_same_name_is_fine_at_another_location(db):
    add(db, name="Tennis 1", location_id=2, sport="tennis")


# --- Names and prices --------------------------------------------------------------------

def test_price_change_applies_to_new_bookings_only(db):
    booking_id, before = booking.create_booking(db, user(db, ANA), 1, FRI, 18, 1, NOW)
    diff = courts.update_court(db, user(db, ADMIN), 1, LATER, weekday_rate_cents=55000)
    assert diff == {"weekday_rate_cents": [50000, 55000]}
    assert booking.quote(db, booking.get_court(db, 1), FRI, 1)["subtotal_cents"] == 55000
    kept = db.execute("SELECT total_cents FROM bookings WHERE id = ?", (booking_id,)).fetchone()[0]
    assert (before["total_cents"], kept) == (50000, 50000)          # Ana keeps her price


def test_rename_and_its_checks(db):
    courts.update_court(db, user(db, ADMIN), 1, LATER, name="Centre Court")
    with pytest.raises(CourtError, match="already has a court called Pickleball 1"):
        courts.update_court(db, user(db, ADMIN), 1, LATER, name="Pickleball 1")
    with pytest.raises(CourtError, match="Nothing was changed"):
        courts.update_court(db, user(db, ADMIN), 1, LATER, name="Centre Court")


@pytest.mark.parametrize("field, value", [("sport", "pickleball"), ("location_id", 2), ("is_indoor", 1)])
def test_sport_location_and_indoor_cannot_change(db, field, value):
    with pytest.raises(CourtError, match="add a new court and turn this one off"):
        courts.update_court(db, user(db, ADMIN), 1, LATER, **{field: value})


def test_only_the_admin_changes_prices(db):
    with pytest.raises(CourtError, match="Only the admin"):
        courts.update_court(db, user(db, MGR_ALPHA), 1, LATER, weekday_rate_cents=1)


def test_history_includes_edits_and_turning_off_and_on(db):
    courts.update_court(db, user(db, ADMIN), 2, LATER, weekend_rate_cents=60000)
    courts.turn_off_court(db, user(db, MGR_ALPHA), 2, "Net broke", datetime(2026, 11, 26, 11))
    courts.turn_on_court(db, user(db, MGR_ALPHA), 2, datetime(2026, 11, 26, 12))
    assert [h["action"] for h in courts.history(db, 2)] == ["turned on", "turned off", "edited"]


def test_list_courts(db):
    assert [c["name"] for c in courts.list_courts(db, 1)] == ["Tennis 1", "Tennis 2", "Pickleball 1"]
    assert len(courts.list_courts(db)) == 4


# --- The price changing during checkout -------------------------------------------------------

def test_a_price_rise_during_checkout_is_refused_not_charged(db):
    shown = booking.price_breakdown(db, user(db, ANA), booking.get_court(db, 1), FRI, 2, NOW)
    assert shown["total_cents"] == 100000                            # the checkout page shows ₱1,000
    courts.update_court(db, user(db, ADMIN), 1, LATER, weekday_rate_cents=60000)   # meanwhile...
    with pytest.raises(BookingError, match="it's now ₱1,200 instead of ₱1,000"):
        booking.create_booking(db, user(db, ANA), 1, FRI, 18, 2, LATER,
                               expected_total_cents=shown["total_cents"])
    assert count(db, "bookings") == count(db, "payments") == 0       # nothing charged
    booking.create_booking(db, user(db, ANA), 1, FRI, 18, 2, LATER, expected_total_cents=120000)


def test_a_coupon_edited_during_checkout_is_caught_too(db):
    c = coupons.create_coupon(db, user(db, ADMIN), NOW, code="SAVE20", discount_type="percent",
                              discount_value=20)
    shown = booking.price_breakdown(db, user(db, ANA), booking.get_court(db, 1), FRI, 1, NOW,
                                    coupon_code="SAVE20")
    coupons.update_coupon(db, user(db, ADMIN), c, LATER, discount_value=10)
    with pytest.raises(BookingError, match="price changed"):
        booking.create_booking(db, user(db, ANA), 1, FRI, 18, 1, LATER, coupon_code="SAVE20",
                               expected_total_cents=shown["total_cents"])


def test_the_counter_is_protected_too(db):
    courts.update_court(db, user(db, ADMIN), 1, LATER, weekday_rate_cents=60000)
    with pytest.raises(BookingError, match="price changed"):
        frontdesk.book_walk_in(db, user(db, DESK), 1, 15, 1, LATER, walk_in_name="Juan",
                               expected_total_cents=50000)
    assert count(db, "bookings") == 0
