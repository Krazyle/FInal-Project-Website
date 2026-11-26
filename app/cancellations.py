"""
Cancelling bookings, and the refund that goes with it.

Who may cancel what:
  customer     their own bookings, before the start time
  manager      any booking at their location, until it ends (e.g. rain mid-game)
  admin        any booking, until it ends
  front desk   counter bookings at their location (made by mistake), until it ends
Staff must give a reason.

The refund:
  customer cancels, 24+ hours before the start   100% back as credit
  customer cancels, less than 24 hours before     50% back as credit
  staff cancel                                    100% back as credit
  shared walk-in account (paid cash, no credit)   the cash is handed back,
                                                  recorded in cash_refunds
The refund is a share of the booking's total, i.e. what was actually paid
(credits + payment), after any coupon. A cancelled booking's coupon use
is given back automatically, because coupon uses are counted from
bookings that aren't cancelled.
"""
from . import credits, pricing
from .booking import booking_end, booking_start, get_booking
from .db import write_transaction
from .errors import BookingError
from .timeutil import format_ts

STAFF_ROLES = ("front_desk", "manager", "admin")


def _check_permission(actor, row, now):
    """Return True if `actor` cancels as staff, False as the customer; raise if not allowed."""
    if row["status"] != "confirmed":
        raise BookingError("This booking can't be cancelled because it's already "
                           f"{row['status'].replace('_', '-')}.")

    if actor["role"] == "customer":
        if row["user_id"] != actor["id"]:
            raise BookingError("You can only cancel your own bookings.")
        if booking_start(row) <= now:
            raise BookingError("This booking has already started, so it can't be cancelled.")
        return False

    if actor["role"] not in STAFF_ROLES:
        raise BookingError("You can't cancel bookings.")
    if actor["role"] != "admin" and actor["location_id"] != row["location_id"]:
        raise BookingError("You can only cancel bookings at your own location.")
    made_at_counter = row["created_by"] != row["user_id"]
    if actor["role"] == "front_desk" and not made_at_counter:
        raise BookingError("Front desk staff can only cancel bookings made at the counter.")
    if booking_end(row) <= now:
        raise BookingError("This booking has already ended, so it can't be cancelled.")
    return True


def refund_preview(db, booking_id, actor, now):
    """
    What cancelling would refund, without cancelling. For the
    "Are you sure? You'll get ₱X back as credit" screen.
    Raises BookingError if `actor` isn't allowed to cancel it.
    """
    row = get_booking(db, booking_id)
    if row is None:
        raise BookingError("That booking wasn't found.")
    by_staff = _check_permission(actor, row, now)
    if row["owner_role"] == "walk_in":
        return {"percent": 100, "refund_cents": row["total_cents"], "refund_type": "cash",
                "by_staff": by_staff}
    percent = pricing.refund_percent(booking_start(row), now, by_staff=by_staff)
    return {"percent": percent, "refund_cents": pricing.refund_cents(row["total_cents"], percent),
            "refund_type": "credit", "by_staff": by_staff}


def cancel_booking(db, booking_id, actor, now, reason=None):
    """
    Cancel a booking and refund it, all in one transaction.
    Returns the refund details (same shape as refund_preview).
    """
    reason = (reason or "").strip() or None
    with write_transaction(db):
        # The preview runs inside the lock too, so the booking can't change
        # between checking it and cancelling it.
        refund = refund_preview(db, booking_id, actor, now)
        if refund["by_staff"] and not reason:
            raise BookingError("Please give a reason for cancelling.")
        row = get_booking(db, booking_id)

        db.execute(
            """UPDATE bookings
               SET status = 'cancelled', cancelled_at = ?, cancelled_by = ?, cancel_reason = ?
               WHERE id = ?""",
            (format_ts(now), actor["id"], reason, booking_id),
        )

        if refund["refund_type"] == "cash":
            db.execute(
                """INSERT INTO cash_refunds (booking_id, amount_cents, refunded_by, refunded_at)
                   VALUES (?, ?, ?, ?)""",
                (booking_id, refund["refund_cents"], actor["id"], format_ts(now)),
            )
        elif refund["refund_cents"] > 0:
            note = f"{refund['percent']}% refund" + (" (cancelled by staff)" if refund["by_staff"] else "")
            credits.record(db, row["user_id"], refund["refund_cents"], "cancellation_refund", now,
                           booking_id=booking_id, location_id=row["location_id"], note=note,
                           created_by=actor["id"])
    return refund
