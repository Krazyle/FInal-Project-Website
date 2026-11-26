"""
Revenue: headline figures, revenue over time, by court and by sport.

Topic file: imports only `common` and `periods` (see PLAN.md).
Revenue always follows common.KEPT_REVENUE, never a rule of its own.
"""
from datetime import timedelta

from .common import FROM_BOOKINGS, KEPT_REVENUE, PLAYED, percent_change, where

GROUPINGS = ("day", "week", "month")

# How SQL turns a booking date into its chart bucket, and the same in Python
# (used to list every bucket, including empty ones, so the chart has no gaps).
_BUCKET_SQL = {
    "day": "b.booking_date",
    "week": "date(b.booking_date, '-6 days', 'weekday 1')",   # the Monday on or before
    "month": "strftime('%Y-%m-01', b.booking_date)",
}


def _bucket_start(day, group):
    if group == "day":
        return day
    if group == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


def summary(db, period, location_id=None):
    """
    The headline figures for a period:
      revenue_cents           everything kept (the revenue rule)
      played_bookings         completed + no-show bookings
      hours_sold              their hours
      avg_booking_cents       average total of a played booking
      discount_cents          coupon discounts given on played bookings
      cancellation_kept_cents revenue that came from cancelled bookings
    """
    where_sql, params = where(period, location_id)
    row = db.execute(
        f"""
        SELECT COALESCE(SUM({KEPT_REVENUE}), 0)                                    AS revenue_cents,
               COALESCE(SUM({PLAYED}), 0)                                          AS played_bookings,
               COALESCE(SUM(CASE WHEN {PLAYED} THEN b.end_hour - b.start_hour END), 0) AS hours_sold,
               COALESCE(SUM(CASE WHEN {PLAYED} THEN b.total_cents END), 0)         AS played_cents,
               COALESCE(SUM(CASE WHEN {PLAYED} THEN b.discount_cents END), 0)      AS discount_cents,
               COALESCE(SUM(CASE WHEN b.status = 'cancelled' THEN {KEPT_REVENUE} END), 0)
                                                                                   AS cancellation_kept_cents
        {FROM_BOOKINGS}
        {where_sql}
        """,
        params,
    ).fetchone()
    result = dict(row)
    played_cents = result.pop("played_cents")
    result["avg_booking_cents"] = (round(played_cents / result["played_bookings"])
                                   if result["played_bookings"] else 0)
    return result


def compare(db, period, location_id=None):
    """
    Each headline figure for `period` next to the previous period of the
    same length:  {"revenue_cents": {"current": .., "previous": .., "change_pct": ..}, ...}
    change_pct is None when the previous value was 0 (no fair comparison).
    """
    current = summary(db, period, location_id)
    previous = summary(db, period.previous(), location_id)
    return {
        key: {"current": current[key], "previous": previous[key],
              "change_pct": percent_change(current[key], previous[key])}
        for key in current
    }


def over_time(db, period, location_id=None, group="day"):
    """
    Revenue per day, week (starting Monday) or month, split by sport.
    Every bucket in the period is listed, with 0 where nothing was played,
    so a line chart doesn't skip days.
    """
    if group not in GROUPINGS:
        raise ValueError(f"group must be one of {GROUPINGS}")
    bucket = _BUCKET_SQL[group]
    where_sql, params = where(period, location_id)
    rows = db.execute(
        f"""
        SELECT {bucket} AS bucket,
               COALESCE(SUM(CASE WHEN c.sport = 'tennis'     THEN {KEPT_REVENUE} END), 0) AS tennis_cents,
               COALESCE(SUM(CASE WHEN c.sport = 'pickleball' THEN {KEPT_REVENUE} END), 0) AS pickleball_cents
        {FROM_BOOKINGS}
        {where_sql}
        GROUP BY bucket
        """,
        params,
    ).fetchall()
    found = {r["bucket"]: r for r in rows}

    result, seen = [], set()
    for day in period.dates():
        start = _bucket_start(day, group).isoformat()
        if start in seen:
            continue
        seen.add(start)
        r = found.get(start)
        tennis = r["tennis_cents"] if r else 0
        pickleball = r["pickleball_cents"] if r else 0
        result.append({"bucket": start, "tennis_cents": tennis, "pickleball_cents": pickleball,
                       "revenue_cents": tennis + pickleball})
    return result


def by_court(db, period, location_id=None):
    """
    Every court (including ones with no bookings, and turned-off ones that
    earned something earlier), highest revenue first.
    """
    start, end = period.sql_params()
    rows = db.execute(
        f"""
        SELECT c.id AS court_id, c.name AS court_name, l.name AS location_name,
               c.sport, c.is_indoor, c.is_active,
               COALESCE(SUM({KEPT_REVENUE}), 0) AS revenue_cents,
               COALESCE(SUM({PLAYED}), 0)       AS played_bookings
        FROM courts c
        JOIN locations l ON l.id = c.location_id
        LEFT JOIN bookings b ON b.court_id = c.id AND b.booking_date BETWEEN ? AND ?
        WHERE (? IS NULL OR c.location_id = ?)
        GROUP BY c.id
        ORDER BY revenue_cents DESC, l.name, c.name
        """,
        (start, end, location_id, location_id),
    ).fetchall()
    return [dict(r) for r in rows]


def by_sport(db, period, location_id=None):
    """Revenue and played bookings per sport: {"tennis": {...}, "pickleball": {...}}."""
    where_sql, params = where(period, location_id)
    rows = db.execute(
        f"""
        SELECT c.sport,
               COALESCE(SUM({KEPT_REVENUE}), 0) AS revenue_cents,
               COALESCE(SUM({PLAYED}), 0)       AS played_bookings
        {FROM_BOOKINGS}
        {where_sql}
        GROUP BY c.sport
        """,
        params,
    ).fetchall()
    result = {sport: {"revenue_cents": 0, "played_bookings": 0} for sport in ("tennis", "pickleball")}
    for r in rows:
        result[r["sport"]] = {"revenue_cents": r["revenue_cents"], "played_bookings": r["played_bookings"]}
    return result
