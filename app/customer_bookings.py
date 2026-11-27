"""
A customer's own bookings, as they see them (Day 5).

Read-only (cancelling itself is cancellations.py):
  my_bookings   the "My bookings" page: upcoming and past
  receipt       one booking, with how it was paid and any refund
  spending      totals for the "Credit and spending" page

Every function takes the customer and only returns THEIR bookings, so a
page can never show someone else's booking by changing the number in the
address.
"""
from . import cancellations
from .analytics.common import KEPT_REVENUE, PLAYED
from .booking import booking_end, get_booking
from .errors import BookingError

PAST_SHOWN = 20          # the "My bookings" page lists this many past bookings


def cancel_offer(db, user, booking_id, now):
    """
    What cancelling right now would give back, from cancellations.refund_preview
    (so the rule lives in one place), or None if this customer can't cancel it.
    """
    try:
        return cancellations.refund_preview(db, booking_id, user, now)
    except BookingError:
        return None


def my_bookings(db, user, now):
    """
    The customer's bookings:
      upcoming     confirmed and not finished yet, soonest first, each with
                   cancel_offer (None once it has started)
      past         everything else (played, no-show, cancelled), newest
                   first, at most PAST_SHOWN of them
      past_count   how many past bookings there are in total
    """
    rows = db.execute(
        """
        SELECT b.*, c.name AS court_name, c.sport, c.location_id, l.name AS location_name
        FROM bookings b
        JOIN courts c    ON c.id = b.court_id
        JOIN locations l ON l.id = c.location_id
        WHERE b.user_id = ?
        ORDER BY b.booking_date DESC, b.start_hour DESC, b.id DESC
        """,
        (user["id"],),
    ).fetchall()
    upcoming, past = [], []
    for row in rows:
        if row["status"] == "confirmed" and booking_end(row) > now:
            upcoming.append({"booking": row, "cancel_offer": cancel_offer(db, user, row["id"], now)})
        else:
            past.append(row)
    upcoming.reverse()                       # soonest first
    return {"upcoming": upcoming, "past": past[:PAST_SHOWN], "past_count": len(past)}


def receipt(db, user, booking_id, now):
    """
    One of the customer's bookings with how it was paid, or None if it
    doesn't exist or belongs to someone else:
      booking        get_booking() row (court, location, prices)
      credits_used_cents, charged_cents, payment_label, reference_no
      refunded_cents what came back as credit if it was cancelled
      cancel_offer   see cancel_offer() (None if it can't be cancelled now)
    """
    booking = get_booking(db, booking_id)
    if booking is None or booking["user_id"] != user["id"]:
        return None
    # Credits spent are stored as a negative amount (see schema.sql).
    credits_used = -db.execute(
        """SELECT COALESCE(SUM(amount_cents), 0) FROM credit_transactions
           WHERE booking_id = ? AND reason = 'booking_payment'""",
        (booking_id,),
    ).fetchone()[0]
    payment = db.execute(
        """SELECT p.amount_cents, p.reference_no, m.display_label
           FROM payments p LEFT JOIN payment_methods m ON m.id = p.payment_method_id
           WHERE p.booking_id = ?""",
        (booking_id,),
    ).fetchone()
    refunded = db.execute(
        """SELECT COALESCE(SUM(amount_cents), 0) FROM credit_transactions
           WHERE booking_id = ? AND reason = 'cancellation_refund'""",
        (booking_id,),
    ).fetchone()[0]
    return {
        "booking": booking,
        "refunded_cents": refunded,
        "cancel_offer": cancel_offer(db, user, booking_id, now),
        "credits_used_cents": credits_used,
        "charged_cents": payment["amount_cents"] if payment else 0,
        "payment_label": payment["display_label"] if payment else None,
        "reference_no": payment["reference_no"] if payment else None,
    }


def spending(db, user):
    """
    What the customer has spent, by the SAME rule as the business's revenue
    (analytics/common.KEPT_REVENUE), so their figure and the dashboards agree:
      kept_cents       games played or no-shows, plus what was kept of
                       cancelled ones (the part not refunded)
      games_played     completed + no-show bookings
      upcoming_cents   paid for bookings that haven't happened yet (not
                       counted above until they're played, like revenue)
      favourite        the location with the most games played, or None
    """
    # KEPT_REVENUE and PLAYED are fixed SQL pieces from analytics/common.py,
    # never visitor input, so putting them into the SQL text is safe.
    totals = db.execute(
        f"""SELECT COALESCE(SUM({KEPT_REVENUE}), 0) AS kept_cents,
                   COALESCE(SUM({PLAYED}), 0)       AS games_played,
                   COALESCE(SUM(CASE WHEN b.status = 'confirmed' THEN b.total_cents END), 0)
                                                    AS upcoming_cents
            FROM bookings b WHERE b.user_id = ?""",
        (user["id"],),
    ).fetchone()
    favourite = db.execute(
        f"""SELECT l.name, COUNT(*) AS games
            FROM bookings b JOIN courts c ON c.id = b.court_id JOIN locations l ON l.id = c.location_id
            WHERE b.user_id = ? AND {PLAYED}
            GROUP BY l.id ORDER BY games DESC, l.name LIMIT 1""",
        (user["id"],),
    ).fetchone()
    return {**dict(totals), "favourite": dict(favourite) if favourite else None}
