"""
Day 3, step 1: availability, prices, search and booking rules.
Test data and the pretend "now" (Thu 26 Nov 2026, 10:00) are in conftest.py.

Dates used:
  THU = today, FRI = tomorrow (weekday), SAT = weekend,
  MON = Bonifacio Day (all locations ×1.25, but Alpha has its own ×0.80 promo)
"""
from datetime import date

import pytest

from app import booking, config
from app.booking import BookingError
from conftest import NOW, add_booking, user

THU, FRI, SAT, MON = date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 30)
LAST_DAY = date(2026, 12, 10)          # today + 14 days


def court(db, court_id):
    return booking.get_court(db, court_id)


def allowed(db, user_id, court_id, day, start, hours, at_counter=False):
    return booking.check_booking_allowed(db, user(db, user_id), court_id, day, start, hours,
                                         NOW, at_counter=at_counter)


# --- Prices -----------------------------------------------------------------------

def test_weekday_price(db):
    q = booking.quote(db, court(db, 1), FRI, 2)
    assert q["subtotal_cents"] == 100000          # ₱500 × 2
    assert q["multiplier"] == 1.0 and q["adjustment_name"] is None


def test_weekend_price(db):
    assert booking.quote(db, court(db, 1), SAT, 2)["subtotal_cents"] == 130000   # ₱650 × 2


def test_location_event_beats_holiday(db):
    q = booking.quote(db, court(db, 1), MON, 1)
    assert (q["adjustment_name"], q["subtotal_cents"]) == ("Alpha Promo", 40000)   # ₱500 × 0.80


def test_holiday_applies_where_no_local_event(db):
    q = booking.quote(db, court(db, 4), MON, 1)
    assert (q["adjustment_name"], q["subtotal_cents"]) == ("Bonifacio Day", 56250)  # ₱450 × 1.25


# --- Availability grid -------------------------------------------------------------

def slots(grid, court_id):
    row = next(r for r in grid["courts"] if r["court"]["id"] == court_id)
    return {s["hour"]: s["status"] for s in row["slots"]}


def test_today_grid_marks_past_booked_and_free(db):
    add_booking(db, 3, 1, THU.isoformat(), 14, 16)
    add_booking(db, 3, 1, THU.isoformat(), 17, 18, status="cancelled")
    grid = booking.day_availability(db, 1, THU, NOW)
    s = slots(grid, 1)
    assert grid["hours"] == list(range(6, 22))
    assert all(s[h] == "unavailable" for h in range(6, 11))   # 10:00 has already started
    assert s[11] == "free"
    assert s[14] == s[15] == "booked" and s[16] == "free"
    assert s[17] == "free"                                    # cancelled booking frees it


def test_grid_hides_turned_off_courts(db):
    grid = booking.day_availability(db, 1, FRI, NOW)
    assert [r["court"]["id"] for r in grid["courts"]] == [1, 2]   # tennis first; court 3 is off


def test_grid_beyond_booking_window_is_unavailable(db):
    assert set(slots(booking.day_availability(db, 1, LAST_DAY, NOW), 1).values()) == {"free"}
    too_far = booking.day_availability(db, 1, date(2026, 12, 11), NOW)
    assert set(slots(too_far, 1).values()) == {"unavailable"}


def test_grid_unknown_location(db):
    assert booking.day_availability(db, 99, FRI, NOW) is None


# --- Search across locations -----------------------------------------------------

def test_search_skips_taken_courts_and_groups_by_location(db):
    add_booking(db, 3, 1, FRI.isoformat(), 19, 20)            # overlaps 18–20
    results = booking.find_free_courts(db, FRI, 18, 2, NOW)
    found = {r["location_name"]: [c["court"]["id"] for c in r["courts"]] for r in results}
    assert found == {"Alpha": [2], "Bravo": [4]}
    assert results[0]["courts"][0]["quote"]["subtotal_cents"] == 80000   # ₱400 × 2


def test_search_sport_filter(db):
    add_booking(db, 3, 1, FRI.isoformat(), 18, 19)
    assert booking.find_free_courts(db, FRI, 18, 1, NOW, sport="tennis") == []
    pickleball = booking.find_free_courts(db, FRI, 18, 1, NOW, sport="pickleball")
    assert [r["location_name"] for r in pickleball] == ["Alpha", "Bravo"]


def test_search_respects_closing_time(db):
    assert booking.find_free_courts(db, FRI, 21, 2, NOW) == []   # would end at 11 PM


def test_search_rejects_bad_requests(db):
    with pytest.raises(BookingError, match="1 to 3 hours"):
        booking.find_free_courts(db, FRI, 10, 4, NOW)
    with pytest.raises(BookingError, match="already started"):
        booking.find_free_courts(db, THU, 9, 1, NOW)


# --- Rule checks -------------------------------------------------------------------

def test_valid_booking_is_allowed(db):
    assert allowed(db, 2, 1, FRI, 18, 2)["id"] == 1


def test_last_bookable_day_allowed_but_not_the_day_after(db):
    allowed(db, 2, 1, LAST_DAY, 18, 1)
    with pytest.raises(BookingError, match="up to 14 days ahead"):
        allowed(db, 2, 1, date(2026, 12, 11), 18, 1)


@pytest.mark.parametrize("day, start, message", [
    (THU, 9, "already started"),
    (THU, 10, "already started"),            # starts exactly now
    (date(2026, 11, 25), 18, "already passed"),
])
def test_past_times_rejected(db, day, start, message):
    with pytest.raises(BookingError, match=message):
        allowed(db, 2, 1, day, start, 1)


@pytest.mark.parametrize("hours", [0, 4])
def test_length_limits(db, hours):
    with pytest.raises(BookingError, match="1 to 3 hours"):
        allowed(db, 2, 1, FRI, 12, hours)


def test_unverified_customer_cannot_book(db):
    with pytest.raises(BookingError, match="verify"):
        allowed(db, 4, 1, FRI, 18, 1)


def test_turned_off_court_cannot_be_booked(db):
    with pytest.raises(BookingError, match="isn't available"):
        allowed(db, 2, 3, FRI, 18, 1)


def test_opening_hours(db):
    with pytest.raises(BookingError, match="Alpha is open 6 AM to 10 PM"):
        allowed(db, 2, 1, FRI, 21, 2)
    with pytest.raises(BookingError, match="open 6 AM"):
        allowed(db, 2, 1, FRI, 5, 1)


def test_overlap_rejected_but_touching_is_fine(db):
    add_booking(db, 3, 1, FRI.isoformat(), 18, 20)
    with pytest.raises(BookingError, match="already booked"):
        allowed(db, 2, 1, FRI, 19, 2)
    allowed(db, 2, 1, FRI, 16, 2)            # ends at 18, when the other starts
    allowed(db, 2, 1, FRI, 20, 1)            # starts at 20, when the other ends


def test_cancelled_booking_does_not_block(db):
    add_booking(db, 3, 1, FRI.isoformat(), 18, 20, status="cancelled")
    allowed(db, 2, 1, FRI, 18, 2)


def test_two_upcoming_bookings_limit(db):
    add_booking(db, 2, 2, FRI.isoformat(), 8, 9)
    add_booking(db, 2, 4, SAT.isoformat(), 8, 9)
    with pytest.raises(BookingError, match="already have 2 upcoming"):
        allowed(db, 2, 1, FRI, 18, 1)


def test_upcoming_limit_counts_in_progress_but_not_finished_or_cancelled(db):
    add_booking(db, 2, 2, THU.isoformat(), 6, 8)                       # ended 8 AM
    add_booking(db, 2, 2, SAT.isoformat(), 8, 9, status="cancelled")
    add_booking(db, 2, 4, THU.isoformat(), 9, 11)                      # still playing at 10
    allowed(db, 2, 1, FRI, 18, 1)                                      # only 1 counts
    add_booking(db, 2, 4, SAT.isoformat(), 12, 13)
    with pytest.raises(BookingError, match="upcoming"):
        allowed(db, 2, 1, FRI, 18, 1)                                  # now 2 count


def test_back_to_back_over_three_hours_rejected(db):
    add_booking(db, 2, 1, FRI.isoformat(), 14, 16)
    with pytest.raises(BookingError, match="Back-to-back"):
        allowed(db, 2, 1, FRI, 16, 2)        # 14–18 = 4 hours
    allowed(db, 2, 1, FRI, 16, 1)            # 14–17 = 3 hours is fine
    allowed(db, 2, 2, FRI, 16, 2)            # a different court is fine


def test_back_to_back_follows_a_chain(db, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPCOMING_BOOKINGS", 5)   # isolate this rule
    add_booking(db, 2, 1, FRI.isoformat(), 13, 14)
    add_booking(db, 2, 1, FRI.isoformat(), 15, 16)
    allowed(db, 2, 1, FRI, 14, 1)            # fills the gap: 13–16 = 3 hours
    add_booking(db, 2, 1, FRI.isoformat(), 12, 13)
    with pytest.raises(BookingError, match="Back-to-back"):
        allowed(db, 2, 1, FRI, 14, 1)        # 12–16 = 4 hours


def test_counter_bookings_are_today_only(db):
    allowed(db, 5, 1, THU, 12, 1, at_counter=True)
    with pytest.raises(BookingError, match="today only"):
        allowed(db, 5, 1, FRI, 12, 1, at_counter=True)


def test_counter_skips_customer_limits_but_not_double_booking(db):
    add_booking(db, 2, 2, FRI.isoformat(), 8, 9)
    add_booking(db, 2, 4, SAT.isoformat(), 8, 9)
    allowed(db, 2, 1, THU, 12, 1, at_counter=True)          # Ana at the counter: no limit
    add_booking(db, 3, 1, THU.isoformat(), 14, 15)
    with pytest.raises(BookingError, match="already booked"):
        allowed(db, 5, 1, THU, 14, 1, at_counter=True)


@pytest.mark.parametrize("hour, label", [(6, "6 AM"), (11, "11 AM"), (12, "12 PM"),
                                         (13, "1 PM"), (22, "10 PM"), (24, "12 AM")])
def test_hour_label(hour, label):
    assert booking.hour_label(hour) == label
