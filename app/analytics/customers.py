"""
Customers: who plays, who's new, who spends most, how far ahead they book.

Topic file: imports only `common` and `periods` (see PLAN.md).

Definitions (Day 4 step 3):
  * only real customer accounts count; the shared walk-in account is left
    out (common.IS_CUSTOMER_ACCOUNT). Walk-ins booked under their own
    account count normally.
  * active customer: at least one played booking (completed or no-show)
    in the period
  * new customer: an active customer whose FIRST EVER played booking is in
    the period (all-time history, not just the period, or someone who
    played in March would look "new" again in November). On a single
    location's dashboard, "first ever" means first at that location.
  * returning = active − new;  repeat = 2+ played bookings in the period
  * spend follows the revenue rule (common.KEPT_REVENUE)
  * lead time: how long before the start an ONLINE booking was made
    (counter bookings are made on the spot and would drag it down)

Note on the fake data: customers who "signed up before" the 12 months of
history have no earlier bookings, so the first month of data shows more new
customers than a real business would. That's the data, not this code.
"""
from statistics import median

from .common import (FROM_BOOKINGS_AND_OWNER, IS_CUSTOMER_ACCOUNT, IS_ONLINE, KEPT_REVENUE,
                     PLAYED, START_SQL, compare_figures, rate, where)

# How far ahead online bookings were made: (label, from days, to days).
LEAD_TIME_BUCKETS = (
    ("Same day", 0, 1),
    ("1–2 days", 1, 3),
    ("3–7 days", 3, 8),
    ("8–14 days", 8, 15),
)


def _per_customer(db, period, location_id):
    """
    One row per customer account active in the period, with their spend and
    whether they're NEW: no played booking at all before the period started
    (at this location, on a manager's dashboard). That's the same as "their
    first ever played booking is in the period", but only looks up the
    earlier bookings of the customers who were active, through the
    idx_bookings_user_date index, instead of reading every booking ever made.
    On the fake data this took the last 30 days from 713 ms to 38 ms.
    """
    where_sql, params = where(period, location_id)
    scope = "AND c2.location_id = ?" if location_id is not None else ""
    return db.execute(
        f"""
        SELECT u.id AS user_id, u.full_name AS name,
               SUM({PLAYED})                AS played_bookings,
               SUM({KEPT_REVENUE})          AS spend_cents,
               MAX(CASE WHEN {PLAYED} THEN b.booking_date END) AS last_played,
               NOT EXISTS (
                   SELECT 1 FROM bookings b2 JOIN courts c2 ON c2.id = b2.court_id
                   WHERE b2.user_id = u.id AND b2.booking_date < ?
                     AND b2.status IN ('completed', 'no_show') {scope}
               ) AS is_new
        {FROM_BOOKINGS_AND_OWNER}
        {where_sql} AND {IS_CUSTOMER_ACCOUNT}
        GROUP BY u.id
        HAVING SUM({PLAYED}) > 0
        """,
        [period.sql_params()[0]] + ([location_id] if location_id is not None else []) + params,
    ).fetchall()


def summary(db, period, location_id=None):
    """
    active / new / returning / repeat customers, their spend, and the split
    of revenue between customer accounts and the shared walk-in account.
    """
    return _summary(db, period, location_id, _per_customer(db, period, location_id))


def _summary(db, period, location_id, rows):
    new = sum(1 for r in rows if r["is_new"])
    customer_spend = sum(r["spend_cents"] for r in rows)

    # Revenue from the shared walk-in account (and from customer accounts
    # that had only cancellations), so the parts add up to total revenue.
    where_sql, params = where(period, location_id)
    split = db.execute(
        f"""SELECT COALESCE(SUM(CASE WHEN {IS_CUSTOMER_ACCOUNT} THEN {KEPT_REVENUE} END), 0) AS accounts,
                   COALESCE(SUM(CASE WHEN u.role = 'walk_in' THEN {KEPT_REVENUE} END), 0)    AS walk_in
            {FROM_BOOKINGS_AND_OWNER} {where_sql}""",
        params,
    ).fetchone()
    return {
        "active_customers": len(rows),
        "new_customers": new,
        "returning_customers": len(rows) - new,
        "repeat_customers": sum(1 for r in rows if r["played_bookings"] >= 2),
        "repeat_rate": rate(sum(1 for r in rows if r["played_bookings"] >= 2), len(rows)),
        "avg_spend_cents": round(customer_spend / len(rows)) if rows else 0,
        "account_revenue_cents": split["accounts"],         # all customer accounts
        "walk_in_revenue_cents": split["walk_in"],          # the shared walk-in account
    }


def compare(db, period, location_id=None):
    """Each figure next to the previous period of the same length (rates in points)."""
    return compare_figures(summary(db, period, location_id),
                           summary(db, period.previous(), location_id))


def top_spenders(db, period, location_id=None, limit=10):
    """The customers who spent most in the period (ties: more bookings, then name)."""
    return _top_spenders(_per_customer(db, period, location_id), limit)


def _top_spenders(rows, limit):
    ranked = sorted(rows, key=lambda r: (-r["spend_cents"], -r["played_bookings"], r["name"]))
    return [{"user_id": r["user_id"], "name": r["name"], "played_bookings": r["played_bookings"],
             "spend_cents": r["spend_cents"], "last_played": r["last_played"]}
            for r in ranked[:limit]]


def lead_time(db, period, location_id=None):
    """
    How far ahead customers book online, for bookings played in the period
    (cancelled ones left out: they say more about cancelling than booking).
    {"buckets": [{"label": "Same day", "bookings": n, "share": 0.4}, ...],
     "average_days": 1.8, "median_days": 0.9, "bookings": total}
    """
    where_sql, params = where(period, location_id)
    days = [r[0] for r in db.execute(
        f"""SELECT julianday({START_SQL}) - julianday(b.created_at)
            {FROM_BOOKINGS_AND_OWNER}
            {where_sql} AND {IS_CUSTOMER_ACCOUNT} AND {IS_ONLINE} AND b.status <> 'cancelled'""",
        params,
    )]
    buckets = []
    for label, low, high in LEAD_TIME_BUCKETS:
        n = sum(1 for d in days if low <= d < high)
        buckets.append({"label": label, "bookings": n, "share": rate(n, len(days))})
    return {
        "buckets": buckets,
        "bookings": len(days),
        "average_days": round(sum(days) / len(days), 1) if days else None,
        "median_days": round(median(days), 1) if days else None,
    }


def report(db, period, location_id=None, top=10):
    """Every customer section for the dashboard (the per-customer rows are worked out once)."""
    rows = _per_customer(db, period, location_id)
    previous = period.previous()
    return {
        "summary": compare_figures(
            _summary(db, period, location_id, rows),
            _summary(db, previous, location_id, _per_customer(db, previous, location_id))),
        "top_spenders": _top_spenders(rows, top),
        "lead_time": lead_time(db, period, location_id),
    }
