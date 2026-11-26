"""
Promotions: how coupons performed, and the credit customers hold.

Topic file: imports only `common` and `periods` (see PLAN.md).

Coupons (dated by the PLAY date, like every booking figure):
  * uses: bookings that used the coupon and aren't cancelled (the same
    rule as the coupon's own use limits; upcoming bookings included)
  * discount given, and revenue (the revenue rule) from those bookings
  * new customers brought in: customers whose FIRST EVER played booking
    used the coupon. The question a business asks of a promo is "did it
    bring anyone new?"

Credits are not bookings, so they're dated by WHEN THEY WERE GIVEN or spent
(credit_transactions.created_at):
  * staff credits given, per staff member and location
  * credit flow: added (refunds + staff credits) vs spent on bookings
  * unspent credit at the end of the period: what the business still owes
    customers in court time. A customer can spend credit at any location,
    so this only exists for the whole business, not per location.
"""
from .common import FROM_BOOKINGS, KEPT_REVENUE, PLAYED, where

# A played booking that is the customer's first ever played booking.
_FIRST_EVER = f"""({PLAYED} AND NOT EXISTS (
    SELECT 1 FROM bookings b2
    WHERE b2.user_id = b.user_id AND b2.status IN ('completed', 'no_show')
      AND (b2.booking_date < b.booking_date
           OR (b2.booking_date = b.booking_date AND b2.start_hour < b.start_hour))))"""


def coupons(db, period, location_id=None):
    """Every coupon used on bookings in the period, most used first."""
    where_sql, params = where(period, location_id)
    rows = db.execute(
        f"""
        SELECT cp.id AS coupon_id, cp.code, cp.description, cp.location_id AS coupon_location_id,
               COUNT(*)                    AS uses,
               SUM(b.discount_cents)       AS discount_cents,
               SUM({KEPT_REVENUE})         AS revenue_cents,
               SUM({_FIRST_EVER})          AS new_customers
        {FROM_BOOKINGS}
        JOIN coupons cp ON cp.id = b.coupon_id
        {where_sql} AND b.status <> 'cancelled'
        GROUP BY cp.id
        ORDER BY uses DESC, cp.code
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def coupon_totals(db, period, location_id=None):
    """Discount given and bookings that used any coupon, vs all bookings."""
    where_sql, params = where(period, location_id)
    r = db.execute(
        f"""SELECT COALESCE(SUM(b.coupon_id IS NOT NULL), 0) AS coupon_bookings,
                   COUNT(*) AS bookings,
                   COALESCE(SUM(b.discount_cents), 0) AS discount_cents
            {FROM_BOOKINGS} {where_sql} AND b.status <> 'cancelled'""",
        params,
    ).fetchone()
    return {"coupon_bookings": r["coupon_bookings"], "bookings": r["bookings"],
            "coupon_share": r["coupon_bookings"] / r["bookings"] if r["bookings"] else None,
            "discount_cents": r["discount_cents"]}


def staff_credits(db, period, location_id=None):
    """
    Credit given by staff in the period, per staff member and location,
    largest first. Admin credits for the whole business (no location) are
    only shown on the whole-business view.
    """
    start, end = period.sql_timestamp_params()
    scope = "AND ct.location_id = ?" if location_id is not None else ""
    rows = db.execute(
        f"""
        SELECT ct.created_by AS staff_id, giver.full_name AS staff_name, giver.role,
               ct.location_id, COALESCE(l.name, 'Whole business') AS location_name,
               COUNT(*) AS credits, SUM(ct.amount_cents) AS amount_cents
        FROM credit_transactions ct
        JOIN users giver ON giver.id = ct.created_by
        LEFT JOIN locations l ON l.id = ct.location_id
        WHERE ct.reason = 'staff_credit' AND ct.created_at BETWEEN ? AND ? {scope}
        GROUP BY ct.created_by, ct.location_id
        ORDER BY amount_cents DESC, staff_name
        """,
        [start, end] + ([location_id] if location_id is not None else []),
    ).fetchall()
    return [dict(r) for r in rows]


def credit_flow(db, period, location_id=None):
    """
    Credit added and spent during the period, and (whole business only)
    the unspent credit customers held at the end of it.
    """
    start, end = period.sql_timestamp_params()
    scope = "AND ct.location_id = ?" if location_id is not None else ""
    r = db.execute(
        f"""SELECT COALESCE(SUM(CASE WHEN ct.reason = 'cancellation_refund' THEN ct.amount_cents END), 0) AS refunds,
                   COALESCE(SUM(CASE WHEN ct.reason = 'staff_credit' THEN ct.amount_cents END), 0)        AS staff,
                   COALESCE(-SUM(CASE WHEN ct.reason = 'booking_payment' THEN ct.amount_cents END), 0)    AS spent
            FROM credit_transactions ct
            WHERE ct.created_at BETWEEN ? AND ? {scope}""",
        [start, end] + ([location_id] if location_id is not None else []),
    ).fetchone()
    unspent = None
    if location_id is None:
        unspent = db.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM credit_transactions WHERE created_at <= ?",
            (end,),
        ).fetchone()[0]
    return {"added_from_refunds_cents": r["refunds"], "added_by_staff_cents": r["staff"],
            "spent_cents": r["spent"], "unspent_at_end_cents": unspent}


def report(db, period, location_id=None):
    """Every promotions section for the dashboard."""
    return {
        "coupons": coupons(db, period, location_id),
        "coupon_totals": coupon_totals(db, period, location_id),
        "staff_credits": staff_credits(db, period, location_id),
        "credit_flow": credit_flow(db, period, location_id),
    }
