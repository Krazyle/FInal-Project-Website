"""
Losses: cancellations (by cause), refunds, and no-shows.

Topic file: imports only `common` and `periods` (see PLAN.md).

Definitions (Day 4 step 3), all for bookings scheduled to be PLAYED in the
period (booking_date), like every other dashboard figure:
  * cancellation rate = cancelled ÷ all bookings scheduled in the period,
    split by cause (bookings.cancel_source):
      customer, staff for the customer, business
  * late cancellation: cancelled less than 24 hours before the start, by
    the customer or for them. Worked out from the actual times, not the
    refund %, because a manager may have overridden the %.
  * refunded: credit and cash given back, using the same maths as the
    refund rows (common.REFUND_SQL), so it matches them to the centavo
  * no-show rate = no-shows ÷ (completed + no-shows): of the bookings that
    should have been played, how many people didn't come. No-shows still
    paid, so they cost no revenue, but the court sat empty.
"""
from .common import (BUCKET_SQL, FROM_BOOKINGS, GROUPINGS, REFUND_SQL, START_SQL, bucket_start,
                     compare_figures, rate, where)

SOURCES = ("customer", "staff_for_customer", "business")
SOURCE_LABELS = {"customer": "By the customer", "staff_for_customer": "By staff, for the customer",
                 "business": "Business reason"}

# How long before the start bookings were cancelled: (label, from days, to days).
NOTICE_BUCKETS = (
    ("Under 24 hours", 0, 1),
    ("1–2 days", 1, 3),
    ("3–7 days", 3, 8),
    ("8+ days", 8, None),
)

# Days between cancelling and the booking's start.
_NOTICE_DAYS = f"(julianday({START_SQL}) - julianday(b.cancelled_at))"
_LATE = f"(b.status = 'cancelled' AND b.cancel_source IN ('customer', 'staff_for_customer') AND {_NOTICE_DAYS} < 1)"


def summary(db, period, location_id=None):
    """The headline cancellation and no-show figures for a period."""
    where_sql, params = where(period, location_id)
    r = db.execute(
        f"""
        SELECT COUNT(*)                                                         AS scheduled,
               COALESCE(SUM(b.status = 'cancelled'), 0)                         AS cancelled,
               COALESCE(SUM(b.status = 'cancelled' AND b.cancel_source = 'customer'), 0)           AS by_customer,
               COALESCE(SUM(b.status = 'cancelled' AND b.cancel_source = 'staff_for_customer'), 0) AS for_customer,
               COALESCE(SUM(b.status = 'cancelled' AND b.cancel_source = 'business'), 0)           AS business,
               COALESCE(SUM({_LATE}), 0)                                        AS late,
               COALESCE(SUM(CASE WHEN b.status = 'cancelled' THEN {REFUND_SQL} END), 0)   AS refunded,
               COALESCE(SUM(CASE WHEN b.status = 'cancelled' THEN b.total_cents END), 0)  AS cancelled_value,
               COALESCE(SUM(b.status = 'no_show'), 0)                           AS no_shows,
               COALESCE(SUM(b.status IN ('completed', 'no_show')), 0)           AS played,
               COALESCE(SUM(CASE WHEN b.status = 'no_show' THEN b.end_hour - b.start_hour END), 0) AS no_show_hours
        {FROM_BOOKINGS} {where_sql}
        """,
        params,
    ).fetchone()
    customer_side = r["by_customer"] + r["for_customer"]
    return {
        "scheduled_bookings": r["scheduled"],
        "cancelled_bookings": r["cancelled"],
        "cancellation_rate": rate(r["cancelled"], r["scheduled"]),
        "customer_cancellations": r["by_customer"],
        "staff_for_customer_cancellations": r["for_customer"],
        "business_cancellations": r["business"],
        "business_cancellation_rate": rate(r["business"], r["scheduled"]),
        "late_cancellations": r["late"],
        "late_cancellation_rate": rate(r["late"], customer_side),   # share of customer-side cancellations
        "refunded_cents": r["refunded"],
        "kept_from_cancellations_cents": r["cancelled_value"] - r["refunded"],
        "no_shows": r["no_shows"],
        "no_show_rate": rate(r["no_shows"], r["played"]),
        "no_show_hours": r["no_show_hours"],
    }


def compare(db, period, location_id=None):
    """Each figure next to the previous period of the same length (rates in points)."""
    return compare_figures(summary(db, period, location_id),
                           summary(db, period.previous(), location_id))


def by_source(db, period, location_id=None):
    """Per cause: how many, how much was refunded, and the average refund %."""
    where_sql, params = where(period, location_id)
    found = {r["cancel_source"]: r for r in db.execute(
        f"""SELECT b.cancel_source, COUNT(*) AS cancellations,
                   SUM({REFUND_SQL}) AS refunded_cents, AVG(b.refund_percent) AS avg_refund_percent
            {FROM_BOOKINGS} {where_sql} AND b.status = 'cancelled'
            GROUP BY b.cancel_source""",
        params,
    )}
    return [{"source": s, "label": SOURCE_LABELS[s],
             "cancellations": found[s]["cancellations"] if s in found else 0,
             "refunded_cents": found[s]["refunded_cents"] if s in found else 0,
             "avg_refund_percent": round(found[s]["avg_refund_percent"], 1) if s in found else None}
            for s in SOURCES]


def business_reasons(db, period, location_id=None, limit=5):
    """The most common reasons staff gave for business cancellations (rain, repairs...)."""
    where_sql, params = where(period, location_id)
    return [dict(r) for r in db.execute(
        f"""SELECT b.cancel_reason AS reason, COUNT(*) AS cancellations,
                   SUM({REFUND_SQL}) AS refunded_cents
            {FROM_BOOKINGS} {where_sql} AND b.status = 'cancelled' AND b.cancel_source = 'business'
            GROUP BY b.cancel_reason
            ORDER BY cancellations DESC, reason
            LIMIT ?""",
        params + [limit],
    )]


def notice(db, period, location_id=None):
    """How long before the start bookings were cancelled, in buckets."""
    where_sql, params = where(period, location_id)
    days = [r[0] for r in db.execute(
        f"SELECT {_NOTICE_DAYS} {FROM_BOOKINGS} {where_sql} AND b.status = 'cancelled'", params)]
    buckets = []
    for label, low, high in NOTICE_BUCKETS:
        n = sum(1 for d in days if d >= low and (high is None or d < high))
        buckets.append({"label": label, "cancellations": n, "share": rate(n, len(days))})
    return buckets


def over_time(db, period, location_id=None, group="day"):
    """Cancellations and no-shows per day, week or month, every bucket listed."""
    if group not in GROUPINGS:
        raise ValueError(f"group must be one of {GROUPINGS}")
    where_sql, params = where(period, location_id)
    found = {r["bucket"]: r for r in db.execute(
        f"""SELECT {BUCKET_SQL[group]} AS bucket, COUNT(*) AS scheduled,
                   SUM(b.status = 'cancelled') AS cancelled,
                   SUM(b.status = 'no_show') AS no_shows,
                   SUM(b.status IN ('completed', 'no_show')) AS played
            {FROM_BOOKINGS} {where_sql}
            GROUP BY bucket""",
        params,
    )}
    result, seen = [], set()
    for day in period.dates():
        key = bucket_start(day, group).isoformat()
        if key in seen:
            continue
        seen.add(key)
        r = found.get(key)
        scheduled, cancelled = (r["scheduled"], r["cancelled"]) if r else (0, 0)
        no_shows, played = (r["no_shows"], r["played"]) if r else (0, 0)
        result.append({"bucket": key, "scheduled_bookings": scheduled, "cancelled_bookings": cancelled,
                       "no_shows": no_shows, "cancellation_rate": rate(cancelled, scheduled),
                       "no_show_rate": rate(no_shows, played)})
    return result


def report(db, period, location_id=None, group="day"):
    """Every losses section for the dashboard."""
    return {
        "summary": compare(db, period, location_id),
        "by_source": by_source(db, period, location_id),
        "business_reasons": business_reasons(db, period, location_id),
        "notice": notice(db, period, location_id),
        "over_time": over_time(db, period, location_id, group),
    }
