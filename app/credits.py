"""
Customer credits: balance, history, recording changes, and staff credits.

Credits are a ledger (see credit_transactions in schema.sql): rows are
only ever added, never edited, and the balance is the SUM of a customer's
rows. balance/history/record don't commit; the calling code does, inside
its own transaction. give_staff_credit runs its own transaction.
"""
from .db import write_transaction
from .errors import CreditError
from .timeutil import format_ts

CAN_GIVE_CREDIT = ("manager", "admin")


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


def give_staff_credit(db, actor, customer_id, amount_cents, note, now, location_id=None):
    """
    A manager or admin adds credit to a customer's balance (goodwill,
    compensation...). There's no maximum, but every credit records who gave
    it, where and why, so it can be reviewed on the dashboards.

    Where: a manager's credit is always recorded at their own location. An
    admin may name a location, or leave it empty for the whole business.
    Returns the new ledger row's id.
    """
    if actor["role"] not in CAN_GIVE_CREDIT:
        raise CreditError("Only managers and admins can give credit.")
    note = (note or "").strip()
    if not note:
        raise CreditError("Please say why you're giving this credit.")
    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents <= 0:
        raise CreditError("The credit must be a positive amount.")
    if actor["role"] == "manager":
        location_id = actor["location_id"]

    with write_transaction(db):
        customer = db.execute("SELECT role, is_active FROM users WHERE id = ?",
                              (customer_id,)).fetchone()
        if customer is None or customer["role"] != "customer" or not customer["is_active"]:
            raise CreditError("Credit can only be given to a customer account.")
        if location_id is not None and db.execute(
                "SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone() is None:
            raise CreditError("That location doesn't exist.")
        cur = db.execute(
            """INSERT INTO credit_transactions (user_id, amount_cents, reason, location_id, note,
                   created_by, created_at)
               VALUES (?, ?, 'staff_credit', ?, ?, ?, ?)""",
            (customer_id, amount_cents, location_id, note, actor["id"], format_ts(now)),
        )
    return cur.lastrowid


def recent_staff_credits(db, location_id=None, limit=20):
    """Recent manual credits given by staff (one location, or all for the admin)."""
    return db.execute(
        """
        SELECT ct.id, ct.amount_cents, ct.note, ct.created_at,
               u.full_name AS customer_name, u.email AS customer_email, u.phone AS customer_phone,
               giver.full_name AS given_by_name,
               COALESCE(l.name, 'All locations') AS location_name
        FROM credit_transactions ct
        JOIN users u        ON u.id = ct.user_id
        LEFT JOIN users giver ON giver.id = ct.created_by
        LEFT JOIN locations l ON l.id = ct.location_id
        WHERE ct.reason = 'staff_credit'
          AND (? IS NULL OR ct.location_id = ?)
        ORDER BY ct.created_at DESC, ct.id DESC
        LIMIT ?
        """,
        (location_id, location_id, limit),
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
