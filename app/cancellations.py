"""
Cancelling bookings, and the refund that goes with it.

Every cancellation records WHY it happened (bookings.cancel_source):

  'customer'             the customer cancelled it themselves
  'staff_for_customer'   staff cancelled it because the customer asked
                         (e.g. the front desk helping on the phone)
  'business'             staff cancelled it for a business reason
                         (rain, repairs, court turned off, a mistake)

Who may cancel, and the refund each gets:

  who            source               allowed until    refund
  customer       customer             the start        customer rule*
  any staff      staff_for_customer   the start        customer rule*
  any staff      business             the end          100%
  manager/admin  either               as above         any % they choose (0–100)

  * customer rule: 100% if 24+ hours before the start, otherwise 50%.
    Cancelling "for the customer" gives the same refund as doing it online,
    so calling the front desk isn't a way around the policy.

Staff only cancel at their own location (the admin anywhere) and must give a
reason. The refund goes back as credit, except for the shared walk-in
account, which paid cash and gets cash back (cash_refunds).

The refund is a share of the booking's total, i.e. what was actually paid
(credits + payment), after any coupon. A cancelled booking's coupon use is
given back automatically, because coupon uses are counted from bookings
that aren't cancelled.
"""
from . import credits, pricing
from .booking import booking_end, booking_start, get_booking
from .db import write_transaction
from .errors import BookingError
from .filters import peso
from .timeutil import format_ts

STAFF_ROLES = ("front_desk", "manager", "admin")
STAFF_SOURCES = ("staff_for_customer", "business")
CAN_SET_REFUND = ("manager", "admin")
SOURCE_LABELS = {
    "staff_for_customer": "The customer asked to cancel",
    "business": "Business reason (rain, repairs, a mistake)",
}
SOURCE_NOTE = {
    "customer": "",
    "staff_for_customer": " (cancelled by staff for the customer)",
    "business": " (business cancellation)",
}


def parse_refund_percent(raw):
    """Blank -> None (use the rule); whole number -> int; anything else -> BookingError."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        raise BookingError("The refund must be a whole percentage from 0 to 100.")


def refund_summary(refund):
    """Plain-English summary of what was refunded, for staff flash messages."""
    given = refund["refund_cents"]
    if not given:
        return "Nothing refunded."
    if refund["refund_type"] == "cash":
        return f"Hand back {peso(given)} in cash."
    return f"{peso(given)} was added to the customer's credit."


def _decide(actor, row, now, source, refund_percent):
    """
    Check the actor may cancel this booking this way, and work out the
    refund. Returns (source, percent, rule_percent); raises BookingError.
    """
    if row["status"] != "confirmed":
        raise BookingError("This booking can't be cancelled because it's already "
                           f"{row['status'].replace('_', '-')}.")
    started = booking_start(row) <= now

    if actor["role"] == "customer":
        if row["user_id"] != actor["id"]:
            raise BookingError("You can only cancel your own bookings.")
        if started:
            raise BookingError("This booking has already started, so it can't be cancelled.")
        if refund_percent is not None:
            raise BookingError("Only managers and admins can change the refund.")
        rule = pricing.refund_percent(booking_start(row), now)
        return "customer", rule, rule

    if actor["role"] not in STAFF_ROLES:
        raise BookingError("You can't cancel bookings.")
    if actor["role"] != "admin" and actor["location_id"] != row["location_id"]:
        raise BookingError("You can only cancel bookings at your own location.")
    if source not in STAFF_SOURCES:
        raise BookingError("Choose whether you're cancelling for the customer or for a business reason.")
    if booking_end(row) <= now:
        raise BookingError("This booking has already ended, so it can't be cancelled.")

    if source == "staff_for_customer":
        if started:
            raise BookingError("This booking has already started. The customer can no longer "
                               "cancel it; cancel it for a business reason instead if needed.")
        rule = pricing.refund_percent(booking_start(row), now)
    else:
        rule = 100

    if refund_percent is None:
        return source, rule, rule
    if actor["role"] not in CAN_SET_REFUND:
        raise BookingError("Only managers and admins can change the refund.")
    if isinstance(refund_percent, bool) or not isinstance(refund_percent, int) \
            or not 0 <= refund_percent <= 100:
        raise BookingError("The refund must be a whole percentage from 0 to 100.")
    return source, refund_percent, rule


def refund_preview(db, booking_id, actor, now, source=None, refund_percent=None):
    """
    What cancelling would refund, without cancelling. For the
    "Are you sure? You'll get ₱X back as credit" screen.

    source: staff must pass 'staff_for_customer' or 'business'
            (ignored for customers, who are always 'customer').
    refund_percent: managers/admins only; None means "use the rule".
    Raises BookingError if this cancellation isn't allowed.
    """
    row = get_booking(db, booking_id)
    if row is None:
        raise BookingError("That booking wasn't found.")
    source, percent, rule = _decide(actor, row, now, source, refund_percent)
    return {
        "source": source,
        "percent": percent,
        "rule_percent": rule,
        "overridden": percent != rule,
        "refund_cents": pricing.refund_cents(row["total_cents"], percent),
        "refund_type": "cash" if row["owner_role"] == "walk_in" else "credit",
        "by_staff": source != "customer",
    }


def staff_options(db, booking_id, actor, now):
    """
    For the staff cancel page: what each staff reason would refund, or why
    it can't be used right now (e.g. "for the customer" once the game has
    started). {"staff_for_customer": {"refund": ...} or {"error": "..."},
               "business": ...}; each refund is a refund_preview.
    """
    options = {}
    for source in STAFF_SOURCES:
        try:
            options[source] = {"refund": refund_preview(db, booking_id, actor, now, source)}
        except BookingError as e:
            options[source] = {"error": str(e)}
    return options


def check_expected_refund(refund, expected_refund_cents):
    """
    Like booking.check_expected_total, for cancelling: the cancel page shows
    "you'll get ₱X back", then the customer confirms. If the refund changed in
    between (e.g. the 24-hour mark passed, so 100% became 50%), refuse and
    show the new amount instead of quietly refunding less. None: nothing shown.
    """
    if expected_refund_cents is not None and refund["refund_cents"] != expected_refund_cents:
        raise BookingError(f"The refund changed while you were cancelling: it's now "
                           f"{peso(refund['refund_cents'])} ({refund['percent']}%) instead of "
                           f"{peso(expected_refund_cents)}. Please check it and confirm again.")


def cancel_booking(db, booking_id, actor, now, reason=None, source=None, refund_percent=None,
                   expected_refund_cents=None):
    """
    Cancel a booking and refund it, all in one transaction.
    Returns the refund details (same as refund_preview).
    expected_refund_cents: the refund the page showed (see check_expected_refund).
    """
    with write_transaction(db):
        # The checks run inside the lock, so the booking can't change between
        # checking it and cancelling it.
        if expected_refund_cents is not None:
            check_expected_refund(refund_preview(db, booking_id, actor, now, source, refund_percent),
                                  expected_refund_cents)
        return cancel_within_transaction(db, booking_id, actor, now, reason, source, refund_percent)


def cancel_within_transaction(db, booking_id, actor, now, reason, source=None, refund_percent=None):
    """
    The work of cancel_booking, for code that is ALREADY inside a
    write_transaction and cancels several bookings at once (e.g. turning
    a court off in courts.py), so they all succeed or fail together.
    """
    reason = (reason or "").strip() or None
    refund = refund_preview(db, booking_id, actor, now, source, refund_percent)
    if refund["by_staff"] and not reason:
        raise BookingError("Please give a reason for cancelling.")
    row = get_booking(db, booking_id)

    db.execute(
        """UPDATE bookings
           SET status = 'cancelled', cancelled_at = ?, cancelled_by = ?, cancel_reason = ?,
               cancel_source = ?, refund_percent = ?
           WHERE id = ?""",
        (format_ts(now), actor["id"], reason, refund["source"], refund["percent"], booking_id),
    )

    if refund["refund_cents"] == 0:
        return refund                     # nothing to give back (0% or a free booking)
    if refund["refund_type"] == "cash":
        db.execute(
            """INSERT INTO cash_refunds (booking_id, amount_cents, refunded_by, refunded_at)
               VALUES (?, ?, ?, ?)""",
            (booking_id, refund["refund_cents"], actor["id"], format_ts(now)),
        )
    else:
        note = f"{refund['percent']}% refund{SOURCE_NOTE[refund['source']]}"
        if refund["overridden"]:
            note += f", set by the {actor['role']} (rule: {refund['rule_percent']}%)"
        credits.record(db, row["user_id"], refund["refund_cents"], "cancellation_refund", now,
                       booking_id=booking_id, location_id=row["location_id"], note=note,
                       created_by=actor["id"])
    return refund
