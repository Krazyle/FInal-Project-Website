"""
Managing courts. Step 5 of Day 3: turning a court off and back on.
(Creating courts and changing prices come with the Day 4 management logic.)

Turning a court off (repairs, resurfacing, a storm-damaged net...):
  * the court disappears from the availability grid and search, and
    can't be booked (booking.py only uses active courts)
  * every booking on it that hasn't STARTED yet is cancelled as a
    business cancellation with a 100% refund, with the reason given
  * games already in progress are left to finish
All of this happens in one transaction: either the court is off and every
upcoming booking is cancelled and refunded, or nothing changes at all.

Who: managers for courts at their own location (they're the first to know
about a broken net or a flooded court), and the admin for any court.
"""
from .cancellations import cancel_within_transaction
from .db import write_transaction
from .errors import CourtError
from .timeutil import format_ts

CAN_TURN_COURTS_ON_OFF = ("manager", "admin")


def _load_court_for(db, actor, court_id):
    """The court row, if `actor` may turn it on or off; raises CourtError otherwise."""
    if actor["role"] not in CAN_TURN_COURTS_ON_OFF:
        raise CourtError("Only managers and admins can turn courts on or off.")
    court = db.execute("SELECT * FROM courts WHERE id = ?", (court_id,)).fetchone()
    if court is None:
        raise CourtError("That court wasn't found.")
    if actor["role"] == "manager" and court["location_id"] != actor["location_id"]:
        raise CourtError("You can only turn courts on or off at your own location.")
    return court


def upcoming_bookings(db, court_id, now):
    """Confirmed bookings on this court that haven't started yet, soonest first."""
    return db.execute(
        """
        SELECT b.id, b.user_id, b.total_cents, b.booking_date, b.start_hour
        FROM bookings b
        WHERE b.court_id = ? AND b.status = 'confirmed'
          AND b.booking_date || ' ' || printf('%02d:00:00', b.start_hour) > ?
        ORDER BY b.booking_date, b.start_hour
        """,
        (court_id, format_ts(now)),
    ).fetchall()


def turn_off_court(db, actor, court_id, reason, now):
    """
    Turn a court off and cancel its upcoming bookings (100% refunds).
    Returns {"cancelled": number of bookings, "refunded_cents": total refunded}.
    The page should show upcoming_bookings() first, so staff see who will
    be affected before confirming.
    """
    reason = (reason or "").strip()
    with write_transaction(db):
        court = _load_court_for(db, actor, court_id)
        if not reason:
            raise CourtError("Please give a reason for turning the court off.")
        if not court["is_active"]:
            raise CourtError("That court is already off.")

        _set_active(db, court_id, False, actor, now, reason)
        refunded = 0
        bookings = upcoming_bookings(db, court_id, now)
        for b in bookings:
            refund = cancel_within_transaction(db, b["id"], actor, now,
                                               reason=f"Court closed: {reason}", source="business")
            refunded += refund["refund_cents"]
    return {"cancelled": len(bookings), "refunded_cents": refunded}


def turn_on_court(db, actor, court_id, now, reason=None):
    """Make a court bookable again. Cancelled bookings stay cancelled."""
    with write_transaction(db):
        court = _load_court_for(db, actor, court_id)
        if court["is_active"]:
            raise CourtError("That court is already on.")
        _set_active(db, court_id, True, actor, now, (reason or "").strip() or None)


def _set_active(db, court_id, active, actor, now, reason):
    """
    THE only place a court's on/off state changes. It updates both records
    together: courts.is_active (its state now) and a court_status_changes
    row (its state over time). The caller's write_transaction makes them
    succeed or fail as one, so they can't disagree.
    """
    db.execute("UPDATE courts SET is_active = ? WHERE id = ?", (int(active), court_id))
    db.execute(
        """INSERT INTO court_status_changes (court_id, is_active, changed_at, changed_by, reason)
           VALUES (?, ?, ?, ?, ?)""",
        (court_id, int(active), format_ts(now), actor["id"], reason),
    )


def status_mismatches(db):
    """
    Courts whose is_active disagrees with their latest history row (or, with
    no history, isn't on). Should always be empty; tests check it.
    """
    return db.execute(
        """
        SELECT c.id, c.is_active,
               COALESCE((SELECT s.is_active FROM court_status_changes s
                         WHERE s.court_id = c.id
                         ORDER BY s.changed_at DESC, s.id DESC LIMIT 1), 1) AS history_says
        FROM courts c
        WHERE c.is_active <> COALESCE((SELECT s.is_active FROM court_status_changes s
                                       WHERE s.court_id = c.id
                                       ORDER BY s.changed_at DESC, s.id DESC LIMIT 1), 1)
        """
    ).fetchall()
