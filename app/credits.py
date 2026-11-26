"""
Customer credits: balance, history, and recording changes.

Credits are a ledger (see credit_transactions in schema.sql): rows are
only ever added, never edited, and the balance is the SUM of a customer's
rows. These helpers don't commit; the calling code does, inside its own
transaction.
"""
from .timeutil import format_ts


def balance(db, user_id):
    """Current credit balance in centavos (0 if the customer has none)."""
    return db.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM credit_transactions WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]


def history(db, user_id):
    """Every credit change, newest first, with the booking it relates to."""
    return db.execute(
        """
        SELECT ct.*, b.booking_date, b.start_hour, c.name AS court_name,
               l.name AS location_name, giver.full_name AS given_by_name
        FROM credit_transactions ct
        LEFT JOIN bookings b      ON b.id = ct.booking_id
        LEFT JOIN courts c        ON c.id = b.court_id
        LEFT JOIN locations l     ON l.id = COALESCE(ct.location_id, c.location_id)
        LEFT JOIN users giver     ON giver.id = ct.created_by AND ct.reason = 'staff_credit'
        WHERE ct.user_id = ?
        ORDER BY ct.created_at DESC, ct.id DESC
        """,
        (user_id,),
    ).fetchall()


def record(db, user_id, amount_cents, reason, now, booking_id=None, location_id=None,
           note=None, created_by=None):
    """Add one ledger row. Positive adds credit, negative spends it."""
    db.execute(
        """INSERT INTO credit_transactions (user_id, amount_cents, reason, booking_id,
               location_id, note, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (user_id, amount_cents, reason, booking_id, location_id, note, created_by,
         format_ts(now)),
    )
