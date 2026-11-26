"""
Shared pieces every analytics topic file uses. Written ONCE here so the
dashboards can't disagree with each other.

May import only `periods` (see PLAN.md, "Analytics code layout").

THE REVENUE RULE (PLAN.md section 3)
  * counted on the day the court is used (booking_date), not when booked
  * completed and no-show bookings: their full total
    (a no-show still paid; the court sat empty)
  * cancelled bookings: only what the business kept = total − refund
  * confirmed bookings (not played yet): nothing yet
  * a booking paid with credit counts normally; the refund that created the
    credit was already subtracted, so nothing is counted twice
"""
from .periods import Period  # noqa: F401  (documents what `period` arguments are)

# The refund in centavos, from the % saved on the booking. Integer maths with
# "+ 50" rounds half up, exactly like pricing.refund_cents(), so these numbers
# match the refund rows actually written (checked by a reconciliation test).
REFUND_SQL = "((b.total_cents * b.refund_percent + 50) / 100)"

# What one booking contributes to revenue. Use as SUM({KEPT_REVENUE}).
KEPT_REVENUE = f"""(CASE
    WHEN b.status IN ('completed', 'no_show') THEN b.total_cents
    WHEN b.status = 'cancelled' THEN b.total_cents - {REFUND_SQL}
    ELSE 0
END)"""

# 1 for bookings that were played or paid for as if played; use as SUM({PLAYED}).
PLAYED = "(b.status IN ('completed', 'no_show'))"

# Every topic query about bookings starts from this: a booking and its court.
FROM_BOOKINGS = "FROM bookings b JOIN courts c ON c.id = b.court_id"


def where(period, location_id=None):
    """
    WHERE text and its parameters for "bookings played during `period`",
    at one location or (location_id None) at all of them.
    The values always go in as ? parameters, never into the SQL text.
    """
    sql = "WHERE b.booking_date BETWEEN ? AND ?"
    params = list(period.sql_params())
    if location_id is not None:
        sql += " AND c.location_id = ?"
        params.append(location_id)
    return sql, params


def percent_change(current, previous):
    """Change from previous to current in %, one decimal. None if there's nothing to compare."""
    if not previous:
        return None
    return round((current - previous) / previous * 100, 1)
