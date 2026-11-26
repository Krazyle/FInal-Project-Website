"""
Front desk: today's list, check-in, walk-ins, and closing finished bookings.

Who can use it: front desk and managers at their own location, and the
admin anywhere.

Check-in window: from CHECK_IN_OPENS_MINUTES_BEFORE (30) minutes before the
start until the end of the slot. A check-in can be undone until the end.

Walk-ins: booked at the counter for TODAY and paid in cash.
  * with an account:    booked under their own account; their credits are
                        used first and they may use a coupon. The 2-upcoming
                        and back-to-back limits are left to the front desk.
  * without an account: booked under the shared walk-in account with their
                        name (required) and phone; no coupons, no credits.
  Walk-ins are checked in straight away when the check-in window is open,
  since they're standing at the counter.

Closing finished bookings: once a booking's slot has ended it becomes
"completed" if the customer was checked in, otherwise "no_show". See
close_finished_bookings().
"""
from datetime import datetime, time, timedelta

from . import config
from .booking import (booking_end, booking_start, check_booking_allowed, check_expected_total,
                      get_booking, price_breakdown, save_booking)
from .db import write_transaction
from .errors import BookingError
from .timeutil import format_ts
from .users import PHONE_PATTERN, normalize_phone

DESK_ROLES = ("front_desk", "manager", "admin")


def _check_staff_at(actor, location_id):
    if actor["role"] not in DESK_ROLES:
        raise BookingError("Only front desk staff, managers and admins can do this.")
    if actor["role"] != "admin" and actor["location_id"] != location_id:
        raise BookingError("You can only do this at your own location.")


def check_in_opens(row):
    return booking_start(row) - timedelta(minutes=config.CHECK_IN_OPENS_MINUTES_BEFORE)


def clock(dt):
    """datetime -> '9:30 AM'."""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


# --- Today's list --------------------------------------------------------------

def todays_bookings(db, location_id, now):
    """
    Today's active bookings at one location, in time order, with who to
    expect (the walk-in's own name and phone for the shared account) and
    what the front desk can do with each one right now.
    """
    rows = db.execute(
        """
        SELECT b.*, c.name AS court_name, c.sport, c.location_id,
               COALESCE(b.walk_in_name, u.full_name) AS customer_name,
               COALESCE(b.walk_in_phone, u.phone)    AS customer_phone,
               u.role AS owner_role
        FROM bookings b
        JOIN courts c ON c.id = b.court_id
        JOIN users u  ON u.id = b.user_id
        WHERE c.location_id = ? AND b.booking_date = ? AND b.status <> 'cancelled'
        ORDER BY b.start_hour, c.name
        """,
        (location_id, now.date().isoformat()),
    ).fetchall()

    result = []
    for row in rows:
        item = dict(row)
        open_now = row["status"] == "confirmed" and check_in_opens(row) <= now < booking_end(row)
        item["can_check_in"] = open_now and row["checked_in_at"] is None
        item["can_undo"] = open_now and row["checked_in_at"] is not None
        item["is_walk_in"] = row["created_by"] != row["user_id"]
        result.append(item)
    return result


# --- Check-in and undo ----------------------------------------------------------

def _load_for_desk(db, booking_id, actor):
    row = get_booking(db, booking_id)
    if row is None:
        raise BookingError("That booking wasn't found.")
    _check_staff_at(actor, row["location_id"])
    if row["status"] != "confirmed":
        raise BookingError(f"This booking is {row['status'].replace('_', '-')}.")
    return row


def check_in(db, booking_id, actor, now):
    with write_transaction(db):
        row = _load_for_desk(db, booking_id, actor)
        if row["checked_in_at"] is not None:
            raise BookingError("This customer is already checked in.")
        if now < check_in_opens(row):
            raise BookingError(f"Check-in opens at {clock(check_in_opens(row))}.")
        if now >= booking_end(row):
            raise BookingError("This booking has already ended.")
        db.execute("UPDATE bookings SET checked_in_at = ?, checked_in_by = ? WHERE id = ?",
                   (format_ts(now), actor["id"], booking_id))


def undo_check_in(db, booking_id, actor, now):
    with write_transaction(db):
        row = _load_for_desk(db, booking_id, actor)
        if row["checked_in_at"] is None:
            raise BookingError("This customer isn't checked in.")
        if now >= booking_end(row):
            raise BookingError("This booking has already ended, so the check-in stays.")
        db.execute("UPDATE bookings SET checked_in_at = NULL, checked_in_by = NULL WHERE id = ?",
                   (booking_id,))


# --- Walk-ins --------------------------------------------------------------------

def walk_in_account(db):
    return db.execute("SELECT * FROM users WHERE role = 'walk_in'").fetchone()


def book_walk_in(db, actor, court_id, start_hour, hours, now, customer=None,
                 walk_in_name=None, walk_in_phone=None, coupon_code=None,
                 expected_total_cents=None):
    """
    Book a court at the counter for today, paid in cash.
    customer: the person's own account (a users row), or None for the
              shared walk-in account, in which case walk_in_name is required.
    expected_total_cents: the total shown to the customer; refused if the
              price changed meanwhile (booking.check_expected_total).
    Returns (booking_id, breakdown); breakdown["cash_cents"] is what to collect.
    """
    day = now.date()
    name = (walk_in_name or "").strip() or None
    phone = normalize_phone(walk_in_phone)

    with write_transaction(db):
        if customer is None:
            if not name:
                raise BookingError("Enter the walk-in customer's name.")
            if phone and not PHONE_PATTERN.fullmatch(phone):
                raise BookingError("Use an 11-digit mobile number, like 0917 123 4567.")
            user = walk_in_account(db)
        else:
            if customer["role"] != "customer":
                raise BookingError("That account isn't a customer account.")
            user, name, phone = customer, None, None

        court = check_booking_allowed(db, user, court_id, day, start_hour, hours, now,
                                      at_counter=True)
        _check_staff_at(actor, court["location_id"])
        breakdown = price_breakdown(db, user, court, day, hours, now, coupon_code)
        check_expected_total(breakdown, expected_total_cents)

        booking_id = save_booking(db, user, court, day, start_hour, hours, breakdown, now,
                                  created_by=actor["id"], walk_in_name=name, walk_in_phone=phone)
        cash = breakdown["charge_cents"]
        if cash:
            db.execute(
                """INSERT INTO payments (booking_id, received_by, amount_cents, reference_no, paid_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (booking_id, actor["id"], cash, f"CASH-{booking_id:08d}", format_ts(now)),
            )
        # They're at the counter: check them in if the window is open.
        start = datetime.combine(day, time(start_hour))
        if now >= start - timedelta(minutes=config.CHECK_IN_OPENS_MINUTES_BEFORE):
            db.execute("UPDATE bookings SET checked_in_at = ?, checked_in_by = ? WHERE id = ?",
                       (format_ts(now), actor["id"], booking_id))

    breakdown["cash_cents"] = cash
    return booking_id, breakdown


# --- Closing finished bookings -------------------------------------------------------

def close_finished_bookings(db, now):
    """
    Every confirmed booking whose slot has ended becomes "completed" (if
    checked in) or "no_show" (if not). Returns how many of each.

    There's no scheduler on the free hosting plan, so the app calls this
    from a request hook (see __init__.py), at most once a minute. Running
    it twice changes nothing the second time.
    """
    # A booking's end as text, e.g. '2026-11-26 12:00:00', compared with now
    # as text: this format sorts in time order (see booking.py).
    ended = "booking_date || ' ' || printf('%02d:00:00', end_hour) <= ?"
    with write_transaction(db):
        counts = db.execute(
            f"""SELECT SUM(checked_in_at IS NOT NULL), SUM(checked_in_at IS NULL)
                FROM bookings WHERE status = 'confirmed' AND {ended}""",
            (format_ts(now),),
        ).fetchone()
        db.execute(
            f"""UPDATE bookings
                SET status = CASE WHEN checked_in_at IS NOT NULL THEN 'completed' ELSE 'no_show' END
                WHERE status = 'confirmed' AND {ended}""",
            (format_ts(now),),
        )
    return {"completed": counts[0] or 0, "no_show": counts[1] or 0}
