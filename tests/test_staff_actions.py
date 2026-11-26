"""
Day 3, step 5: staff credits and turning a court off/on.
"Now" is Thu 26 Nov 2026, 10:00 (see conftest.py). Mia (7) manages Alpha.
"""
from datetime import date, datetime

import pytest

from app import booking, cancellations, courts, credits
from app.errors import BookingError, CourtError, CreditError, RuleError
from conftest import NOW, add_booking, count, user

THU, FRI = "2026-11-26", "2026-11-27"
ADMIN, ANA, BEN, WALK_IN, DESK, MGR_ALPHA = 1, 2, 3, 5, 6, 7


# --- Staff credits ---------------------------------------------------------------

def credit_row(db, row_id):
    return tuple(db.execute(
        "SELECT user_id, amount_cents, reason, location_id, note, created_by, booking_id "
        "FROM credit_transactions WHERE id = ?", (row_id,)).fetchone())


def test_manager_credit_is_recorded_at_their_location(db):
    row = credits.give_staff_credit(db, user(db, MGR_ALPHA), ANA, 50000, "Lights went out", NOW,
                                    location_id=2)          # ignored: managers give at their own
    assert credit_row(db, row) == (ANA, 50000, "staff_credit", 1, "Lights went out", MGR_ALPHA, None)
    assert credits.balance(db, ANA) == 50000


def test_admin_credit_for_the_whole_business_or_a_location(db):
    whole = credits.give_staff_credit(db, user(db, ADMIN), ANA, 10000, "Loyalty thank-you", NOW)
    at_bravo = credits.give_staff_credit(db, user(db, ADMIN), ANA, 20000, "Bravo outage", NOW,
                                         location_id=2)
    assert (credit_row(db, whole)[3], credit_row(db, at_bravo)[3]) == (None, 2)
    with pytest.raises(CreditError, match="location doesn't exist"):
        credits.give_staff_credit(db, user(db, ADMIN), ANA, 100, "x", NOW, location_id=99)


def test_there_is_no_maximum(db):
    credits.give_staff_credit(db, user(db, MGR_ALPHA), ANA, 10_000_000_00, "Big goodwill", NOW)
    assert credits.balance(db, ANA) == 10_000_000_00


@pytest.mark.parametrize("actor", [DESK, ANA])
def test_only_managers_and_admins_give_credit(db, actor):
    with pytest.raises(CreditError, match="Only managers and admins"):
        credits.give_staff_credit(db, user(db, actor), ANA, 100, "x", NOW)


@pytest.mark.parametrize("amount", [0, -100, 10.5, True, "100"])
def test_amount_must_be_positive_centavos(db, amount):
    with pytest.raises(CreditError, match="positive amount"):
        credits.give_staff_credit(db, user(db, MGR_ALPHA), ANA, amount, "x", NOW)


def test_a_note_is_required(db):
    with pytest.raises(CreditError, match="say why"):
        credits.give_staff_credit(db, user(db, MGR_ALPHA), ANA, 100, "   ", NOW)


@pytest.mark.parametrize("recipient", [WALK_IN, DESK, ADMIN, 99])
def test_credit_only_goes_to_customer_accounts(db, recipient):
    with pytest.raises(CreditError, match="customer account"):
        credits.give_staff_credit(db, user(db, MGR_ALPHA), recipient, 100, "x", NOW)
    assert count(db, "credit_transactions") == 0


def test_staff_credit_is_spent_on_the_next_booking(db):
    credits.give_staff_credit(db, user(db, MGR_ALPHA), BEN, 100000, "Apology", NOW)
    _, b = booking.create_booking(db, user(db, BEN), 1, date(2026, 11, 27), 18, 2, NOW)
    assert (b["credits_used_cents"], b["charge_cents"]) == (100000, 0)


# --- Turning a court off and on ---------------------------------------------------------

def status_of(db, booking_id):
    return tuple(db.execute("SELECT status, cancel_source, refund_percent, cancel_reason "
                            "FROM bookings WHERE id = ?", (booking_id,)).fetchone())


def test_turning_a_court_off_cancels_its_upcoming_bookings_with_full_refunds(db):
    later_today = add_booking(db, ANA, 1, THU, 14, 15)       # starts in 4 hours
    tomorrow = add_booking(db, BEN, 1, FRI, 18, 20)
    playing = add_booking(db, BEN, 1, THU, 9, 11)            # in progress: left alone
    other_court = add_booking(db, ANA, 2, FRI, 18, 19)       # different court: left alone

    result = courts.turn_off_court(db, user(db, ADMIN), 1, "Resurfacing", NOW)

    assert result == {"cancelled": 2, "refunded_cents": 100000}      # 2 × ₱500, both 100%
    for b in (later_today, tomorrow):
        assert status_of(db, b) == ("cancelled", "business", 100, "Court closed: Resurfacing")
    assert status_of(db, playing)[0] == status_of(db, other_court)[0] == "confirmed"
    assert db.execute("SELECT is_active FROM courts WHERE id = 1").fetchone()[0] == 0
    assert (credits.balance(db, ANA), credits.balance(db, BEN)) == (50000, 50000)


def test_shared_walk_in_bookings_get_cash_back_when_the_court_closes(db):
    b = add_booking(db, WALK_IN, 1, THU, 14, 15, created_by=DESK)
    courts.turn_off_court(db, user(db, ADMIN), 1, "Net broke", NOW)
    assert db.execute("SELECT amount_cents FROM cash_refunds WHERE booking_id = ?", (b,)).fetchone()[0] == 50000


def test_a_turned_off_court_cannot_be_booked_until_turned_on(db):
    courts.turn_off_court(db, user(db, ADMIN), 1, "Repairs", NOW)
    with pytest.raises(BookingError, match="isn't available"):
        booking.check_booking_allowed(db, user(db, ANA), 1, date(2026, 11, 27), 18, 1, NOW)
    courts.turn_on_court(db, user(db, ADMIN), 1, NOW)
    booking.check_booking_allowed(db, user(db, ANA), 1, date(2026, 11, 27), 18, 1, NOW)


def test_manager_turns_their_own_courts_off_and_on(db):
    later_today = add_booking(db, ANA, 1, THU, 14, 15)
    result = courts.turn_off_court(db, user(db, MGR_ALPHA), 1, "Flooded", NOW)
    assert result["cancelled"] == 1
    assert status_of(db, later_today)[:3] == ("cancelled", "business", 100)
    courts.turn_on_court(db, user(db, MGR_ALPHA), 1, NOW)


def test_manager_cannot_touch_another_locations_courts(db):
    with pytest.raises(CourtError, match="your own location"):
        courts.turn_off_court(db, user(db, MGR_ALPHA), 4, "x", NOW)          # Bravo's court
    courts.turn_off_court(db, user(db, ADMIN), 4, "Repairs", NOW)          # the admin can
    with pytest.raises(CourtError, match="your own location"):
        courts.turn_on_court(db, user(db, MGR_ALPHA), 4, NOW)


@pytest.mark.parametrize("actor", [DESK, ANA])
def test_front_desk_and_customers_cannot_turn_courts_off(db, actor):
    with pytest.raises(CourtError, match="Only managers and admins"):
        courts.turn_off_court(db, user(db, actor), 1, "x", NOW)


def test_turning_off_needs_a_reason_and_a_change(db):
    with pytest.raises(CourtError, match="give a reason"):
        courts.turn_off_court(db, user(db, ADMIN), 1, " ", NOW)
    with pytest.raises(CourtError, match="already off"):
        courts.turn_off_court(db, user(db, ADMIN), 3, "x", NOW)       # court 3 is already off
    with pytest.raises(CourtError, match="already on"):
        courts.turn_on_court(db, user(db, ADMIN), 1, NOW)


def test_turning_off_is_all_or_nothing(db, monkeypatch):
    """If cancelling the 2nd booking fails, the 1st isn't cancelled and the court stays on."""
    first = add_booking(db, ANA, 1, THU, 14, 15)
    second = add_booking(db, BEN, 1, FRI, 18, 20)
    real_cancel = courts.cancel_within_transaction
    calls = []

    def fail_on_second(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("simulated crash halfway")
        return real_cancel(*args, **kwargs)

    monkeypatch.setattr(courts, "cancel_within_transaction", fail_on_second)
    with pytest.raises(RuntimeError):
        courts.turn_off_court(db, user(db, ADMIN), 1, "Repairs", NOW)

    assert status_of(db, first)[0] == status_of(db, second)[0] == "confirmed"
    assert db.execute("SELECT is_active FROM courts WHERE id = 1").fetchone()[0] == 1
    assert count(db, "credit_transactions") == 0
    assert count(db, "court_status_changes") == 1          # only court 3's row from the test data
    assert courts.status_mismatches(db) == []


def test_history_records_every_change_and_stays_in_sync(db):
    courts.turn_off_court(db, user(db, MGR_ALPHA), 1, "Net broke", NOW)
    courts.turn_on_court(db, user(db, ADMIN), 1, datetime(2026, 11, 27, 6), reason="Net replaced")
    rows = [tuple(r) for r in db.execute(
        "SELECT is_active, changed_at, changed_by, reason FROM court_status_changes "
        "WHERE court_id = 1 ORDER BY id")]
    assert rows == [(0, "2026-11-26 10:00:00", MGR_ALPHA, "Net broke"),
                    (1, "2026-11-27 06:00:00", ADMIN, "Net replaced")]
    assert courts.status_mismatches(db) == []


def test_mismatch_check_finds_a_court_changed_outside_courts_py(db):
    db.execute("UPDATE courts SET is_active = 0 WHERE id = 2")      # skipping courts.py
    db.commit()
    assert [r["id"] for r in courts.status_mismatches(db)] == [2]


def test_every_rule_error_is_a_RuleError(db):
    """Pages can catch any rule failure with one `except RuleError`."""
    for error in (BookingError, CourtError, CreditError):
        assert issubclass(error, RuleError)
    with pytest.raises(RuleError):
        cancellations.cancel_booking(db, 999, user(db, ANA), NOW)
