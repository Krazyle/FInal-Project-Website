"""
Shared pieces the analytics topic files use. Written ONCE here so the
dashboards can't disagree with each other.

May import only `periods` from this package (see PLAN.md, "Analytics code
layout"); app-wide modules like config are fine.

THE REVENUE RULE (PLAN.md section 3)
  * counted on the day the court is used (booking_date), not when booked
  * completed and no-show bookings: their full total
    (a no-show still paid; the court sat empty)
  * cancelled bookings: only what the business kept = total − refund
  * confirmed bookings (not played yet): nothing yet
  * a booking paid with credit counts normally; the refund that created the
    credit was already subtracted, so nothing is counted twice

THE UTILIZATION RULE (agreed for Day 4 step 2)
  utilization = booked hours ÷ open hours
  * occupied hours: completed + no-show + confirmed bookings (a no-show
    still blocked the court; confirmed shows how full upcoming days are).
    Cancelled bookings freed the court, so they don't count.
  * attended hours: completed only (the customer was checked in)
  * open hours: an hour counts if the court existed (courts.created_at) and
    was on (court_status_changes) when that hour started, within the
    location's opening hours. See capacity().
"""
import bisect
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from .. import config
from ..timeutil import parse_ts
from .periods import Period  # noqa: F401  (documents what `period` arguments are)

# --- Revenue ----------------------------------------------------------------------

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

# --- Utilization -------------------------------------------------------------------

# 1 for bookings that take up the court (see the utilization rule above).
OCCUPYING = "(b.status IN ('completed', 'no_show', 'confirmed'))"
ATTENDED = "(b.status = 'completed')"

# Day of week with MONDAY = 0 ... SUNDAY = 6, the same as Python's
# date.weekday(). SQLite's strftime('%w') counts from SUNDAY = 0, so it is
# converted here, once. Every analytics file must use this, never '%w' itself.
WEEKDAY_SQL = "((CAST(strftime('%w', b.booking_date) AS INTEGER) + 6) % 7)"

# --- Shared query pieces -----------------------------------------------------------

# Every topic query about bookings starts from this: a booking and its court.
FROM_BOOKINGS = "FROM bookings b JOIN courts c ON c.id = b.court_id"

# The same, plus the booking's owner as `u`, for customer statistics.
FROM_BOOKINGS_AND_OWNER = FROM_BOOKINGS + " JOIN users u ON u.id = b.user_id"

# Customer statistics count real customer accounts only. The shared walk-in
# account is many different people, so it would look like one huge "customer"
# (PLAN.md section 3). Its bookings still count in revenue and utilization.
IS_CUSTOMER_ACCOUNT = "(u.role = 'customer')"

# A booking's start as text, e.g. '2026-11-26 18:00:00' (the same format as
# the timestamps, so the two can be compared or used in julianday()).
START_SQL = "(b.booking_date || ' ' || printf('%02d:00:00', b.start_hour))"

# An online booking: the customer made it themselves (not at the counter).
IS_ONLINE = "(b.created_by = b.user_id)"

# Chart groupings. The SQL turns a booking date into the first day of its
# bucket; bucket_start() does the same in Python, so empty buckets can be
# listed too (charts shouldn't skip days).
GROUPINGS = ("day", "week", "month")
BUCKET_SQL = {
    "day": "b.booking_date",
    "week": "date(b.booking_date, '-6 days', 'weekday 1')",   # the Monday on or before
    "month": "strftime('%Y-%m-01', b.booking_date)",
}


def bucket_start(day, group):
    if group not in GROUPINGS:
        raise ValueError(f"group must be one of {GROUPINGS}")
    if group == "day":
        return day
    if group == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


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


def rate(part, whole):
    """part ÷ whole as a fraction (0.42 = 42%), or None when whole is 0."""
    return part / whole if whole else None


def compare_figures(current, previous):
    """
    Put each figure next to its value in the previous period:
      {"key": {"current": .., "previous": .., "change_pct": ..}}      counts, hours, money
      {"key_rate": {"current": .., "previous": .., "change_points": ..}}   rates (keys ending _rate)
    A rate's change is in PERCENTAGE POINTS (42% -> 45% is +3), not a % of a %.
    """
    result = {}
    for key, value in current.items():
        before = previous[key]
        entry = {"current": value, "previous": before}
        if key.endswith("_rate"):
            both = value is not None and before is not None
            entry["change_points"] = round((value - before) * 100, 1) if both else None
        else:
            entry["change_pct"] = percent_change(value, before)
        result[key] = entry
    return result


def is_rainy(day):
    """True for dates in the rainy season (config.RAINY_MONTHS)."""
    return day.month in config.RAINY_MONTHS


def is_peak(weekday, hour):
    """weekday: Monday = 0. Peak hours are set in config.PEAK_HOURS."""
    first, end = config.PEAK_HOURS["weekend" if weekday in config.WEEKEND_DAYS else "weekday"]
    return first <= hour < end


# --- Open hours (the denominator of utilization) -----------------------------------

@dataclass
class Capacity:
    """Open court-hours in a period, totalled several ways."""
    total: int = 0
    closed: int = 0                                         # hours lost to closures
    by_court: Counter = field(default_factory=Counter)      # court_id -> hours
    by_date: Counter = field(default_factory=Counter)       # date -> hours
    by_court_date: Counter = field(default_factory=Counter)     # (court_id, date) -> hours
    by_weekday_hour: Counter = field(default_factory=Counter)   # (weekday, hour) -> hours

    def peak_split(self):
        """(peak hours, off-peak hours)."""
        peak = sum(n for (wd, h), n in self.by_weekday_hour.items() if is_peak(wd, h))
        return peak, self.total - peak


def capacity(db, period, location_id=None):
    """
    Open court-hours in `period` (all locations, or one).

    An hour counts as open when, at the moment it starts:
      * it's within the location's opening hours,
      * the court already existed (courts.created_at), and
      * the court was on (its latest court_status_changes row before then,
        or on if it has none).
    `closed` counts the hours a court existed but was turned off.

    Most courts are simply open all day, so whole days are counted in one
    go; only days with a change, or the day a court opened, are checked
    hour by hour.
    """
    courts = db.execute(
        """SELECT c.id, c.created_at, l.open_hour, l.close_hour
           FROM courts c JOIN locations l ON l.id = c.location_id
           WHERE (? IS NULL OR c.location_id = ?)""",
        (location_id, location_id),
    ).fetchall()
    history = {}
    for row in db.execute("SELECT court_id, is_active, changed_at FROM court_status_changes "
                          "ORDER BY changed_at, id"):
        times, states = history.setdefault(row["court_id"], ([], []))
        times.append(parse_ts(row["changed_at"]))
        states.append(bool(row["is_active"]))

    cap = Capacity()
    whole_days = Counter()           # (weekday, open_hour, close_hour) -> number of court-days
    for court in courts:
        created = parse_ts(court["created_at"])
        times, states = history.get(court["id"], ([], []))
        open_h, close_h = court["open_hour"], court["close_hour"]

        def is_on(moment):
            i = bisect.bisect_right(times, moment) - 1   # the latest change at or before `moment`
            return True if i < 0 else states[i]

        for day in period.dates():
            day_start = datetime.combine(day, time(open_h))
            day_end = day_start + timedelta(hours=close_h - open_h)
            if day_end <= created:
                continue                                  # the court didn't exist yet
            change_inside = bisect.bisect_left(times, day_end) > bisect.bisect_right(times, day_start)
            if created <= day_start and not change_inside and is_on(day_start):
                hours = close_h - open_h                  # the usual case: open all day
                whole_days[(day.weekday(), open_h, close_h)] += 1
                cap.total += hours
                cap.by_court[court["id"]] += hours
                cap.by_date[day] += hours
                cap.by_court_date[(court["id"], day)] += hours
                continue
            for hour in range(open_h, close_h):           # check this day hour by hour
                start = datetime.combine(day, time(hour))
                if start < created:
                    continue
                if not is_on(start):
                    cap.closed += 1
                    continue
                cap.total += 1
                cap.by_court[court["id"]] += 1
                cap.by_date[day] += 1
                cap.by_court_date[(court["id"], day)] += 1
                cap.by_weekday_hour[(day.weekday(), hour)] += 1

    for (weekday, open_h, close_h), days in whole_days.items():
        for hour in range(open_h, close_h):
            cap.by_weekday_hour[(weekday, hour)] += days
    return cap


# --- Booked hours (the numerator of utilization) -----------------------------------

@dataclass
class BookedHours:
    """Occupied and attended hours in a period, totalled several ways (same shapes as Capacity)."""
    occupied: int = 0
    attended: int = 0
    occupied_by_court: Counter = field(default_factory=Counter)
    attended_by_court: Counter = field(default_factory=Counter)
    occupied_by_date: Counter = field(default_factory=Counter)
    attended_by_date: Counter = field(default_factory=Counter)
    occupied_by_court_date: Counter = field(default_factory=Counter)
    occupied_by_weekday_hour: Counter = field(default_factory=Counter)
    attended_by_weekday_hour: Counter = field(default_factory=Counter)


def booked_hours(db, period, location_id=None):
    """Hours taken up by bookings in `period`, by court, by date, and by weekday × hour."""
    where_sql, params = where(period, location_id)
    result = BookedHours()

    # Per court and date: a booking's hours are simply end − start.
    for r in db.execute(
        f"""SELECT b.court_id, b.booking_date,
                   SUM(CASE WHEN {OCCUPYING} THEN b.end_hour - b.start_hour ELSE 0 END) AS occupied,
                   SUM(CASE WHEN {ATTENDED}  THEN b.end_hour - b.start_hour ELSE 0 END) AS attended
            {FROM_BOOKINGS} {where_sql}
            GROUP BY b.court_id, b.booking_date""",
        params,
    ):
        day = date.fromisoformat(r["booking_date"])
        result.occupied += r["occupied"]
        result.attended += r["attended"]
        result.occupied_by_court[r["court_id"]] += r["occupied"]
        result.attended_by_court[r["court_id"]] += r["attended"]
        result.occupied_by_date[day] += r["occupied"]
        result.attended_by_date[day] += r["attended"]
        result.occupied_by_court_date[(r["court_id"], day)] += r["occupied"]

    # Per weekday × hour: each booking must count in every hour it covers
    # (a 6–8 PM booking in both the 6 PM and the 7 PM cells). SQL groups the
    # bookings by weekday + start + end (only a few hundred combinations),
    # then Python splits each group into its hours. Splitting in SQL (joining
    # a generated table of hours 0–23) gave the same numbers but read every
    # booking 24 times: 1,077 ms for a year vs 189 ms this way.
    for r in db.execute(
        f"""SELECT {WEEKDAY_SQL} AS weekday, b.start_hour, b.end_hour,
                   SUM({OCCUPYING}) AS occupied, SUM({ATTENDED}) AS attended
            {FROM_BOOKINGS} {where_sql}
            GROUP BY weekday, b.start_hour, b.end_hour""",
        params,
    ):
        for hour in range(r["start_hour"], r["end_hour"]):
            result.occupied_by_weekday_hour[(r["weekday"], hour)] += r["occupied"]
            result.attended_by_weekday_hour[(r["weekday"], hour)] += r["attended"]
    return result
