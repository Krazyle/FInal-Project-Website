"""
Day 4, step 6b: holidays and local events (app/events.py).
"Now" is Thu 26 Nov 2026, 10:00. Test data already has, on Mon 30 Nov:
  "Bonifacio Day"  all locations ×1.25 (id 1)
  "Alpha Promo"    Alpha only     ×0.80 (id 2)
Mia (7) manages Alpha, Max (8) manages Bravo. Alpha Tennis 1 is ₱500/hour.
"""
from datetime import date, datetime

import pytest

from app import booking, events, pricing
from app.analytics import revenue, utilization
from app.analytics.periods import get_period
from app.errors import EventError
from conftest import NOW, count, user

ADMIN, ANA, BEN, DESK, MGR_ALPHA, MGR_BRAVO = 1, 2, 3, 6, 7, 8
D = date.fromisoformat


def create(db, actor, name="Promo", start="2026-12-05", end="2026-12-06", multiplier=0.9, location_id=None):
    return events.create(db, user(db, actor), name, D(start), D(end), multiplier, NOW, location_id)


def row(db, adjustment_id):
    return db.execute("SELECT * FROM pricing_adjustments WHERE id = ?", (adjustment_id,)).fetchone()


# --- Creating ----------------------------------------------------------------------------

def test_admin_adds_a_holiday_and_an_event_anywhere(db):
    holiday = create(db, ADMIN, "Christmas Day", "2026-12-25", "2026-12-25", 1.25)
    bravo = create(db, ADMIN, "Bravo Open", location_id=2)
    assert (row(db, holiday)["location_id"], row(db, bravo)["location_id"]) == (None, 2)


def test_managers_events_are_always_at_their_own_location(db):
    # Asking for a holiday (None) or another location (2)...
    for asked, day in ((None, "2026-12-10"), (2, "2026-12-12")):
        e = create(db, MGR_ALPHA, start=day, end=day, location_id=asked)
        assert row(db, e)["location_id"] == 1   # ...always becomes an Alpha event


@pytest.mark.parametrize("actor", [DESK, ANA])
def test_front_desk_and_customers_cannot_add_price_changes(db, actor):
    with pytest.raises(EventError, match="can't manage"):
        create(db, actor, location_id=1)


@pytest.mark.parametrize("multiplier", [0, 0.0, 1, 2.5, 50])
def test_any_multiplier_of_zero_or_more_is_accepted(db, multiplier):
    create(db, ADMIN, multiplier=multiplier, location_id=1)       # no upper limit (decided)


@pytest.mark.parametrize("multiplier, message", [
    (-0.5, "can't be negative"), ("1.25", "as a number"), (True, "as a number"),
    (float("nan"), "as a number"), (float("inf"), "as a number"),
])
def test_bad_multipliers(db, multiplier, message):
    with pytest.raises(EventError, match=message):
        create(db, ADMIN, multiplier=multiplier)


@pytest.mark.parametrize("kw, message", [
    ({"name": " "}, "name"),
    ({"start": "2026-12-06", "end": "2026-12-05"}, "on or after the start"),
    ({"start": "2026-11-25", "end": "2026-11-27"}, "can't start in the past"),
    ({"location_id": 99}, "doesn't exist"),
])
def test_other_checks(db, kw, message):
    with pytest.raises(EventError, match=message):
        create(db, ADMIN, **kw)


def test_starting_today_is_allowed(db):
    create(db, ADMIN, start="2026-11-26", end="2026-11-26", location_id=1)


# --- Overlaps ---------------------------------------------------------------------------

def test_two_holidays_cannot_overlap(db):
    with pytest.raises(EventError, match="overlaps another holiday: Bonifacio Day"):
        create(db, ADMIN, "Long weekend", "2026-11-28", "2026-11-30", 1.1)


def test_two_events_at_one_location_cannot_overlap(db):
    with pytest.raises(EventError, match="event at this location: Alpha Promo"):
        create(db, MGR_ALPHA, "Clash", "2026-11-30", "2026-12-01")


def test_an_event_may_overlap_a_holiday_or_another_locations_event(db):
    create(db, MGR_BRAVO, "Bravo sale", "2026-11-30", "2026-11-30", 0.5)      # Bravo: only the holiday
    assert pricing.get_adjustment(db, 2, "2026-11-30")["name"] == "Bravo sale"  # local wins


# --- Editing, removing, ending early ---------------------------------------------------------

def test_edit_an_upcoming_one(db):
    e = create(db, MGR_ALPHA)
    events.update(db, user(db, MGR_ALPHA), e, "Bigger promo", D("2026-12-05"), D("2026-12-07"), 0.7, NOW)
    r = row(db, e)
    assert (r["name"], r["end_date"], r["multiplier"]) == ("Bigger promo", "2026-12-07", 0.7)


def test_edit_cannot_create_an_overlap(db):
    e = create(db, MGR_ALPHA)
    with pytest.raises(EventError, match="Alpha Promo"):
        events.update(db, user(db, MGR_ALPHA), e, "x", D("2026-11-29"), D("2026-11-30"), 1, NOW)


def test_started_or_past_ones_cannot_be_edited_or_removed(db):
    ongoing = events.create(db, user(db, ADMIN), "Week sale", D("2026-11-26"), D("2026-11-29"), 0.9,
                            NOW, location_id=2)
    later = datetime(2026, 11, 27, 9)                        # it has started by now
    with pytest.raises(EventError, match="can only be ended early"):
        events.update(db, user(db, ADMIN), ongoing, "x", D("2026-11-28"), D("2026-11-29"), 1, later)
    with pytest.raises(EventError, match="can only be ended early"):
        events.remove(db, user(db, ADMIN), ongoing, later)


def test_remove_an_upcoming_one(db):
    e = create(db, ADMIN, location_id=2)
    events.remove(db, user(db, ADMIN), e, NOW)
    assert row(db, e) is None


def test_end_early_makes_today_the_last_day(db):
    e = events.create(db, user(db, ADMIN), "Week sale", D("2026-11-26"), D("2026-11-29"), 0.9,
                      NOW, location_id=1)
    events.end_early(db, user(db, MGR_ALPHA), e, NOW)
    assert row(db, e)["end_date"] == "2026-11-26"
    assert pricing.get_adjustment(db, 1, "2026-11-27") is None            # normal price tomorrow
    with pytest.raises(EventError, match="already ends today"):
        events.end_early(db, user(db, MGR_ALPHA), e, NOW)


def test_only_a_happening_one_can_be_ended_early(db):
    with pytest.raises(EventError, match="happening now"):
        events.end_early(db, user(db, ADMIN), 1, NOW)                     # Bonifacio Day is upcoming


@pytest.mark.parametrize("actor, adjustment_id", [(MGR_ALPHA, 1), (MGR_BRAVO, 2)])
def test_managers_cannot_change_holidays_or_other_locations(db, actor, adjustment_id):
    with pytest.raises(EventError, match="can't change"):
        events.remove(db, user(db, actor), adjustment_id, NOW)


# --- Listing -------------------------------------------------------------------------------

def test_lists_show_what_each_person_may_do(db):
    mine = events.list_for(db, user(db, MGR_ALPHA), NOW)
    assert [(r["name"], r["location_name"], r["can_edit"]) for r in mine] == [
        ("Bonifacio Day", "All locations", False), ("Alpha Promo", "Alpha", True)]
    assert len(events.list_for(db, user(db, MGR_BRAVO), NOW)) == 1        # just the holiday
    assert all(r["can_edit"] for r in events.list_for(db, user(db, ADMIN), NOW))


def test_past_ones_are_hidden_unless_asked_for(db):
    later = datetime(2026, 12, 2, 9)
    assert events.list_for(db, user(db, ADMIN), later) == []
    past = events.list_for(db, user(db, ADMIN), later, include_past=True)
    assert {r["status"] for r in past} == {"past"} and not any(r["can_edit"] for r in past)


# --- A free day, end to end ---------------------------------------------------------------

def test_a_free_day_books_at_zero_and_still_counts_as_a_used_court(db):
    create(db, MGR_ALPHA, "Free play day", "2026-12-05", "2026-12-05", 0)
    booking_id, b = booking.create_booking(db, user(db, BEN), 1, D("2026-12-05"), 9, 2, NOW)
    assert (b["subtotal_cents"], b["total_cents"], b["charge_cents"]) == (0, 0, 0)
    assert count(db, "payments") == 0                       # Ben has no payment method: none needed
    db.execute("UPDATE bookings SET status = 'completed' WHERE id = ?", (booking_id,))
    db.commit()
    day = get_period("custom", D("2026-12-06"), D("2026-12-05"), D("2026-12-05"))
    assert revenue.summary(db, day, 1)["revenue_cents"] == 0
    assert utilization.summary(db, day, 1)["occupied_hours"] == 2
