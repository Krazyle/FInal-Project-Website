"""
Booking logic: what's free, what it costs, and whether a booking is allowed.

This is a "service" module: plain Python and SQL, no HTML and no Flask.
Pages call these functions and hand the results to templates, and tests
call them directly.

Every function takes `now` as a parameter instead of reading the clock
itself. Pages pass timeutil.now(); tests pass a fixed time, so a test
gives the same answer whenever it runs.

Sections: availability and prices (step 1), rule checks (step 1),
creating a booking (step 2). Cancelling is in cancellations.py.
"""
from datetime import date, datetime, time, timedelta

from . import config, coupons, credits, payments, pricing, venues
from .db import write_transaction
from .errors import BookingError, CouponError  # noqa: F401  (re-exported for pages)
from .filters import peso
from .timeutil import format_ts


# --- Small helpers -------------------------------------------------------------

def hour_label(hour):
    """6 -> '6 AM', 12 -> '12 PM', 22 -> '10 PM', 24 -> '12 AM'."""
    suffix = "AM" if hour % 24 < 12 else "PM"
    return f"{(hour % 12) or 12} {suffix}"


def bookable_dates(now):
    """First and last date customers can book online: today to 14 days ahead."""
    today = now.date()
    return today, today + timedelta(days=config.BOOKING_WINDOW_DAYS)


def bookable_days(now):
    """Every date from bookable_dates(), in order: the grid's date picker."""
    first, last = bookable_dates(now)
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def short_date(day):
    """date(2026, 11, 28) -> 'Nov 28'."""
    return f"{day:%b} {day.day}"


def choose_day(text, now):
    """
    The date a visitor asked for (e.g. "2026-11-27" from the page address),
    as (day, notice). If the date can't be shown (not a date, already passed,
    or beyond the booking window) the day is today, and the notice says why,
    e.g. an old shared link. No date asked for: today, with no notice.
    """
    first, last = bookable_dates(now)
    if not text:
        return first, None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return first, "We didn't recognise that date, so here's today."
    if day < first:
        return first, f"{short_date(day)} has passed, so here's today."
    if day > last:
        return first, (f"Bookings open {config.BOOKING_WINDOW_DAYS} days ahead (up to "
                       f"{short_date(last)}), so here's today.")
    return day, None


# When a booking ends, as text like '2026-11-26 12:00:00'. Compared with
# format_ts(now) as text: this format sorts in time order.
ENDS_AT_SQL = "(booking_date || ' ' || printf('%02d:00:00', end_hour))"


def latest_start(now, at_counter=False):
    """
    A slot can be sold only if it starts AFTER this moment. Online, a slot
    must start in the future. At the counter, the hour that is already under
    way can still be sold (someone walking in at 10:05 can take the 10-11
    slot), but not an hour that has fully passed. Used by the booking check
    and by the availability grids, so a grid never offers a slot the
    booking check would refuse.
    """
    return now - timedelta(hours=1) if at_counter else now


def get_court(db, court_id):
    """A court plus the location details the rules need, or None."""
    return db.execute(
        """
        SELECT c.*, l.name AS location_name, l.open_hour, l.close_hour,
               l.is_active AS location_is_active
        FROM courts c
        JOIN locations l ON l.id = c.location_id
        WHERE c.id = ?
        """,
        (court_id,),
    ).fetchone()


def get_booking(db, booking_id):
    """One booking with its court, location and the owner's role, or None."""
    return db.execute(
        """
        SELECT b.*, c.location_id, c.name AS court_name, c.sport,
               l.name AS location_name, owner.role AS owner_role, owner.full_name AS owner_name
        FROM bookings b
        JOIN courts c     ON c.id = b.court_id
        JOIN locations l  ON l.id = c.location_id
        JOIN users owner  ON owner.id = b.user_id
        WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()


def booking_start(row):
    return datetime.combine(datetime.strptime(row["booking_date"], "%Y-%m-%d").date(),
                            time(row["start_hour"]))


def booking_end(row):
    # end_hour can be 24 (midnight), which time() doesn't accept, so add hours instead.
    return booking_start(row) + timedelta(hours=row["end_hour"] - row["start_hour"])


def court_is_free(db, court_id, day, start_hour, end_hour):
    """
    True if no active booking on this court overlaps start–end.
    Two time ranges overlap when each one starts before the other ends.
    A booking from 9–11 and one from 11–12 touch but don't overlap.
    """
    clash = db.execute(
        """
        SELECT 1 FROM bookings
        WHERE court_id = ? AND booking_date = ? AND status <> 'cancelled'
          AND start_hour < ? AND end_hour > ?
        LIMIT 1
        """,
        (court_id, day.isoformat(), end_hour, start_hour),
    ).fetchone()
    return clash is None


# --- Prices -----------------------------------------------------------------------

def quote(db, court, day, hours):
    """
    The price of booking `court` on `day` for `hours`, before any coupon.
    Uses the weekday/weekend rate and the holiday/event multiplier that
    applies at that court's location on that day.
    """
    adjustment = pricing.get_adjustment(db, court["location_id"], day.isoformat())
    return _quote_with(court, day, hours, adjustment)


def _quote_with(court, day, hours, adjustment):
    rate = pricing.hourly_rate(court, day)
    multiplier = adjustment["multiplier"] if adjustment else 1.0
    return {
        "hourly_rate_cents": rate,
        "hours": hours,
        "multiplier": multiplier,
        "adjustment_name": adjustment["name"] if adjustment else None,
        "subtotal_cents": pricing.subtotal_cents(rate, hours, multiplier),
    }


# --- Availability grid (one location, one day) ---------------------------------

def day_availability(db, location_id, day, now, at_counter=False):
    """
    Every court that can be booked at a location, with its price per hour
    on `day` (holiday/event already applied) and each opening hour marked:
      "free"         can be booked
      "booked"       someone has it
      "unavailable"  already started, or the date can't be booked online
    Also the names of the location's temporarily closed courts, so the page
    can mention them, and the dates that can be picked (bookable_days).
    Returns None if the location doesn't exist or is closed.
    at_counter=True is the front desk's walk-in grid: the hour under way
    is still free if nobody has it (see latest_start).
    """
    location = venues.get_location(db, location_id)
    if location is None:
        return None

    courts = venues.bookable_courts(db, location_id)
    closed = [c["name"] for c in venues.all_courts(db, location_id) if not c["is_active"]]
    adjustment = pricing.get_adjustment(db, location_id, day.isoformat())
    # One query for all of the day's bookings at this location, rather
    # than one query per court.
    rows = db.execute(
        """
        SELECT b.court_id, b.start_hour, b.end_hour
        FROM bookings b
        JOIN courts c ON c.id = b.court_id
        WHERE c.location_id = ? AND b.booking_date = ? AND b.status <> 'cancelled'
        """,
        (location_id, day.isoformat()),
    ).fetchall()
    booked = {(r["court_id"], hour) for r in rows for hour in range(r["start_hour"], r["end_hour"])}

    first, last = bookable_dates(now)
    date_ok = first <= day <= last
    cutoff = latest_start(now, at_counter)
    hours = list(range(location["open_hour"], location["close_hour"]))

    grid = []
    for court in courts:
        slots = []
        for hour in hours:
            if (court["id"], hour) in booked:
                status = "booked"
            elif not date_ok or datetime.combine(day, time(hour)) <= cutoff:
                status = "unavailable"
            else:
                status = "free"
            slots.append({"hour": hour, "status": status})
        price = _quote_with(court, day, 1, adjustment)["subtotal_cents"]
        grid.append({"court": court, "hour_price_cents": price, "slots": slots})

    return {"location": location, "day": day, "days": bookable_days(now), "hours": hours,
            "courts": grid, "closed_courts": closed, "adjustment": adjustment}


# --- Search across all locations -----------------------------------------------------

def find_free_courts(db, day, start_hour, hours, now, sport=None):
    """
    Every location with at least one court free from start_hour for `hours`
    on `day`, each court with its price. Optionally only one sport.
    Raises BookingError if the time itself can't be booked.
    """
    _check_time_request(day, start_hour, hours, now)
    end_hour = start_hour + hours

    # NOT EXISTS keeps only courts with no overlapping active booking.
    # "? IS NULL OR c.sport = ?" makes the sport filter optional.
    courts = db.execute(
        """
        SELECT c.*, l.name AS location_name, l.barangay
        FROM courts c
        JOIN locations l ON l.id = c.location_id
        WHERE c.is_active = 1 AND l.is_active = 1
          AND (? IS NULL OR c.sport = ?)
          AND ? >= l.open_hour AND ? <= l.close_hour
          AND NOT EXISTS (
                SELECT 1 FROM bookings b
                WHERE b.court_id = c.id AND b.booking_date = ?
                  AND b.status <> 'cancelled'
                  AND b.start_hour < ? AND b.end_hour > ?
          )
        ORDER BY l.name, c.sport DESC, c.name
        """,
        (sport, sport, start_hour, end_hour, day.isoformat(), end_hour, start_hour),
    ).fetchall()

    results = {}   # location_id -> result, in the order the query returned them
    for court in courts:
        loc_id = court["location_id"]
        if loc_id not in results:
            results[loc_id] = {
                "location_id": loc_id,
                "location_name": court["location_name"],
                "barangay": court["barangay"],
                # one adjustment lookup per location, not per court
                "adjustment": pricing.get_adjustment(db, loc_id, day.isoformat()),
                "courts": [],
            }
        entry = results[loc_id]
        entry["courts"].append({"court": court,
                                "quote": _quote_with(court, day, hours, entry["adjustment"])})
    return list(results.values())


# --- Rule checks -------------------------------------------------------------

def _check_time_request(day, start_hour, hours, now, at_counter=False):
    """Rules about the date and length only, before looking at any court."""
    if not isinstance(start_hour, int) or not 0 <= start_hour <= 23:
        raise BookingError("Please choose a start time.")
    if not isinstance(hours, int) or not 1 <= hours <= config.MAX_BOOKING_HOURS:
        raise BookingError(f"Bookings can be 1 to {config.MAX_BOOKING_HOURS} hours long.")
    first, last = bookable_dates(now)
    if at_counter and day != first:
        raise BookingError("Walk-in bookings are for today only.")
    if day < first:
        raise BookingError("That date has already passed.")
    if day > last:
        raise BookingError(f"You can book up to {config.BOOKING_WINDOW_DAYS} days ahead.")
    if datetime.combine(day, time(start_hour)) <= latest_start(now, at_counter):
        raise BookingError("That time has already started or passed.")


def check_booking_allowed(db, user, court_id, day, start_hour, hours, now, at_counter=False):
    """
    Raise BookingError with a clear message if this booking breaks a rule;
    return the court row if it's allowed.

    at_counter=True is for front desk walk-ins: today only, and the
    per-customer limits (2 upcoming, back-to-back) are left to the front desk
    staff. Opening hours, the 3-hour length and double-booking still apply.

    These checks run again inside the booking transaction (step 2), because
    the court could be taken between showing the checkout page and paying.
    """
    court = get_court(db, court_id)
    if court is None or not court["is_active"] or not court["location_is_active"]:
        raise BookingError("This court isn't available for booking.")

    if user["role"] == "customer" and not (user["email_verified_at"] or user["phone_verified_at"]):
        raise BookingError("Please verify your account before booking.")

    _check_time_request(day, start_hour, hours, now, at_counter)

    end_hour = start_hour + hours
    if start_hour < court["open_hour"] or end_hour > court["close_hour"]:
        raise BookingError(f"{court['location_name']} is open {hour_label(court['open_hour'])} "
                           f"to {hour_label(court['close_hour'])}.")

    if not court_is_free(db, court_id, day, start_hour, end_hour):
        raise BookingError("That court is already booked for part of that time.")

    if not at_counter and user["role"] != "walk_in":
        _check_customer_limits(db, user["id"], court_id, day, start_hour, end_hour, now)

    return court


def _check_customer_limits(db, user_id, court_id, day, start_hour, end_hour, now):
    # 1. At most MAX_UPCOMING_BOOKINGS bookings that haven't ended yet
    #    (ENDS_AT_SQL is fixed text from this file, not user input).
    upcoming = db.execute(
        f"""
        SELECT COUNT(*) FROM bookings
        WHERE user_id = ? AND status = 'confirmed'
          AND {ENDS_AT_SQL} > ?
        """,
        (user_id, format_ts(now)),
    ).fetchone()[0]
    if upcoming >= config.MAX_UPCOMING_BOOKINGS:
        raise BookingError(
            f"You already have {config.MAX_UPCOMING_BOOKINGS} upcoming bookings. "
            "You can book again once one is over or cancelled."
        )

    # 2. Back-to-back bookings on the same court can't add up to more than
    #    the maximum. Grow the new booking's time range by every one of the
    #    customer's bookings that touches it, until nothing else touches.
    own = db.execute(
        """
        SELECT start_hour, end_hour FROM bookings
        WHERE user_id = ? AND court_id = ? AND booking_date = ? AND status <> 'cancelled'
        """,
        (user_id, court_id, day.isoformat()),
    ).fetchall()
    block_start, block_end = start_hour, end_hour
    grew = True
    while grew:
        grew = False
        for b in own:
            if b["end_hour"] == block_start:
                block_start, grew = b["start_hour"], True
            elif b["start_hour"] == block_end:
                block_end, grew = b["end_hour"], True
    if block_end - block_start > config.MAX_BOOKING_HOURS:
        raise BookingError(
            f"Back-to-back bookings on the same court can't add up to more than "
            f"{config.MAX_BOOKING_HOURS} hours."
        )


# --- Price breakdown (checkout page and booking use the same maths) ------------

def price_breakdown(db, user, court, day, hours, now, coupon_code=None):
    """
    Everything the checkout page shows, in the order money is applied:

        subtotal        rate × hours × holiday/event multiplier
      − discount        from the coupon, if any
      = total           what the booking costs
      − credits used    the customer's credit balance goes first
      = charge          what's left for the saved payment method

    Raises CouponError if a coupon code was entered but can't be used.
    Writes nothing, so the checkout page can call it freely.
    """
    breakdown = quote(db, court, day, hours)
    subtotal = breakdown["subtotal_cents"]

    coupon, discount = None, 0
    if coupon_code and coupon_code.strip():
        coupon = coupons.validate(db, coupon_code, user, court["location_id"], subtotal, now)
        discount = pricing.discount_cents(coupon, subtotal)
    total = subtotal - discount

    # The shared walk-in account never holds credit (see schema.sql).
    balance = 0 if user["role"] == "walk_in" else credits.balance(db, user["id"])
    credits_used = min(balance, total)

    breakdown.update(
        coupon=coupon,
        discount_cents=discount,
        total_cents=total,
        credit_balance_cents=balance,
        credits_used_cents=credits_used,
        charge_cents=total - credits_used,
    )
    return breakdown


def checkout_summary(db, user, court_id, day, start_hour, hours, now, coupon_code=None):
    """
    Everything the checkout page shows before the customer presses "Book":
      court, breakdown (price_breakdown), coupon_error, payment_methods
    Raises BookingError if this booking isn't allowed at all (court taken,
    2 upcoming bookings already...), so the page can say so up front instead
    of after the customer has chosen how to pay. A coupon that can't be used
    doesn't stop the page: the price is shown without it, and coupon_error
    says why. Writes nothing.
    """
    court = check_booking_allowed(db, user, court_id, day, start_hour, hours, now)
    coupon_error = None
    try:
        breakdown = price_breakdown(db, user, court, day, hours, now, coupon_code)
    except CouponError as e:
        coupon_error = str(e)
        breakdown = price_breakdown(db, user, court, day, hours, now)
    return {"court": court, "breakdown": breakdown, "coupon_error": coupon_error,
            "payment_methods": payments.list_methods(db, user["id"])}


# --- Creating a booking (online, by the customer) --------------------------------

def check_expected_total(breakdown, expected_total_cents):
    """
    The checkout page shows a price, then the customer presses "Book". If a
    court rate, holiday/event or coupon was changed in between, the real
    total differs from what they saw. Never charge an amount the person
    wasn't shown: refuse, and tell them the new price to confirm again.
    expected_total_cents None means the caller didn't show a price (tests,
    scripts), so there's nothing to compare.
    """
    if expected_total_cents is not None and breakdown["total_cents"] != expected_total_cents:
        raise BookingError(f"The price changed while you were booking: it's now "
                           f"{peso(breakdown['total_cents'])} instead of {peso(expected_total_cents)}. "
                           f"Please check it and confirm again.")


def create_booking(db, user, court_id, day, start_hour, hours, now,
                   coupon_code=None, payment_method_id=None, expected_total_cents=None,
                   new_method=None):
    """
    Book a court for a customer, paying with credits first and then a
    saved payment method. Returns (booking_id, breakdown).

    Everything happens inside one write transaction (see db.write_transaction):
      1. check every rule again, so a court taken since the checkout page
         was shown is caught here
      2. work out the price, coupon and credits
      3. save the booking, the credit spent and the payment
    If any step fails, nothing is saved and BookingError explains why.

    payment_method_id: which saved method to charge; the default if None.
    new_method: (provider, number) typed in at checkout, for a customer
    adding a method there (PLAN.md: "or during the first checkout"). It's
    saved and charged in the same transaction, so if the booking fails it
    isn't saved either. Raises PaymentMethodError if the number isn't valid.
    expected_total_cents: the total the checkout page showed (see
    check_expected_total); the booking is refused if the price changed.
    Counter bookings (walk-ins, cash) are in frontdesk.py.
    """
    with write_transaction(db):
        court = check_booking_allowed(db, user, court_id, day, start_hour, hours, now)
        breakdown = price_breakdown(db, user, court, day, hours, now, coupon_code)
        check_expected_total(breakdown, expected_total_cents)

        method = None
        if breakdown["charge_cents"] > 0:
            if new_method is not None:
                payment_method_id = payments.add_method(db, user["id"], *new_method, now)
            if payment_method_id is not None:
                method = payments.get_method(db, user["id"], payment_method_id)
                if method is None:
                    raise BookingError("That payment method wasn't found. Please choose another.")
            else:
                method = payments.get_default(db, user["id"])
                if method is None:
                    raise BookingError(f"Add a payment method to pay the remaining "
                                       f"{peso(breakdown['charge_cents'])}.")

        booking_id = save_booking(db, user, court, day, start_hour, hours, breakdown, now,
                                  created_by=user["id"])
        if method is not None:
            payments.charge(db, booking_id, method["id"], breakdown["charge_cents"], now)

    breakdown["payment_method"] = method
    return booking_id, breakdown


def save_booking(db, user, court, day, start_hour, hours, breakdown, now, created_by,
                 walk_in_name=None, walk_in_phone=None):
    """
    Insert the booking row and the credits it spends. Shared by online
    bookings (above) and counter bookings (frontdesk.py); the caller then
    records how the rest was paid. Must run inside write_transaction.
    """
    coupon = breakdown["coupon"]
    cur = db.execute(
        """
        INSERT INTO bookings (user_id, court_id, booking_date, start_hour, end_hour,
            status, hourly_rate_cents, multiplier, subtotal_cents, coupon_id,
            discount_cents, total_cents, walk_in_name, walk_in_phone, created_at, created_by)
        VALUES (?, ?, ?, ?, ?, 'confirmed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user["id"], court["id"], day.isoformat(), start_hour, start_hour + hours,
         breakdown["hourly_rate_cents"], breakdown["multiplier"], breakdown["subtotal_cents"],
         coupon["id"] if coupon else None, breakdown["discount_cents"], breakdown["total_cents"],
         walk_in_name, walk_in_phone, format_ts(now), created_by),
    )
    booking_id = cur.lastrowid
    if breakdown["credits_used_cents"]:
        credits.record(db, user["id"], -breakdown["credits_used_cents"], "booking_payment",
                       now, booking_id=booking_id, location_id=court["location_id"])
    return booking_id
